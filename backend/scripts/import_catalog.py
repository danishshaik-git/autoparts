#!/usr/bin/env python3
"""Safe, batched, idempotent importer for the large Indian bike-parts catalog (.csv.gz).

Expected exact headers:
  Part Name, Part Number, Brand, Part Type, Category, Compatibility

Usage (from project root or backend/):
  backend/.venv/bin/python backend/scripts/import_catalog.py           # dry-run
  backend/.venv/bin/python backend/scripts/import_catalog.py --apply   # write changes
"""

from __future__ import annotations

import argparse
import csv
import gzip
import re
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category, Part

DEFAULT_CATALOG_PATH = BACKEND_DIR / "data" / "indian_bike_parts_catalog.csv.gz"
CATALOG_SOURCE = "indianbikesspares"
EXPECTED_HEADERS = [
    "Part Name",
    "Part Number",
    "Brand",
    "Part Type",
    "Category",
    "Compatibility",
]
_JUNK_CATEGORY_TOKENS = {"", "-", "--", "n/a", "na", "none", "null", "unknown"}

# Deterministic, ordered category inference rules for blank-category catalog rows.
# Format: (compiled_regex, inferred_category, inferred_part_type)
# Rules prefer exact existing catalog category names; order matters so specific
# disambiguating phrases (e.g. "contact breaker", "foot braket", cables) run before
# broader terms (e.g. "brake", "clutch", "light").
_INFERENCE_RULE_DEFS: list[tuple[str, str, str]] = [
    # --- Disambiguation FIRST (avoid false positives on "break"/"brake") ---
    (r"\bcontact\s*break(?:er)?\b|\bcb\s*point\b|\bpoint\s*assy\b", "Electrical", "Contact Breaker"),
    (r"\bfoot\s*braket\b|\bbraket\b", "Bracket", "Bracket"),

    # --- Specific cables (before brake/clutch/throttle/choke/speedo) ---
    (r"\bclutch\s*cable\b|\bcable\s*(?:comp\.?\s*)?clutch\b", "Clutch Cable", "Clutch Cable"),
    (r"\b(?:brake|break|brack)\s*cable\b|\bcable\s*(?:comp\.?\s*)?(?:front|rear|fr\.?|rr\.?)?\s*(?:brake|break)\b", "Brake Cable", "Brake Cable"),
    (r"\b(?:throttle|throt|accelerator|acc\.?|race)\s*cabl(?:e|\d*)\b|\b[eE]-?cable\s*(?:set\s*)?throt|\bcable\s*(?:comp\.?\s*)?(?:throttle|throt|accelerator|acc\.?)\b", "Throttle Cable", "Throttle Cable"),
    (r"\bchoke\s*cable\b|\bcable\s*(?:comp\.?\s*)?choke\b|\bcable\s*starter\b", "Choke Cable", "Choke Cable"),
    (r"\b(?:speedo(?:meter)?|speed|meter|s\.m\.?|rpm|tacho(?:meter)?)\s*cable\b|\bcable\s*(?:comp\.?\s*)?(?:speedo|speed|meter|spd)\b", "Speedo Meter Cable", "Speedo Meter Cable"),
    (r"\b(?:seat|boot|dickey|fuel\s*lid|hood|decompressor|de-?comp)\s*cable\b|\bcontrol\s*cable\b|\be-?cable\b|\bcable\s*(?:comp|assy|assembly|set|kit|inner|outer|lock|seat)\b", "Cables", "Cables"),

    # --- Brakes (including common misspellings: break/brack/calliper/callipar/pad set) ---
    (r"\b(?:break|brack|brake)\s*shoe\b|\bshoe\s*(?:comp|assy|set|kit)?\s*(?:brake|break|brack|front|rear|fr|rr)\b", "Brake Shoes", "Brake Shoes"),
    (r"\b(?:disc|disk|break|brack|brake)\s*pad\b|\b(?:front|rear|fr|rr)\s*(?:brake|break|disc|disk)?\s*pad\b|\bpad\s*set\b|\bpad\s*(?:set|assy|kit|comp)?\s*(?:front|rear|frontbrake|rearbrake|disc|disk|brake|break)\b", "Disc Pad", "Disc Pad"),
    (r"\b(?:brake|break)\s*disc\b|\b(?:disc|disk)\s*(?:plate|rotor)\b|\brotor\s*(?:disc|disk|brake)\b", "Brake Disc Plate", "Brake Disc Plate"),
    (r"\bcall?ip(?:er|ar)\b|\bmaster\s*cylinder\b|\bmascylinder\b|\b(?:front|rear|fr|rr)\s*m\s+c\b|\bdis[ck]\s*mc\s*kit\b|\bmc\s*kit\b|\brear\s*disc\s*(?:oil\s*can|pump)\b|\bdisc\s*pump\b|\bbrake\s*(?:cylinder|pump)\b", "Disc Caliper/Master Cylinder", "Disc Caliper/Master Cylinder"),
    (r"\b(?:brake|break)\s*pedal\b|\bpedal\s*(?:comp\.?\s*)?(?:brake|break)\b", "Brake Pedal", "Brake Pedal"),
    (r"\b(?:brake|break)\s*drum\b|\bdrum\s*plate\b|\bpanel\s*(?:comp\.?\s*)?(?:front|rear|rr|fr)?\s*brake\b", "Brake Drum", "Brake Drum"),
    (r"\b(?:stop|brake|break)\s*(?:light\s*)?sw(?:itch)?\b|\bsw(?:itch)?\s*(?:assy\.?\s*)?(?:stop|brake|front\s*stop|rear\s*stop)\b", "Switches", "Switches"),
    (r"\b(?:brake|break)\s*(?:rod|cam|arm|lever|kit|assy|fluid|oil|hose|pipe|spring|pin|panel|lin(?:er|ing))\b|\bfront\s*combi\b|\bcombi\s*brake\b|\bdisc\s*brake\b|\bbrake\b", "Brake Parts", "Brake Parts"),

    # --- Crash / Saree guards, handguards, bash plate & windscreens ---
    (r"\bhand\s*guards?\b|\bhand\s*protector\b", "Guard", "Handguard"),
    (r"\bengine\s*belly\b|\bbash\s*plate\b", "Bash Plate/Engine Guard", "Bash Plate/Engine Guard"),
    (r"\bcrash\s*guard\b|\bcrashguard\b|\bcrash\s*(?:bar|cage|slider|protector)\b|\bsliders?\b|\bleg\s*guard\b|\bengine\s*guard\b|\bsa(?:fe|f)ty\s*rod\b|\bsar(?:i|ee)\s*guard\b|\bsariguard\b|\bladi(?:es)?\s*foot\s*rest\b|\bbumper\b|\blcb\b", "Crash/Saree Guard", "Crash/Saree Guard"),
    (r"\bwind\s*screen\b|\bscreen\s*wind\b|\bwind\s*shield\b|\bvisor\s*glass\b", "Visor Glass/Wind Screen", "Visor Glass/Wind Screen"),

    # --- Carburettor (including misspellings: carburattor/carburator/carborator/carburetor/manifold) ---
    (r"\bcarb(?:uret+or|urett+or|urat+or|urat+er|urater|uretor|urttor|orat+or)\s*(?:repair\s*)?kit\b|\bcarb\.?\s*(?:repair\s*)?kit\b", "Carburettor Repair Kit", "Carburettor Repair Kit"),
    (r"\bcarb(?:uret+or|urett+or|urat+or|urat+er|urater|uretor|urttor|orat+or)\s*(?:float|fluit)\b|\b(?:float|fluit)\s*(?:pin|needle|chamber|valve|bowl|for|set|assy|assembly)\b|\bfluit\b", "Carburettor Float", "Carburettor Float"),
    (r"\bcarb(?:uret+or|urett+or|urat+or|urat+er|urater|uretor|urttor|orat+or)\b|\bcarb\.?\s*(?:assy|assembly|insulat|slide|jet|diaphragm|manifold|rubber|boot|piston)\b|\bchoke\s*(?:plunger|piss?t[oe]n)\b|\bneedle\s*jet\b|\bintake\s*manifold\b|\bmanifold\b", "Carburettor Assembly", "Carburettor Assembly"),
    (r"\badapt(?:or|er)\b|\badopter\b", "Adaptor", "Adaptor"),

    # --- Lock sets & keys ---
    (r"\block\s*set\b|\blockset\b|\bkey\s*set\b|\bignition\s*lock\b|\bsteering\s*lock\b|\bhandle\s*lock\b|\bseat\s*lock\b|\btank\s*(?:cap\s*)?lock\b|\btool\s*box\s*lock\b|\bkey\s*remote\b|\bsecurity\s*set\b|\bkey\s*blank\b|\b(?:side\s*panel|helmet|fuel\s*cap|petrol\s*cap)\s*lock\b|\block\s*(?:assy|comp|kit)\b", "Lock Set/Key Set", "Lock Set/Key Set"),

    # --- Mobile accessories (existing catalog categories) ---
    (r"\bgps\s*mount\b|\bmobile\s*(?:holder|mount|stand|bracket)\b|\bphone\s*(?:holder|mount|stand)\b", "Mobile Holder", "Mobile Holder"),
    (r"\b(?:mobile|mobil|mobie|usb|phone|socket|fast)\s*charger\b|\bcharging\s*(?:port|socket|usb)\b", "Mobile Charger", "Mobile Charger"),

    # --- Lights, visors, indicators, bulbs (handle glued H.l. / T.l. prefixes!) ---
    (r"\bh\.l\.\s*(?:visor|vizor|mask|firing|fairing|cowl|cowling)\b|\b(?:head\s*light|head\s*lamp|headlight|headlamp)\s*(?:visor|vizor|m?mask|cowl|cowling|fairing)\b|\bvisor\s*(?:comp|assy|set|hl|h\.l\.?|head)\b|\bvizor\b|\bv\d*mask\b|\bm?mask\b", "Head Light Visor/Mask", "Head Light Visor/Mask"),
    (r"\blight\s*assy\.?\s*rear\s*comb|\brear\s*comb(?:ination)?\s*(?:light|lamp)\b|\btail\s*(?:light|lamp|lens)\b|\brear\s*light\b|\bback\s*light\b|\bstop\s*lamp\b|\bnumber\s*plate\s*(?:light|lamp)\b|\bt\.l\.?(?=\s|$|[-/,(])", "Tail Light Assembly", "Tail Light Assembly"),
    (r"\b(?:indicator|blinker|winker|turn\s*signal|signal\s*light)\s*(?:flasher|buzzer)\b|\bflasher\b|\bbuzzer\b|\bflash\s*x\b|\bhazard\s*(?:module|flasher|kit|light|unit|system|switch)\b", "Indicator Flasher/Buzzer", "Indicator Flasher/Buzzer"),
    (r"\bindicator\b|\bblinker\b|\bwinker\b|\btraff?icator\b|\bturn\s*signal\b|\bside\s*signal\b|\bfront\s*winker\b|\brear\s*winker\b|\bind\s*assy\b", "Indicator Assembly", "Indicator Assembly"),
    (r"\blight\s*assy\.?\s*head\b|\bhead\s*(?:light|lamp|lt\.?)\b|\bheadlight\b|\bheadlamp\b|\bh\.l\.|\bdimmer(?:stat)?\b|\bbrightness\s*control\b|\bhead\s*lt\.?\s*bezel\b|\bbezel\s*(?:assy|assembly|lower\s*light)?\b", "Head Light Assembly", "Head Light Assembly"),
    (r"\bpilot\s*lamp\b|\bparking\s*(?:lamp|light)\b|\bposition\s*light\b|\bday\s*light\b|\bfog\s*(?:lamp|light)\b|\bauxil?ary\s*light\b|\baux\s*light\b|\bday\s*time\s*running\b|\bdrl\b|\bbulb\b|\bled\s*(?:lamp|light|bulb|spread|spot)\b|\bhalogen\b|\blicense\s*light\b|\blicence\s*light\b|\blamp\s*(?:assy|unit|comp|holder|socket|lens|glass)\b|\bhjg\s*(?:\d+\s*lens|original\s*mega\s*drive|mini\s*drive)\b", "Bulb/LED", "Bulb/LED"),

    # --- Swingarm / Suspension / Steering (incl. farak / farak balls / fork oil) ---
    (r"\bswing\s*arm\b|\bswingaram\b|\bswingarm\b|\brear\s*fork\b", "Swingarm Assembly", "Swingarm Assembly"),
    (r"\b(?:fork|farr?ak|steering)\s*(?:cone|con)\s*set\b|\bcone\s*set\b|\bconeset\b|\b(?:ball\s*)?racer\s*set\b|\bball\s*racer\b|\bball\s*set\b.*\bracer\b|\bbearing\s*steering\b|\brace\s*steering\b", "Fork Cone Set", "Fork Cone Set"),
    (r"\b(?:fork|farr?ak)\s*balls?\b|\bsteering\s*balls?\b", "Fork Balls", "Fork Balls"),
    (r"\b(?:fork|farr?ak)\s*oil\s*seal\b|\bfork\s*(?:dust\s*seal|seal)\b", "Fork Oil Seal & Dust Seal", "Fork Oil Seal & Dust Seal"),
    (r"\b(?:fork|farr?ak)\s*oil\b|\bshock\s*abso(?:r)?ber\s*oil\b|\bengine\s*oil\b|\blubricant\b|\bgear\s*oil\b|\bgrease\b|\bcoolant\b|\bmotul\b|\bcastrol\b|\bliqui\s*moly\b|\bmobil\s*oil\b|\bvalvoline\b|\bshell\s*(?:oil|advance)\b|\bracing\s*oil\b", "Engine Oil/Lubricant", "Engine Oil/Lubricant"),
    (r"\bsteering\s*stem\b|\bstem\s*(?:comp(?:leted?)?|assy)?\s*,?\s*(?:steering|strg)\b|\bstum\s*for\b|\bhandle\s*t\s*stem\b|\btee\s*stem\b|\bt\s*stem\b", "Handle T Stem", "Handle T Stem"),
    (r"\bshock\s*(?:absorber|upsorber|absober|abs\b)\b|\bshocksorber\b|\bshocker\b|\bshocks\b|\bmono\s*shock\b|\brear\s*cushion\b|\bsuspension\b", "Shock Absorber", "Shock Absorber"),
    (r"\bfork\b|\bfarr?ak\b|\btelescopic\b", "Fork Assembly/Pipe", "Fork Assembly/Pipe"),

    # --- Wheels, spokes, rims, hubs, tyres ---
    (r"\bspoke\s*(?:&|and)?\s*nipple\b|\bspokes?\b|\bnipple\s*set\b", "Spokes", "Spokes"),
    (r"\bwheel\s*rim\b|\brim\s*(?:front|rear|wheel|comp|assy)\b|\balloy\s*rim\b", "Wheel Rim", "Wheel Rim"),
    (r"\bwheel\s*hub\b|\bhub\s*(?:front|rear|wheel|comp|assy|sub)\b|\bcoupling\s*hub\b", "Wheel Hub", "Wheel Hub"),
    (r"\btyre\b|\btire\b|\binner\s*tube\b|\btyre\s*tube\b|\btube\s*(?:front|rear)\b", "Tyres & Tubes", "Tyres & Tubes"),
    (r"\balloy\s*wheel\b|\bwheel\s*(?:assy|assembly|comp|front|rear|sub|complete|set|cast|disc|mag|balancer|weight|rim)\b", "Wheel", "Wheel"),

    # --- Bearings & oil seals ---
    (r"\boil\s*seal\b|\bdust\s*seal\b|\bseal\s*(?:oil|dust|valve|crank|shaft|water\s*pump|kit|mechanical)\b", "Oil Seals", "Oil Seals"),
    (r"\bbearing\b|\bball\s*race\b|\bneedle\s*roller\b|\broller\s*bearing\b", "Bearings", "Bearings"),

    # --- Chain & sprocket ---
    (r"\bchain\s*(?:&|and)?\s*sprocket\s*kit\b|\bchain\s*kit\b|\bdrive\s*chain\s*kit\b|\bsprocket\s*kit\b", "Chain Sprocket Kit", "Chain Sprocket Kit"),
    (r"\bchain\s*(?:cover|case|guard|housing)\b|\bcase\s*(?:upper|under)\b", "Chain Cover", "Chain Cover"),
    (r"\bchain\s*tensioner\b|\btensioner\s*(?:assy|chain|cam)\b|\bcam\s*chain\s*tensioner\b", "Chain Tensioner", "Chain Tensioner"),
    (r"\bchain\s*adjust(?:er|or)\b", "Chain Adjuster", "Chain Adjuster"),
    (r"\bcam\s*chain\s*guide\b|\bchain\s*guide\b|\bchain\s*slider\b", "Cam Chain Guide", "Cam Chain Guide"),
    (r"\btiming\s*chain\b|\bcam\s*chain\b", "Timing Chain", "Timing Chain"),
    (r"\btiming\s*pad\b", "Timing Pad", "Timing Pad"),
    (r"\bchain\s*pad\b|\bchainpad\b", "Chain", "Chain Pad"),
    (r"\bchain\s*sprocket\b|\bsprocket\b", "Chain Sprocket", "Chain Sprocket"),
    (r"\bchain\s*(?:assy|drive|roller|lock|link|lube|spray|cleaner)?\b", "Chain", "Chain"),

    # --- Filters ---
    (r"\bair\s*(?:filter|cleaner)\b|\bcase\s*(?:sub\s*assy\s*)?air\s*c\b|\belement\s*(?:comp\.?\s*)?air\b|\bfilter\s*air\b", "Air Filter", "Air Filter"),
    (r"\boil\s*fil?ter\b|\bfilter\s*oil\b|\bstrainer\s*oil\b", "Oil Filter", "Oil Filter"),
    (r"\b(?:fuel|petro(?:l)?)\s*(?:filter|stai?ner)\b|\bfilter\s*(?:fuel|petrol)\b", "Fuel Filter", "Fuel Filter"),
    (r"\bfilter\b|\bstrainer\b", "Filters", "Filters"),

    # --- Clutch ---
    (r"\bclutch\s*(?:plate|disc|friction|steel)\b|\bfriction\s*plate\b|\bplate\s*clutch\b", "Clutch Plates", "Clutch Plates"),
    (r"\bweight\s*rollers?\b|\broller\s*(?:complete|set|kit|weight)\b|\bsliding\s*rollers?\b|\bhi[\s-]*torq\s*rollers?\b", "Clutch Roller", "Clutch Roller"),
    (r"\bclutch\s*(?:hub|cent(?:er|re)|boss|basket|housing|outer|inner|bell|shoe|drum|spring|lever|lifter|push|arm|yoke|assy|assembly|comp|kit|part|set|one\s*way|rotor|weight|roller)\b|\bone\s*way\s*clutch\b|\bvariator\b|\bcvt\s*set\b|\bboss\s*drive\b|\bface\s*comp\b|\bmovable\s*(?:drive|driven)\b|\bfixed\s*drive\b|\bdriven\s*(?:assembly|assy)\b|\bpull(?:ey|y)\b|\bprimary\s*driven\b|\bclutch\b", "Clutch Assembly/Parts", "Clutch Assembly/Parts"),

    # --- Electrical / Ignition / Starter / Sensors / Switches / Wiring ---
    (r"\bspark\s*plug\s*cap\b|\bplug\s*(?:cap|adapt(?:or|er))\b|\bnoise\s*suppressor\b", "Plug Cap", "Plug Cap"),
    (r"\bspark\s*plug\s*wire\b|\bht\s*(?:coil\s*)?wire\b|\bplug\s*wire\b", "Plug Wire", "Plug Wire"),
    (r"\bsparke?\s*plug\b|\bsleeve\s*plug\s*spark\b|\bplug\s*(?:standard|small)\b", "Spark Plug", "Spark Plug"),
    (r"\b(?:cdi|c\.d\.i\.?|c\s+d\s+i)\b|\btci\b|\bt\.c\.i\.?\b|\bh?ecu\b|\be\.c\.u\.?\b|\bfuel\s*x\b|\bpowertronic\b|\bunit\s*comp\s*spark\b|\bpower\s*box\b|\bigniter\b|\bcontrol\s*unit\b", "CDI Unit", "CDI Unit"),
    (r"\b(?:regulator|rectifier|r\.?r\.?\s*unit|rr\s*unit|regr\b|charging\s*coil\s*reg)\b", "Regulator Rectifier (R.R. Unit)", "Regulator Rectifier (R.R. Unit)"),
    (r"\bstarter\s*rel?a?y\b|\bstarter\s*rilay\b|\brelay\s*(?:starter|self)\b|\bsolenoid\b", "Starter Relay", "Starter Relay"),
    (r"\brelay\b", "Relay", "Relay"),
    (r"\bstarter\s*(?:motor|assy|assembly|unit|drive|bendix|bendex|clutch|gear|ball|brush)\b|\bmotor\s*(?:unit|assy|assembly)\s*,?\s*start(?:er)?\b|\bself\s*(?:motor|starter|assy|complete|roller|drive|gear|clutch|one\s*way)\b|\bbend[ie]x\b", "Starter Motor", "Starter Motor"),
    (r"\bcarbon\s*brush\b|\bself\s*brush\b|\bbrush\s*(?:set|kit|holder)\b", "Carbon/Self Brush", "Carbon/Self Brush"),
    (r"\bpick[\s-]*up\s*coil\b|\bpuls(?:e|er)\s*coil\b", "Pick-Up Coil", "Pick-Up Coil"),
    (r"\bignition\s*coil\b|\bht\s*coil\b|\bh\.t\.?\s*coil\b", "Ignition Coil", "Ignition Coil"),
    (r"\bcoil\s*plate\b|\bstator\b|\bmagneto\b|\bac\s*gen\b|\bmagnet\s*(?:assy|assembly|comp|coil|set|kit|plate|cover|wheel|rotor)?\b|\ba[er]mature\b|\brot[ao]r\s*(?:assy|assembly|comp|magneto|flywheel)\b|\bflywheel\b", "Coil Plate Assembly", "Coil Plate Assembly"),
    (r"\bcoil\b", "Coils", "Coils"),
    (r"\bwiring\s*harness\b|\bwire\s*harness\b|\bharness\s*(?:wire|wiring|main|sub|assy|assly|head|body|engine)\b|\bmain\s*wiring\b|\bwiring\s*kit\b|\bwire\s*(?:lead|sub|comp|assy)\b|\bwiring\b", "Wiring Harness/Kit", "Wiring Harness/Kit"),
    (r"\bhorn\b", "Horn", "Horn"),
    (r"\bbattery\b|\baccumulator\b", "Battery", "Battery"),
    (r"\bfuse\s*(?:box|case|holder|assy|kit|blade)?\b|\bfuses\b", "Fuse Case Assy", "Fuse Case Assy"),
    (r"\bsensor\b|\babs\s*unit\b|\bsender\s*unit\b|\bfuel\s*sender\b|\btherm(?:istor|ostat)\b|\btps\b|\blambda\b|\babs\s*ring\b", "Sensor", "Sensor"),
    (r"\bself\s*button\b|\bdipper\s*button\b|\bupper\s*dipper\b|\bswitch\b|\bsw\.?\s*(?:unit|assy|comp|handle|ign|ignition|starter|horn|dimmer|pass|kill|neutral|clutch|side\s*stand|combo|combination)\b", "Switches", "Switches"),

    # --- Fuel system ---
    (r"\bfu(?:el|le)\s*(?:pump|motor)\b|\bpump\s*(?:assy\.?\s*)?fuel\b|\bpetrol\s*pump\b", "Fuel Pump Assembly", "Fuel Pump Assembly"),
    (r"\bfuel\s*injector\b|\binjector\s*(?:assy|fuel)\b", "Fuel Injector", "Fuel Injector"),
    (r"\bfuel\s*tank\s*cap\b|\bpetrol\s*tank\s*cap\b|\btank\s*cap\b|\bcap\s*(?:comp\.?\s*)?fuel\b", "Fuel Tank Cap With Lock", "Fuel Tank Cap With Lock"),
    (r"\bfuel\s*(?:cock|cork|tap|petcock|valve)\b|\bpetro(?:l)?\s*(?:cock|cork|tap|petcock|valve)\b|\bcock\s*(?:assy|assembly)\b|\btap\s*cock\s*fuel\b|\bpetcock\b|\bpetrol\s*tee\b|\bcanister\b", "Fuel/Air Pipe", "Fuel Cock/Tap"),
    (r"\bfuel\s*tank\b|\bpetrol\s*tank\b|\bfull\s*tank\b|\b5speed\s*tank\b|\btank\s*(?:comp\.?\s*|assy\.?\s*)?fuel\b|\btank\s*unit\b|\btank\s*standard\b|\b(?:unit|assembly)\s*(?:assy|assembly|comp)?\.?\s*fuel\b|\bfuel\s*(?:gauge|guage|cuage|level|meter|float|unit|pro)\b", "Fuel Tank", "Fuel Tank"),
    (r"\bfuel\s*(?:pipe|hose|tube|line)\b|\bpetrol\s*(?:pipe|hose|tube)\b|\bair\s*(?:pipe|hose|tube|duct|boot)\b", "Fuel/Air Pipe", "Fuel/Air Pipe"),

    # --- Engine internals & gaskets (incl. misspellings: pisston, roker, anabond, dowels) ---
    (r"\bpiss?t[oe]n\s*(?:kit|set|ring|pin|assy|assembly|std|comp|0\.\d+)?\b|\bring\s*set\s*piss?t[oe]n\b|\bpiss?t[oe]n\b", "Piston Kit", "Piston Kit"),
    (r"\bcylinder\s*(?:kit|block|head|comp|assy|sleeve|liner|barrel)\b|\bengine\s*head\b|\bkit\s*cylinder\b|\bblock\s*(?:kit|piss?ton|cyl|cylinder)\b|\bhead\s*(?:comp\.?\s*)?cylinder\b|^cylinder$", "Cylinder Kit", "Cylinder Kit"),
    (r"\bhead\s*dowels?\b|\bdowels?\s*kit\b|\bdowel\s*pin\b", "Head Dowell Bush", "Head Dowell Bush"),
    (r"\bcrank\s*case\b|\bcrankcase\b|\bbalancer\s*(?:shaft|assy|assembly)\b|\bcase\s*(?:comp\.?\s*)?(?:left|right|lh|rh|engine|clutch|magneto|transmission|gear)\b", "Engine Parts", "Crank Case"),
    (r"\bcranks?\s*shaft\b|\bcrankshaft\b|\bconnecting\s*rod\b|\brod\s*connecting\b|\bcon\.?\s*rod\b|\bcrank\s*(?:assy|assembly|comp|pin|web|kit)\b", "Crankshaft/Connecting Rod", "Crankshaft/Connecting Rod"),
    (r"\bcam\s*shaft\b|\bcamshaft\b|\bcam\s*(?:assy|comp|sprocket|wheel|gear)\b", "Cam Shaft Assembly", "Cam Shaft Assembly"),
    (r"\broc?ker\s*(?:arm|set|shaft|assy)?\b|\btappet\b|\bpush\s*rod\b", "Rocker Set", "Rocker Set"),
    (r"\bvalve\s*(?:set|kit|intake|exhaust|inlet|guide|stem|spring|retainer|cotter|collet|shim|assy)\b|\binlet\s*valve\b|\bexhaust\s*valve\b|\bwall\s*set\b", "Valve Set", "Valve Set"),
    (r"\boil\s*pump\b|\bpump\s*(?:assy\.?\s*|assembly\s*)?oil\b", "Oil Pump", "Oil Pump"),
    (r"\bpacking\s*kit\b|\bgasket\s*kit\b|\bfull\s*packing\b|\bhalf\s*packing\b|\boverhaul\s*(?:kit|gasket)\b", "Engine Packing Kit", "Engine Packing Kit"),
    (r"\bservice\s*kit\b", "Service Kit", "Service Kit"),
    (r"\bgasket\b|\bpacking\b|\bo[\s-]*ring\b|\banabond\b|\bthree\s*bond\b", "Packing/Gasket", "Packing/Gasket"),
    (r"\boil\s*(?:tank|can|gauge|dipstick|level|lense|lens|glass|cooler|pipe|hose|drain|plug)\b|\bcooler\s*(?:comp\s*)?oil\b|\bgauge\s*oil\b", "Oil Parts", "Oil Parts"),

    # --- Transmission / Gears / Kick ---
    (r"\bgear\s*(?:lever|shifter|shift\s*pedal|pedal|change\s*pedal)\b|\bpedal\s*gear\b|\barm\s*change\b", "Gear Lever", "Gear Lever"),
    (r"\bgear\s*(?:shaft|set|box|kit|pinion|wheel|primary|secondary|idler|counter|main|drive|driven|shift|drum|fork|sector|segment|starter)\b|\bgears\b|\bcounter\s*shaft\b|\bmain\s*shaft\b|\bpinion\b", "Gears & Gear Sets", "Gears & Gear Sets"),
    (r"\bkick\s*(?:lever|pedal|arm|crank|ratchet|boss|shaft|spindle|starter|pinion|spring|gear|rubber|stop|assy|kit|part)\b|\bkicker\b|\bratchet\s*starter\b|\bratchet\b", "Kick Parts", "Kick Parts"),

    # --- Exhaust / Silencer ---
    (r"\bsilencer\b|\bexhaust\b|\bmuffler\b|\bdb\s*killer\b|\bnorifumi\b|\bbend\s*(?:pipe|pie|axile|x|assembly|assy)\b|\bfron\s*bend\b|\bheader\s*pipe\b|\bheat\s*shield\b|\bexhaust\s*pipe\b", "Silencer Assembly", "Silencer Assembly"),

    # --- Mirror, seat, speedometer, stands ---
    (r"\brear\s*view\s*mirrors?\b|\bside\s*(?:view\s*)?mirrors?\b|\bmirrors?\b|\brvm\b", "Mirror", "Mirror"),
    (r"\bseat\s*cover\b", "Seat Cover", "Seat Cover"),
    (r"\bseat\s*(?:cushion|foam|base|pan|plate|hinge|catch|stay|assy|assembly|comp|single|dual|pillion|rider|rear|front|backrest)?\b", "Seat Assembly", "Seat Assembly"),
    (r"\bspeedo\s*meter\b|\bspeedometer\b|\bammeter\b|\bscreen\s*protector\b|\binstrument\s*(?:cluster|panel|assy)\b|\bmeter\s*(?:assy|assembly|comp|case|glass|cover|visor|lens|panel|housing|digital|analog|console|lcd)\b|\btachometer\b|\bodo(?:meter)?\b|\bspeedo\b|\bconsole\s*assy\b|\bs\s*\.?\s*m\s*\.?\s*(?:assy|glass|case|box|drive|gear|kit|worm|wire|wiring)\b", "Speedo Meter Assembly", "Speedo Meter Assembly"),
    (r"\bside\s*stand\b|\bprop\s*stand\b", "Side Stand", "Side Stand"),
    (r"\bcent(?:er|re)\s*stand\b|\bmain\s*stand\b|\bdouble\s*stand\b|\bstand\s*(?:main|center|centre|assy|comp)\b", "Center Stand", "Center Stand"),
    (r"\bstand\b", "Stand", "Stand"),

    # --- Controls, handlebar, footrest, grip ---
    (r"\bhandle\s*bar\b|\bhandlebar\b|\bhandle\s*(?:pipe|tube|yoke|crown|holder|clamp|riser|weight|end|assy|comp|stay|bar)\b|\bbar\s*end\b|\bcounter\s*weight\b", "Handle Bar", "Handle Bar"),
    (r"\bgrip\s*(?:set|cover|rubber|rh|lh|throttle|handle)?\b|\bthrottle\s*(?:tube|pipe|grip|housing|body|assy)\b", "Grip Set", "Grip Set"),
    (r"\b(?:lev(?:er|ar)|liver\s*set)\b|\blever\s*(?:set|clutch|brake|front|rear|lh|rh|left|right|yoke|holder|choke|assy|comp)\b|\b(?:clutch|brake|choke)\s*lever\b", "Lever Set", "Lever Set"),
    (r"\bfoot\s*rest\b|\bfootrest\b|\bfoot\s*res\b|\bfoot\s*pegs?\b|\bfootpegs?\b|\bfloor\s*platform\b|\bpillion\s*(?:left|right|lh|rh)?\s*step\b|\bholder\s*(?:left|right|l|r)?\s*(?:side\s*)?step\b|\bstep\s*(?:assy|holder|pillion|rubber|bar|lh|rh)\b|\bfloor\s*board\b|\bfloorboard\b", "Footrest Assembly", "Footrest Assembly"),

    # --- Body, mudguard, fairing, panels, stickers, mats, carriers ---
    (r"\bfront\s*(?:mudguard|mud\s*guard|fender)\b|\b(?:mudguard|mud\s*guard|fender)\s*(?:front|fr\.?|frt)\b", "Front Mudguard", "Front Mudguard"),
    (r"\brear\s*(?:mudguard|mud\s*guard|fender|hugger)\b|\b(?:mudguard|mud\s*guard|fender)\s*(?:rear|rr\.?)\b|\b(?:tyre|tire)?\s*hugger\b", "Rear Mudguard", "Rear Mudguard"),
    (r"\bmud\s*flap\b|\bflap\b", "Mudguard Flap", "Mudguard Flap"),
    (r"\bmudguard\b|\bmud\s*guard\b|\bfender\b", "Mudguard", "Mudguard"),
    (r"\b(?:foot|floor)\s*trim\b", "Fiber Parts > Foot Trim", "Foot Trim"),
    (r"\bside\s*(?:panel|penal|pannel|cover|mask|shield|cowling|fairing|faring|skirt|moulding|trim)\b|\btank\s*scoop\b|\b(?:panel|penal|pannel)\s*(?:side|lh|rh|left|right|set|body|inner|outer|sub|rear|front|center|centre|comp)\b|\b(?:penal|pannel)\b", "Side Panel", "Side Panel"),
    (r"\bgarnish\b|\bside\s*ornament\b|\blower\s*body\b", "Garnish/Trim", "Garnish/Trim"),
    (r"\btail\s*(?:panel|cowl|cover|tidy|cap|piece|section)\b|\bseat\s*cowl\b|\brear\s*cowl\b|\bspoiler\b", "Tail Panel/Seat Cowl", "Tail Panel/Seat Cowl"),
    (r"\bfa[i]?ring\b|\bfront\s*(?:nose|mask|cowl|apron|panel|shield|beak|skirt|cowling|cap)\b|\bcowl(?:ing)?\b|\bvisor\b|\bmask\b|\bleg\s*shield\b|\bapron\b", "Fairing/Front Nose", "Fairing/Front Nose"),
    (r"\bsticker\b|\bdecal\b|\bmonogram\b|\blogos?\b|\bemblem\b|\bbadge\b|\bgraphic\b|\bstripe\b|\btape\s*wheel\b|\bmarking\b", "Sticker Set & Monogram Set", "Sticker Set & Monogram Set"),
    (r"\bnumber\s*plate\b|\blicense\s*plate\b|\blicence\s*plate\b|\breg(?:istration)?\s*plate\b", "Number Plate", "Number Plate"),
    (r"\bcarrier\b|\bluggage\s*rack\b|\btop\s*(?:rack|case)\b|\brear\s*rack\b|\bgrab\s*rail\b|\bgrab\s*handle\b|\bpillion\s*handle\b|\bback\s*rest\b|\bbox\s*carrier\b|\bbag\s*hook\b", "Carrier/Rack", "Carrier/Rack"),
    (r"\bfloor\s*mat\b|\bfoot\s*mat(?:t)?\b|\bdesigner\s*mat\b|\bcent(?:er|re)\s*mat\b|\bmat\s*(?:floor|foot|tank|rubber|set|swish)\b|\bmating\b", "Center Mat", "Center Mat"),

    # --- Drive belt, radiator, cooling, axles, hardware, rubber, covers, tools ---
    (r"\bfan\s*belts?\b|\bdrive\s*belts?\b|\bv[\s-]*belts?\b|\bbelts?\b", "Belt", "Belt"),
    (r"\baccelerator\s*mounting\b", "Throttle", "Throttle"),
    (r"\bradiator\b|\bcooling\s*fan\b|\bfan\s*(?:assy|assembly|comp|cooling|blade|shroud)\b|\bwater\s*pump\b|\bthermostat\b", "Cooling System", "Cooling System"),
    (r"\baxle\b|\bdrive\s*shaft\b|\blay\s*shaft\b|\bshaft\s*propeller\b|\bspindle\b|\b(?:half|rare|rear)\s*xl\b", "Axles", "Axles"),
    (r"\bbush(?:ing)?\b|\bdamper\b|\bcoupling\s*rubber\b", "Bush", "Bush"),
    (r"\bspring\b", "Spring", "Spring"),
    (r"\bbracket\b|\bbrkt\b|\bstay\b|\bclamp\b|\bengine\s*hanger\b", "Bracket", "Bracket"),
    (r"\b(?:nut|bolt|screw|stud|washer|rivet|circlip|e[\s-]*clip|clip|spacer|collar)\b", "Nut Bolt", "Nut Bolt"),
    (r"\bpin\b", "Pin", "Pin"),
    (r"\brubber\b|\bbeeding\b|\bplug\s*blind\b|\bboot\b|\bgaiter\b|\bgrommet\b|\bbellow\b|\bcushion\b|\b(?:knee|thigh|tank|insulator)\s*pads?\b|\bpad\s*(?:rubber|fuel|tank|side|knee|heat|stop)\b", "Rubber Parts", "Rubber Parts"),
    (r"\b(?:front|inner|bottom|rear)\s*body\b|\bbody\s*inner\b", "Body", "Body Parts"),
    (r"\b(?:lens|glass)\s*(?:assy|assembly)\b", "Head Light Assembly", "Head Light Lens/Glass"),
    (r"\bkey\s*chain\b|\bshowpiece\s*antenna\b|\bantenna\b|\baction\s*camera\s*(?:bike\s*)?mount\b|\bgps\s*tracker\b|\bpaddock\s*bobbin\b", "Accessories", "Accessories"),
    (r"\bwiper\s*motor\b", "Electrical", "Wiper Motor"),
    (r"\b(?:throttle|tharotal)\s*(?:body|assembly|assy)?\b|\bbody\s*throttleassembly\b", "Throttle", "Throttle"),
    (r"\bcover\b|\bcov\.\s*(?:fr|rr|lh|rh|side|center|centre|front|rear|head|body)\b|\bshroud\b|\bgrill\b|\bcap\b|\bhousing\b|\bguard\b|\bshield\b|\blid\b|\bbox\b|\bdoor\b", "Cover", "Cover"),
    (r"\bplate\b|\bflange\b|\bdisc\b|\bdisk\b|\bholder\b|\bframe\b|\bchassis\b", "Plate", "Plate"),
    (r"\bpipe\b|\bhose\b|\btube\b|\bduct\b|\bjoint\b", "Pipe", "Pipe"),
    (r"\btool\s*(?:kit|bag|box|set|pouch)?\b|\bspanner\b|\bwrench\b|\bscrew\s*driver\b|\bpull(?:er|ar)\b", "Tools & Spanners", "Tools & Spanners"),
    (r"\bcloth\b|\bpolish\b|\bcleaner\b|\bwax\b|\bshampoo\b|\bspray\b|\bceramic\b|\bmicro\s*fi(?:ber|bre)\b|\brubbing\s*compound\b|\bscratch\s*remover\b", "Cleaning & Care", "Cleaning & Care"),
    (r"\bbalaclava\b|\bhelmet\b|\bknee\s*guard\b|\brain\s*coat\b|\bintercom\b|\bbluetooth\s*headset\b|\bpannier\b|\btravel\s*bag\b|\briding\s*(?:gear|gloves?|jacket|pants?|boots?)\b|\bjacket\b", "Riding Gear", "Riding Gear"),
]

_INFERENCE_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(pattern, re.IGNORECASE), category, part_type)
    for pattern, category, part_type in _INFERENCE_RULE_DEFS
]


def _normalize_name_for_inference(part_name: str) -> str:
    """Normalize part name for deterministic keyword matching while preserving dots in abbreviations."""
    text = part_name.lower()
    # Replace common separators with spaces, preserving dots for abbreviations like h.l. / t.l. / r.r.
    text = re.sub(r"[-/,|()\[\]{}_–—:+&*#@!?;]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def infer_category_and_part_type(part_name: str | None) -> tuple[str, str] | None:
    """Deterministically infer (category_name, part_type) from a part name.

    Returns None when no safe rule matches (caller leaves category as 'Uncategorized').
    """
    if not part_name or not part_name.strip():
        return None
    normalized = _normalize_name_for_inference(part_name)
    for pattern, category, part_type in _INFERENCE_RULES:
        if pattern.search(normalized):
            return (category, part_type)
    return None


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def normalize_category_path(raw: str | None) -> str:
    """Normalize category paths containing '>'.

    Splits on '>', trims each segment, removes empty or junk placeholder segments,
    and rejoins with ' > '. Falls back to 'Uncategorized' when nothing valid remains.
    """
    if not raw:
        return "Uncategorized"
    segments = [
        seg.strip()
        for seg in raw.split(">")
        if seg.strip() and seg.strip().lower() not in _JUNK_CATEGORY_TOKENS
    ]
    if not segments:
        return "Uncategorized"
    return " > ".join(segments)


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


# --- Task V2d: Deterministic part-number & part-name cleanup ---

_INTERNAL_SKU_RE = re.compile(r"^(?:ibs\d+|[0-9a-f]{8})$", re.IGNORECASE)
_OEM_TWO_LETTER_SIX_DIGIT_RE = re.compile(r"^[A-Za-z]{2}\d{6}$")
_KNOWN_MAKES_SET = {
    "hero",
    "honda",
    "bajaj",
    "tvs",
    "yamaha",
    "suzuki",
    "royal",
    "enfield",
    "enfeild",
    "ktm",
    "aprilia",
    "vespa",
    "piaggio",
    "mahindra",
    "kinetic",
    "lml",
    "jawa",
    "yezdi",
    "bmw",
    "husqvarna",
    "ola",
    "ather",
}
_PART_NOUN_IN_TAIL_RE = re.compile(
    r"\b(?:brake|break|brack|shoe|pad|cable|clutch|chain|sprocket|belt|"
    r"filter|bearing|seal|gasket|packing|piston|pisston|cylinder|block|crank|cam|"
    r"rocker|roker|valve|wall|push\s*rod|plug|coil|cdi|tci|ecu|relay|horn|battery|"
    r"wiring|harness|switch|sw|fuse|sensor|light|lamp|bulb|led|tail|indicator|"
    r"winker|blinker|trafficator|traficator|mirror|visor|vizor|mask|cowl|panel|penal|"
    r"pannel|fairing|faring|mudguard|fender|hugger|bumper|guard|crashguard|sariguard|"
    r"tank|pump|injector|carb|carburat|carburatt|carborat|float|fluit|throttle|choke|"
    r"kick|ratchet|gear|shaft|lever|handle|grip|foot|step|peg|stand|seat|speedo|meter|"
    r"lock|lockset|key|fork|farak|shock|monoshock|swing|axle|spoke|rim|hub|wheel|tyre|"
    r"tire|tube|silencer|exhaust|muffler|radiator|fan|bracket|braket|clamp|stay|cover|"
    r"plate|mat|mating|sticker|decal|monogram|logo|emblem|carrier|rack|rail|backrest|"
    r"oil|grease|coolant|polish|cleaner|cloth|charger|holder|mount|caliper|calliper|"
    r"callipar|master|rotor|stator|magnet|bendix|bendex|bush|spring|bolt|nut|screw|"
    r"washer|pin|clip|pipe|hose|rubber|boot|gaiter|pedal|flange|bezel|lens|grill|"
    r"shroud|hook|weight|spacer|collar|roller|pulley|pully|variator|damper|tappet|"
    r"dowel|manifold|petcock|cock|flasher|buzzer|hazard|rectifier|regulator|starter|"
    r"motor|service|tool|spanner|wrench|puller|spoiler|platform|belly|screen|"
    r"protector|balaclava|helmet|gloves|jacket|keychain|adaptor|adapter|strainer|"
    r"compound|remover|joint|decompression|ammeter|strip|trim|garnish|ornament|"
    r"beak|apron|shield|hinge|catch|latch|buckle|strap|cord|bungee|wiper|nozzle|jet|"
    r"needle|slide|diaphragm|sleeve|liner|barrel|stud|rivet|circlip|grommet|bellow|"
    r"cushion|foam)\b",
    re.IGNORECASE,
)
_LEADING_NOISE_PART_NUM_RE = re.compile(r"^[?.,\s]+(?=[A-Za-z0-9])")
_LEADING_CODE_RE = re.compile(
    r"^(\d{5,8}/[A-Za-z0-9]{1,3}|\d{6,8})(?:\s*[-–—:,]?\s+)(.+)$"
)
_LEADING_UNIT_FOLLOW_RE = re.compile(r"^(?:cc|km|ml|l|ltr|ltrs|mm|cm|in|inch|nos|pcs|pc|v|w|ah)\b", re.IGNORECASE)
_TRAILING_GENERIC_FITMENT_RE = re.compile(
    r"\s+for\s+(?:all\s+models?|thunder\s*bird(?:\s*\d+\s*cc)?)\s*$",
    re.IGNORECASE,
)
_VEHICLE_MAKE_TAIL_RE = re.compile(
    r"(?:[\s\-–—|,;/]+)(?:(?:fit|fits|suitable|compatible)?\s*(?:for|with)\s+)?"
    r"(?:hero\s+honda|tvs[\s\-]+suzuki|royal\s+enfield|royal\s+enfeild|"
    r"hero|honda|bajaj|tvs|yamaha|suzuki|ktm|aprilia|vespa|piaggio|"
    r"mahindra|kinetic|lml|jawa|yezdi|bmw|husqvarna|ola|ather)\b.*$",
    re.IGNORECASE,
)
_TRAILING_FIT_WORD_RE = re.compile(r"\s+(?:fit|fits|suitable|compatible)\s*$", re.IGNORECASE)
_FITMENT_TAIL_AFTER_PNO_RE = re.compile(
    r"(?:\b(?:bs[\s-]*(?:3|4|6|iii|iv|vi)|es/ks|ks/es|comfortech|ug\d|"
    r"19\d\d|20\d\d)\b|\b[A-Za-z]+-\d{2,3}\b)",
    re.IGNORECASE,
)
_TRAILING_OEM_TAG_RE = re.compile(r"\s*\(oem\)\s*,?\s*$", re.IGNORECASE)
_TRAILING_QCODE_RE = re.compile(r",?\s*\?([A-Za-z0-9][A-Za-z0-9./_-]{2,})\s*$")
_PNO_MARKER_RE = re.compile(
    r"(?:\s*[|,;:/\-–—]\s*)?\b(?:p\.?\s*no\.?|part\s*(?:no\.?|number))\s*[:#.\-–—]?\s*([A-Za-z0-9][A-Za-z0-9./_-]{2,})",
    re.IGNORECASE,
)
_GENERIC_NAMES_AFTER_STRIP = {
    "set",
    "kit",
    "assy",
    "assembly",
    "comp",
    "complete",
    "part",
    "parts",
    "unit",
    "cover",
    "plate",
    "bracket",
    "rubber",
    "pipe",
    "cable",
    "filter",
    "seal",
    "bolt",
    "nut",
    "pin",
    "spring",
    "bush",
    "gear",
    "pad",
    "shoe",
    "lamp",
    "light",
    "coil",
    "switch",
    "mirror",
    "stand",
    "guard",
    "chain",
    "lever",
    "panel",
    "holder",
    "glass",
    "lens",
    "cap",
    "box",
    "case",
    "mat",
    "rod",
    "ring",
    "clip",
    "hose",
    "wire",
    "plug",
    "valve",
    "fork",
    "shaft",
    "arm",
    "drum",
    "rim",
    "hub",
    "wheel",
}


def is_internal_part_number(value: str | None) -> bool:
    """Return True when part number is blank or matches internal/serial/hash SKU patterns."""
    if not value or not value.strip():
        return True
    text = value.strip()
    if _OEM_TWO_LETTER_SIX_DIGIT_RE.match(text):
        return False
    return bool(_INTERNAL_SKU_RE.match(text))


def clean_part_number(raw: str | None) -> tuple[str | None, bool]:
    """Strip leading '?' or '.' noise when the remainder is an alphanumeric code.

    Never invents a part number. Returns (cleaned_number, was_cleaned).
    """
    if raw is None:
        return None, False
    text = raw.strip()
    if not text:
        return None, False
    if _LEADING_NOISE_PART_NUM_RE.match(text):
        stripped = _LEADING_NOISE_PART_NUM_RE.sub("", text).strip()
        if stripped and re.search(r"[A-Za-z0-9]", stripped) and " " not in stripped:
            return stripped, True
    return text, False


def _sanitize_extracted_code(code: str) -> str | None:
    cleaned = code.strip().rstrip(".,;:)")
    if len(cleaned) < 3:
        return None
    if not re.search(r"\d", cleaned):
        return None
    return cleaned


def _finalize_cleaned_name(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s*([,|;])\s*\1+", r"\1", text)
    text = re.sub(r"^[\s,|;/\-–—:?]+", "", text)
    text = re.sub(r"[\s,|;/\-–—:?]+$", "", text)
    text = re.sub(r"\s*\|\s*(?=\||$)", "", text)
    text = re.sub(r"\s+([,;])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _is_meaningful_name(candidate: str) -> bool:
    if len(candidate) < 5:
        return False
    words = [w for w in re.split(r"[^A-Za-z0-9]+", candidate.lower()) if w]
    if not words:
        return False
    # Never collapse name down to pure digits/part-code or brand-name-only!
    if all(w.isdigit() or w in _KNOWN_MAKES_SET for w in words):
        return False
    if len(words) == 1 and words[0] in _GENERIC_NAMES_AFTER_STRIP:
        return False
    return True


def clean_part_name_and_number(
    raw_name: str,
    raw_part_number: str | None,
    compatibility_text: str | None,
) -> dict[str, object]:
    """Deterministically extract/clean part number and remove clutter from part name.

    Returns a dict with:
      part_name, part_number, name_cleaned, number_cleaned,
      embedded_extracted, internal_replaced, ambiguous_conflict, conflict_detail
    """
    orig_name = raw_name.strip()
    orig_num = _clean_text(raw_part_number)
    cleaned_num, num_stripped = clean_part_number(orig_num)

    explicit_codes: list[str] = []
    # 1. Trailing ,?CODE
    trail_match = _TRAILING_QCODE_RE.search(orig_name)
    trail_code: str | None = None
    if trail_match:
        cand = _sanitize_extracted_code(trail_match.group(1))
        if cand:
            trail_code = cand
            explicit_codes.append(cand)

    # 2. Explicit P.NO / P No / Part No markers
    pno_matches = list(_PNO_MARKER_RE.finditer(orig_name))
    pno_codes: list[str] = []
    for m in pno_matches:
        cand = _sanitize_extracted_code(m.group(1))
        if cand:
            pno_codes.append(cand)
            explicit_codes.append(cand)

    distinct_codes: dict[str, str] = {}
    for code in explicit_codes:
        distinct_codes.setdefault(code.lower(), code.upper())

    final_num = cleaned_num
    embedded_extracted = False
    leading_extracted = False
    internal_replaced = False
    ambiguous_conflict = False
    conflict_detail: str | None = None

    if len(distinct_codes) > 1:
        ambiguous_conflict = True
        conflict_detail = f"multiple embedded codes {sorted(distinct_codes.values())} vs {cleaned_num!r}"
    elif len(distinct_codes) == 1:
        ext_code = next(iter(distinct_codes.values()))
        if cleaned_num is None or is_internal_part_number(cleaned_num):
            had_internal = cleaned_num is not None
            final_num = ext_code
            embedded_extracted = True
            internal_replaced = had_internal
        elif ext_code.lower() != cleaned_num.lower():
            ambiguous_conflict = True
            conflict_detail = f"embedded {ext_code!r} vs existing {cleaned_num!r}"

    # 2b. Leading code extraction (e.g. "146450 Royal Enfield...", "580387/d Accelerator Cable...")
    # Only when no explicit P.NO/,?CODE was found, token is 5-8 digits/slash or 6-8 digits,
    # not followed by a unit like 'cc'/'nos', and remaining name is meaningful.
    leading_code_to_strip: str | None = None
    if not explicit_codes:
        lm = _LEADING_CODE_RE.match(orig_name)
        if lm:
            lead_tok = lm.group(1).upper()
            lead_rest = lm.group(2).strip()
            if not _LEADING_UNIT_FOLLOW_RE.match(lead_rest) and _is_meaningful_name(lead_rest):
                if cleaned_num is None or is_internal_part_number(cleaned_num):
                    had_internal = cleaned_num is not None
                    final_num = lead_tok
                    embedded_extracted = True
                    leading_extracted = True
                    internal_replaced = had_internal
                    leading_code_to_strip = lm.group(1)
                elif lead_tok.lower() == cleaned_num.lower():
                    leading_code_to_strip = lm.group(1)

    # 3. Clean name conservatively
    name = orig_name

    # Remove leading extracted/duplicated code token
    if leading_code_to_strip is not None:
        lm2 = _LEADING_CODE_RE.match(name)
        if lm2:
            cand = _finalize_cleaned_name(lm2.group(2))
            if _is_meaningful_name(cand):
                name = cand
                # Remove redundant leading "Royal Enfield" when compatibility already identifies it
                if compatibility_text and "royal enfield" in compatibility_text.lower():
                    re_cand = re.sub(r"^royal\s+enfield\s+", "", name, flags=re.IGNORECASE).strip()
                    if _is_meaningful_name(re_cand):
                        name = re_cand

    # Remove trailing ,?CODE
    if trail_code is not None:
        name = _TRAILING_QCODE_RE.sub("", name)

    # Remove P.NO / Part No marker segment (and trailing vehicle/model/year fitment tail when safe)
    if pno_matches and not ambiguous_conflict:
        first_pno = pno_matches[0]
        prefix = _finalize_cleaned_name(name[: first_pno.start()])
        tail = name[first_pno.end() :].strip()
        if (
            compatibility_text
            and prefix
            and _is_meaningful_name(prefix)
            and tail
            and _FITMENT_TAIL_AFTER_PNO_RE.search(tail)
        ):
            name = prefix
        else:
            name = _PNO_MARKER_RE.sub(" ", name)
    elif pno_matches and ambiguous_conflict:
        # Remove only markers whose code matches the kept number (leave conflicting marker untouched)
        if final_num:
            name = _PNO_MARKER_RE.sub(
                lambda m: " "
                if (_sanitize_extracted_code(m.group(1)) or "").lower() == final_num.lower()
                else m.group(0),
                name,
            )

    # Remove standalone duplicated current/final part number token (non-internal, len >= 4)
    if final_num and not is_internal_part_number(final_num) and len(final_num) >= 4:
        base_num = re.sub(r"-\d{2,5}$", "", final_num)
        tokens_to_strip = [final_num]
        if len(base_num) >= 7 and base_num != final_num:
            tokens_to_strip.append(base_num)
        for tok in tokens_to_strip:
            num_pat = re.compile(
                rf"(?<![A-Za-z0-9/]){re.escape(tok)}(?![A-Za-z0-9/])",
                re.IGNORECASE,
            )
            candidate = _finalize_cleaned_name(num_pat.sub(" ", name))
            if candidate != name and _is_meaningful_name(candidate):
                name = candidate

    # Remove trailing compatibility/vehicle/OEM tail ONLY when compatibility column is present and safe
    if compatibility_text and len(compatibility_text.strip()) >= 4:
        compat_clean = compatibility_text.strip()
        # 1. Exact trailing compatibility suffix
        suffix_pat = re.compile(
            rf"(?:\s+(?:for|suitable\s+for|compatible\s+(?:with|for))\s+|\s*[\-|–—,/]\s*){re.escape(compat_clean)}\s*$",
            re.IGNORECASE,
        )
        if suffix_pat.search(name):
            candidate = _finalize_cleaned_name(suffix_pat.sub("", name))
            if _is_meaningful_name(candidate):
                name = candidate

        # 2. Trailing vehicle make/model/variant tail (e.g. "Royal Enfield Classic Double Disc", "Tvs Victor Gx 100 (oem)")
        # Only strip when:
        #   - matched make word is present in compatibility_text
        #   - tail does NOT contain a part-type noun (protects "888299 Royal Enfield Bullet Push Rod Kit")
        #   - remainder is still meaningful (not pure digits / brand-only / single generic word)
        make_match = _VEHICLE_MAKE_TAIL_RE.search(name)
        if make_match:
            matched_tail = make_match.group(0)
            compat_low = compat_clean.lower()
            tail_first_tokens = re.findall(r"[a-z]+", matched_tail.lower())
            make_tok = next(
                (t for t in tail_first_tokens if t not in {"fit", "fits", "for", "suitable", "compatible", "with"}),
                "",
            )
            has_explicit_for = bool(re.match(r"^[\s\-–—|,;/]+(?:fit|fits|suitable|compatible)?\s*(?:for|with)\s+", matched_tail, re.I))
            if (
                make_tok
                and (make_tok in compat_low or (make_tok == "enfeild" and "enfield" in compat_low))
                and (has_explicit_for or not _PART_NOUN_IN_TAIL_RE.search(matched_tail))
            ):
                candidate = _finalize_cleaned_name(name[: make_match.start()])
                candidate = _finalize_cleaned_name(_TRAILING_FIT_WORD_RE.sub("", candidate))
                candidate = _finalize_cleaned_name(_TRAILING_OEM_TAG_RE.sub("", candidate))
                # Guard: if candidate still ends with a vehicle make token (e.g. "Bando Fan Belt-mahindra"), pull back cleanly!
                prev_make = _VEHICLE_MAKE_TAIL_RE.search(candidate)
                if prev_make:
                    cand2 = _finalize_cleaned_name(candidate[: prev_make.start()])
                    if _is_meaningful_name(cand2):
                        candidate = cand2
                if _is_meaningful_name(candidate):
                    name = candidate

        # 3. Trailing "For <Model>" / "- <Model>" matching a semicolon-separated compatibility entry
        if "for " in name.lower() or " - " in name:
            for part_compat in [c.strip() for c in compat_clean.split(";") if len(c.strip()) >= 4]:
                c_pat = re.compile(
                    rf"(?:\s+for\s+|\s*[\-|–—,/]\s*){re.escape(part_compat)}\s*$",
                    re.IGNORECASE,
                )
                if c_pat.search(name):
                    candidate = _finalize_cleaned_name(c_pat.sub("", name))
                    if _is_meaningful_name(candidate):
                        name = candidate
                        break

    # Clean dangling trailing generic fitment ("For All Models", "For Thunder Bird 350 Cc")
    if compatibility_text and _TRAILING_GENERIC_FITMENT_RE.search(name):
        candidate = _finalize_cleaned_name(_TRAILING_GENERIC_FITMENT_RE.sub("", name))
        if _is_meaningful_name(candidate):
            name = candidate

    # Clean dangling trailing "(oem)" tag if compatibility was already stripped
    if compatibility_text and _TRAILING_OEM_TAG_RE.search(name):
        candidate = _finalize_cleaned_name(_TRAILING_OEM_TAG_RE.sub("", name))
        if _is_meaningful_name(candidate):
            name = candidate

    name = _finalize_cleaned_name(name)
    if not name:
        name = orig_name

    name_cleaned = name != orig_name
    number_cleaned = num_stripped and not embedded_extracted

    return {
        "part_name": name,
        "part_number": final_num,
        "name_cleaned": name_cleaned,
        "number_cleaned": number_cleaned,
        "embedded_extracted": embedded_extracted,
        "leading_extracted": leading_extracted,
        "internal_replaced": internal_replaced,
        "ambiguous_conflict": ambiguous_conflict,
        "conflict_detail": conflict_detail,
    }


def load_catalog_rows(csv_gz_path: Path) -> tuple[list[dict[str, object]], dict[str, object], list[tuple[int, str]]]:
    """Read and validate .csv.gz catalog rows without writing to the database."""
    if not csv_gz_path.is_file():
        raise FileNotFoundError(f"Catalog file not found: {csv_gz_path}")

    rows: list[dict[str, object]] = []
    skipped: list[tuple[int, str]] = []
    part_num_counts: Counter[str] = Counter()
    inferred_category_counts: Counter[str] = Counter()
    sample_remaining_uncategorized: list[str] = []
    sample_cleanups: list[dict[str, str | None]] = []
    sample_conflicts: list[dict[str, str | None]] = []
    target_example_codes = {"PF551412", "PF161248", "594691/A", "N2110130", "JZ351208", "146450", "580387/D", "594715/A"}
    total_len_before = 0
    total_len_after = 0
    max_len_before = 0
    max_len_after = 0
    valid_name_rows = 0
    stats: dict[str, object] = {
        "total_rows": 0,
        "blank_part_numbers": 0,
        "blank_brands": 0,
        "blank_part_types": 0,
        "blank_categories": 0,
        "blank_compatibilities": 0,
        "inferred_categories": 0,
        "remaining_uncategorized": 0,
        "names_cleaned": 0,
        "names_shortened": 0,
        "embedded_numbers_extracted": 0,
        "leading_codes_extracted": 0,
        "part_numbers_cleaned": 0,
        "internal_numbers_replaced": 0,
        "ambiguous_number_conflicts": 0,
    }

    with gzip.open(csv_gz_path, "rt", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        headers = [h.strip() for h in (reader.fieldnames or [])]
        if headers != EXPECTED_HEADERS:
            raise ValueError(
                f"Invalid headers: expected {EXPECTED_HEADERS}, got {headers}"
            )

        for idx, raw in enumerate(reader, start=1):
            stats["total_rows"] = int(stats["total_rows"]) + 1
            raw_part_name = _clean_text(raw.get("Part Name"))
            if not raw_part_name:
                skipped.append((idx, "blank Part Name"))
                continue

            raw_part_number = _clean_text(raw.get("Part Number"))
            brand = _clean_text(raw.get("Brand"))
            part_type = _clean_text(raw.get("Part Type"))
            raw_category = _clean_text(raw.get("Category"))
            compatibility = _clean_text(raw.get("Compatibility"))

            cleanup = clean_part_name_and_number(raw_part_name, raw_part_number, compatibility)
            part_name = str(cleanup["part_name"])
            part_number = cleanup["part_number"]  # type: ignore[assignment]

            valid_name_rows += 1
            b_len = len(raw_part_name)
            a_len = len(part_name)
            total_len_before += b_len
            total_len_after += a_len
            if b_len > max_len_before:
                max_len_before = b_len
            if a_len > max_len_after:
                max_len_after = a_len
            if a_len < b_len:
                stats["names_shortened"] = int(stats["names_shortened"]) + 1

            if cleanup["name_cleaned"]:
                stats["names_cleaned"] = int(stats["names_cleaned"]) + 1
            if cleanup["embedded_extracted"]:
                stats["embedded_numbers_extracted"] = int(stats["embedded_numbers_extracted"]) + 1
            if cleanup["leading_extracted"]:
                stats["leading_codes_extracted"] = int(stats["leading_codes_extracted"]) + 1
            if cleanup["number_cleaned"]:
                stats["part_numbers_cleaned"] = int(stats["part_numbers_cleaned"]) + 1
            if cleanup["internal_replaced"]:
                stats["internal_numbers_replaced"] = int(stats["internal_numbers_replaced"]) + 1
            if cleanup["ambiguous_conflict"]:
                stats["ambiguous_number_conflicts"] = int(stats["ambiguous_number_conflicts"]) + 1
                if len(sample_conflicts) < 15:
                    sample_conflicts.append(
                        {
                            "row": str(idx),
                            "name": raw_part_name,
                            "number": raw_part_number,
                            "detail": str(cleanup["conflict_detail"] or ""),
                        }
                    )

            is_target_example = (
                part_number is not None and part_number.upper() in target_example_codes
            ) and (cleanup["name_cleaned"] or cleanup["number_cleaned"] or cleanup["embedded_extracted"])
            if is_target_example or (
                len(sample_cleanups) < 12
                and (cleanup["embedded_extracted"] or cleanup["number_cleaned"] or (cleanup["name_cleaned"] and idx % 50 == 0))
            ):
                if is_target_example or not any(s["after_num"] == part_number and s["after_name"] == part_name for s in sample_cleanups):
                    sample_cleanups.append(
                        {
                            "row": str(idx),
                            "before_name": raw_part_name,
                            "after_name": part_name,
                            "before_num": raw_part_number,
                            "after_num": part_number,
                        }
                    )

            if part_number is None:
                stats["blank_part_numbers"] = int(stats["blank_part_numbers"]) + 1
            else:
                part_num_counts[_norm(part_number)] += 1
            if brand is None:
                stats["blank_brands"] = int(stats["blank_brands"]) + 1
            if part_type is None:
                stats["blank_part_types"] = int(stats["blank_part_types"]) + 1
            if compatibility is None:
                stats["blank_compatibilities"] = int(stats["blank_compatibilities"]) + 1

            normalized_category = normalize_category_path(raw_category)
            raw_category_blank = normalized_category == "Uncategorized"
            category_inferred = False
            inferred_part_type: str | None = None

            if raw_category_blank:
                stats["blank_categories"] = int(stats["blank_categories"]) + 1
                inferred = infer_category_and_part_type(part_name) or infer_category_and_part_type(raw_part_name)
                if inferred is not None:
                    normalized_category, inferred_type = inferred
                    category_inferred = True
                    stats["inferred_categories"] = int(stats["inferred_categories"]) + 1
                    inferred_category_counts[normalized_category] += 1
                    if part_type is None:
                        part_type = inferred_type
                        inferred_part_type = inferred_type
                else:
                    stats["remaining_uncategorized"] = int(stats["remaining_uncategorized"]) + 1
                    if len(sample_remaining_uncategorized) < 25:
                        sample_remaining_uncategorized.append(part_name)

            rows.append(
                {
                    "row_number": str(idx),
                    "source_key": f"{CATALOG_SOURCE}:{idx}",
                    "part_name": part_name,
                    "part_number": part_number,
                    "brand": brand,
                    "part_type": part_type,
                    "inferred_part_type": inferred_part_type,
                    "category": normalized_category,
                    "raw_category_blank": raw_category_blank,
                    "category_inferred": category_inferred,
                    "compatibility_text": compatibility,
                }
            )

    stats["duplicate_part_number_extra_rows"] = sum(
        cnt - 1 for cnt in part_num_counts.values() if cnt > 1
    )
    stats["distinct_non_blank_part_numbers"] = len(part_num_counts)
    stats["skipped_rows"] = len(skipped)
    stats["avg_name_len_before"] = round(total_len_before / valid_name_rows, 1) if valid_name_rows else 0.0
    stats["avg_name_len_after"] = round(total_len_after / valid_name_rows, 1) if valid_name_rows else 0.0
    stats["max_name_len_before"] = max_len_before
    stats["max_name_len_after"] = max_len_after
    stats["top_inferred_categories"] = inferred_category_counts.most_common(25)
    stats["sample_remaining_uncategorized"] = sample_remaining_uncategorized
    stats["sample_cleanups"] = sample_cleanups
    stats["sample_conflicts"] = sample_conflicts
    return rows, stats, skipped


def import_catalog(
    db: Session,
    csv_gz_path: Path,
    *,
    apply: bool = False,
    batch_size: int = 2000,
    progress_callback: Callable[[int, int, int, int, float], None] | None = None,
    progress_every: int = 10000,
) -> dict[str, object]:
    """Run dry-run or batched idempotent catalog import/merge against db."""
    started_at = time.monotonic()
    rows, stats, skipped = load_catalog_rows(csv_gz_path)
    total_valid_rows = len(rows)

    existing_cats: dict[str, Category] = {
        _norm(c.name): c for c in db.execute(select(Category)).scalars().all()
    }
    cat_id_by_key: dict[str, int] = {k: c.id for k, c in existing_cats.items()}
    cat_name_by_id: dict[int, str] = {c.id: c.name for c in existing_cats.values()}
    needed_cat_keys: dict[str, str] = {}
    for row in rows:
        cat_name = str(row["category"])
        needed_cat_keys.setdefault(_norm(cat_name), cat_name)

    cats_to_create = [
        name for key, name in sorted(needed_cat_keys.items()) if key not in existing_cats
    ]

    # Preload existing parts for fast, deterministic in-memory matching
    existing_parts = db.execute(select(Part)).scalars().all()
    by_source_key: dict[str, Part] = {}
    by_part_number: dict[str, list[Part]] = defaultdict(list)
    by_strong_combo: dict[tuple[str, str, str], list[Part]] = defaultdict(list)

    for part in existing_parts:
        if part.source_key:
            by_source_key[part.source_key] = part
        if part.part_number:
            by_part_number[_norm(part.part_number)].append(part)
        if part.part_name and part.brand and part.compatibility_text:
            by_strong_combo[
                (_norm(part.part_name), _norm(part.brand), _norm(part.compatibility_text))
            ].append(part)

    matched_existing_ids: set[int] = set()
    matched_replaced = 0
    matched_unchanged = 0
    existing_name_changes = 0
    existing_number_changes = 0
    existing_category_changes = 0
    existing_category_preserved_owner = 0
    new_to_add = 0
    ambiguous_matches = 0
    pending_writes = 0

    if apply and cats_to_create:
        for cat_name in cats_to_create:
            cat = Category(name=cat_name)
            db.add(cat)
            existing_cats[_norm(cat_name)] = cat
        db.commit()
        for key, cat in existing_cats.items():
            cat_id_by_key[key] = cat.id
            cat_name_by_id[cat.id] = cat.name

    for idx, row in enumerate(rows, start=1):
        source_key = str(row["source_key"])
        part_name = str(row["part_name"])
        part_number = row["part_number"]
        brand = row["brand"]
        part_type = row["part_type"]
        inferred_part_type = row["inferred_part_type"]
        cat_name = str(row["category"])
        raw_category_blank = bool(row["raw_category_blank"])
        category_inferred = bool(row["category_inferred"])
        compatibility_text = row["compatibility_text"]

        matched: Part | None = None
        is_ambiguous = False

        # 1. Exact source_key from previous import
        if source_key in by_source_key:
            matched = by_source_key[source_key]

        # 2. Normalized non-blank part_number + compatible brand or part_name
        if matched is None and part_number:
            candidates = [
                p
                for p in by_part_number.get(_norm(part_number), [])
                if p.id not in matched_existing_ids
            ]
            if candidates:
                narrowed = [
                    p
                    for p in candidates
                    if (brand and p.brand and _norm(p.brand) == _norm(brand))
                    or _norm(p.part_name) == _norm(part_name)
                ]
                if len(narrowed) == 1:
                    matched = narrowed[0]
                elif len(narrowed) > 1 or len(candidates) > 1:
                    is_ambiguous = True

        # 3. Strong combo fallback: normalized (part_name, brand, compatibility_text)
        if matched is None and not is_ambiguous and part_name and brand and compatibility_text:
            combo_key = (_norm(part_name), _norm(brand), _norm(compatibility_text))
            combo_candidates = [
                p for p in by_strong_combo.get(combo_key, []) if p.id not in matched_existing_ids
            ]
            if len(combo_candidates) == 1:
                matched = combo_candidates[0]
            elif len(combo_candidates) > 1:
                is_ambiguous = True

        if matched is not None:
            matched_existing_ids.add(matched.id)
            target_cat_id = cat_id_by_key.get(_norm(cat_name))
            current_cat_name = cat_name_by_id.get(matched.category_id, "")
            current_is_uncategorized = _norm(current_cat_name) == "uncategorized"

            # Determine whether category should change:
            # - For blank-category source rows, ONLY update if current DB category is
            #   'Uncategorized' and inference found a better category (preserve owner edits!).
            # - For non-blank source rows, use the authoritative source category.
            should_update_cat = False
            if raw_category_blank:
                if category_inferred:
                    if current_is_uncategorized:
                        should_update_cat = True
                    elif _norm(current_cat_name) != _norm(cat_name):
                        existing_category_preserved_owner += 1
            else:
                if target_cat_id is not None and matched.category_id != target_cat_id:
                    should_update_cat = True
                elif target_cat_id is None and _norm(current_cat_name) != _norm(cat_name):
                    # Dry-run where target category does not yet exist in DB
                    should_update_cat = True

            # Determine effective part_type update:
            # - When part_type came from inference (source was blank), only fill if DB is blank.
            effective_part_type = matched.part_type
            if inferred_part_type is not None:
                if not _clean_text(matched.part_type):
                    effective_part_type = inferred_part_type
            elif part_type != matched.part_type:
                effective_part_type = part_type

            changed = (
                matched.part_name != part_name
                or matched.part_number != part_number
                or matched.brand != brand
                or matched.part_type != effective_part_type
                or matched.compatibility_text != compatibility_text
                or matched.source != CATALOG_SOURCE
                or matched.source_key != source_key
                or should_update_cat
            )
            if matched.part_name != part_name:
                existing_name_changes += 1
            if matched.part_number != part_number:
                existing_number_changes += 1
            if should_update_cat:
                existing_category_changes += 1
            if changed:
                matched_replaced += 1
                if apply:
                    # Update catalog fields ONLY; preserve shop/inventory fields.
                    matched.part_name = part_name
                    matched.part_number = part_number
                    matched.brand = brand
                    matched.part_type = effective_part_type
                    if should_update_cat and target_cat_id is not None:
                        matched.category_id = target_cat_id
                    matched.compatibility_text = compatibility_text
                    matched.source = CATALOG_SOURCE
                    matched.source_key = source_key
                    pending_writes += 1
            else:
                matched_unchanged += 1
        else:
            if is_ambiguous:
                ambiguous_matches += 1
            new_to_add += 1
            if apply:
                db.add(
                    Part(
                        part_name=part_name,
                        part_number=part_number,
                        brand=brand,
                        part_type=part_type,
                        category_id=cat_id_by_key[_norm(cat_name)],
                        compatibility_text=compatibility_text,
                        source=CATALOG_SOURCE,
                        source_key=source_key,
                        supplier_id=None,
                        supplier_part_number=None,
                        quantity=0,
                        minimum_stock=0,
                        unit="piece",
                        rack_location=None,
                        purchase_price=Decimal("0.00"),
                        selling_price=Decimal("0.00"),
                        is_active=True,
                    )
                )
                pending_writes += 1

        if apply and pending_writes >= batch_size:
            db.commit()
            pending_writes = 0

        if progress_callback and progress_every > 0 and idx % progress_every == 0:
            progress_callback(
                idx,
                total_valid_rows,
                new_to_add,
                matched_replaced,
                time.monotonic() - started_at,
            )

    if apply:
        db.commit()

    elapsed_seconds = round(time.monotonic() - started_at, 2)
    unmatched_old_kept = len(existing_parts) - len(matched_existing_ids)
    expected_final_total = unmatched_old_kept + len(matched_existing_ids) + new_to_add

    return {
        "mode": "APPLY" if apply else "DRY-RUN",
        "stats": stats,
        "skipped": skipped,
        "categories_to_create": len(cats_to_create),
        "categories_to_reuse": len(needed_cat_keys) - len(cats_to_create),
        "existing_parts_before": len(existing_parts),
        "matched_replaced": matched_replaced,
        "matched_unchanged": matched_unchanged,
        "existing_name_changes": existing_name_changes,
        "existing_number_changes": existing_number_changes,
        "existing_category_changes": existing_category_changes,
        "existing_category_preserved_owner": existing_category_preserved_owner,
        "new_catalog_parts": new_to_add,
        "unmatched_old_kept": unmatched_old_kept,
        "ambiguous_matches": ambiguous_matches,
        "expected_final_total": expected_final_total,
        "elapsed_seconds": elapsed_seconds,
    }


def print_summary(result: dict[str, object], csv_path: Path) -> None:
    stats = result["stats"]  # type: ignore[assignment]
    is_apply = result["mode"] == "APPLY"
    print(f"=== Indian Bike Parts Catalog Import ({result['mode']}) ===")
    print(f"File: {csv_path}")
    print(f"Total rows: {stats['total_rows']}")
    print(f"Skipped rows: {stats['skipped_rows']}")
    print(f"Distinct non-blank part numbers: {stats['distinct_non_blank_part_numbers']}")
    print(f"Blank part numbers: {stats['blank_part_numbers']}")
    print(f"Duplicate part number extra rows: {stats['duplicate_part_number_extra_rows']}")
    print(f"Blank brands: {stats['blank_brands']}")
    print(f"Blank part types: {stats['blank_part_types']}")
    print(f"Blank categories: {stats['blank_categories']}")
    print(f"Inferred-category rows: {stats['inferred_categories']}")
    print(f"Remaining Uncategorized rows: {stats['remaining_uncategorized']}")
    print(f"Names cleaned: {stats['names_cleaned']}")
    print(f"Names shortened: {stats['names_shortened']}")
    print(
        f"Name length avg before/after: {stats['avg_name_len_before']} -> {stats['avg_name_len_after']} "
        f"(max: {stats['max_name_len_before']} -> {stats['max_name_len_after']})"
    )
    print(f"Embedded part numbers extracted: {stats['embedded_numbers_extracted']}")
    print(f"Leading codes extracted from name: {stats['leading_codes_extracted']}")
    print(f"Part numbers cleaned (?/. stripped): {stats['part_numbers_cleaned']}")
    print(f"Internal/hash/serial numbers replaced: {stats['internal_numbers_replaced']}")
    print(f"Ambiguous part-number conflicts: {stats['ambiguous_number_conflicts']}")
    print(f"Blank compatibilities: {stats['blank_compatibilities']}")
    print(f"Categories to create: {result['categories_to_create']}")
    print(f"Categories to reuse: {result['categories_to_reuse']}")
    print(f"Existing parts before: {result['existing_parts_before']}")
    print(f"Matched / replaced existing parts: {result['matched_replaced']}")
    print(f"Matched / already up to date: {result['matched_unchanged']}")
    name_change_label = "Existing rows name changed" if is_apply else "Existing rows name would change"
    num_change_label = "Existing rows number changed" if is_apply else "Existing rows number would change"
    cat_change_label = "Existing rows category changed" if is_apply else "Existing rows category would change"
    print(f"{name_change_label}: {result['existing_name_changes']}")
    print(f"{num_change_label}: {result['existing_number_changes']}")
    print(f"{cat_change_label}: {result['existing_category_changes']}")
    print(f"Existing rows category preserved (not Uncategorized): {result['existing_category_preserved_owner']}")
    print(f"New catalog parts to add: {result['new_catalog_parts']}")
    print(f"Unmatched old parts kept: {result['unmatched_old_kept']}")
    print(f"Ambiguous matches (not merged): {result['ambiguous_matches']}")
    print(f"Expected final Total Parts: {result['expected_final_total']}")
    sample_cleanups = stats.get("sample_cleanups") or []
    if sample_cleanups:
        print(f"Sample before/after cleanups ({len(sample_cleanups)} shown):")
        for sc in sample_cleanups:
            print(
                f"  [row {sc['row']}] {sc['before_num']!r} -> {sc['after_num']!r} | "
                f"{sc['before_name']!r} -> {sc['after_name']!r}"
            )
    sample_conflicts = stats.get("sample_conflicts") or []
    if sample_conflicts:
        print(f"Sample ambiguous part-number conflicts ({len(sample_conflicts)} shown):")
        for cf in sample_conflicts:
            print(f"  [row {cf['row']}] {cf['number']!r} | {cf['detail']} | {cf['name']!r}")
    top_inferred = stats.get("top_inferred_categories") or []
    if top_inferred:
        print("Top inferred categories:")
        for cat_name, count in top_inferred:
            print(f"  - {cat_name}: {count}")
    samples = stats.get("sample_remaining_uncategorized") or []
    if samples:
        print(f"Sample remaining Uncategorized names ({len(samples)} shown):")
        for name in samples:
            print(f"  - {name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dry-run or apply import of indian_bike_parts_catalog.csv.gz."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CATALOG_PATH,
        help="Path to .csv.gz catalog file.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write changes to PostgreSQL (default: dry-run only).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=2000,
        help="Flush batch size when applying (default: 2000).",
    )
    args = parser.parse_args(argv)

    csv_path = args.csv.resolve()
    if not csv_path.is_file():
        print(f"Error: catalog file not found: {csv_path}", file=sys.stderr)
        return 1

    from app.database import SessionLocal

    db = SessionLocal()
    try:
        result = import_catalog(
            db, csv_path, apply=args.apply, batch_size=max(100, args.batch_size)
        )
        print_summary(result, csv_path)
        if not args.apply:
            print("DRY-RUN complete. No database rows were modified.")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

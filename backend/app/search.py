"""Shared Google-like smart search engine for Galaxy AutoParts (Task V5).

Used by GET /api/parts, GET /api/catalog/part-names, GET /api/catalog/compatibilities,
and Billing item search (via GET /api/parts).

Features:
- Normalization: lowercase, punctuation (-_/.,) to spaces, compact part-number form
- Stopword removal + light singular/plural stemming (safe for glass, disc, brass, etc.)
- Compound-word splitting (airfilter -> air filter, lockset -> lock set, chainkit -> chain kit, ...)
- Bidirectional Indian two-wheeler synonym & common-typo map (break<->brake, tyre<->tire, ...)
- Combined SQL search expression backed by PostgreSQL GIN pg_trgm index when available
- Strict AND-across-tokens matching with relaxed (n-1) and pg_trgm fuzzy fallbacks
- Relevance ranking: exact part number > phrase in name > all tokens in name > split > in-stock
"""

from __future__ import annotations

import difflib
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import and_, case, exists, func, literal, or_, select, text
from sqlalchemy.orm import Session

from app.models import Category, Part

# Exact expression used by idx_parts_search_trgm in Alembic migration e4c8a2d7b901.
# MUST stay identical so PostgreSQL planner hits the GIN trigram index.
PART_SEARCH_DOC_EXPR = (
    func.lower(func.coalesce(Part.part_name, ""))
    + literal(" ")
    + func.lower(func.coalesce(Part.part_number, ""))
    + literal(" ")
    + func.lower(func.coalesce(Part.brand, ""))
    + literal(" ")
    + func.lower(func.coalesce(Part.part_type, ""))
    + literal(" ")
    + func.lower(func.coalesce(Part.compatibility_text, ""))
    + literal(" ")
    + func.lower(func.coalesce(Part.supplier_part_number, ""))
)

# Normalized compact part number (strips -_/., and spaces) — matches idx_parts_part_num_compact.
PART_NUMBER_COMPACT_EXPR = func.regexp_replace(
    func.lower(func.coalesce(Part.part_number, "")),
    r"[-_/., ]+",
    "",
    "g",
)

STOPWORDS = frozenset({"for", "the", "of", "with", "and", "to", "in", "on", "a", "an"})

# Safe suffixes NOT to strip during light singularization.
_KEEP_TRAILING_S = (
    "ss", "us", "is", "as", "os", "bs", "abs", "ics", "ns",
)
_NO_STEM_WORDS = frozenset({
    "glass", "brass", "gas", "bus", "disc", "chassis", "lens", "pass", "cross",
    "boss", "plus", "his", "yes", "this", "abs", "bs6", "bs4", "bs3", "rs", "ns",
    "gs", "ks", "es", "tvs", "fzs", "r15", "mt15", "xs", "as",
})

# Joined compound words (both directions: joined -> spaced).
COMPOUND_SPLITS: dict[str, str] = {
    "airfilter": "air filter",
    "oilfilter": "oil filter",
    "fuelfilter": "fuel filter",
    "petrolfilter": "petrol filter",
    "lockset": "lock set",
    "chainkit": "chain kit",
    "chainset": "chain set",
    "chainpad": "chain pad",
    "chainsprocket": "chain sprocket",
    "headlight": "head light",
    "headlamp": "head light",
    "taillight": "tail light",
    "taillamp": "tail light",
    "brakelight": "brake light",
    "breaklight": "brake light",
    "brakepad": "brake pad",
    "breakpad": "brake pad",
    "brakeshoe": "brake shoe",
    "breakshoe": "brake shoe",
    "brakelever": "brake lever",
    "clutchplate": "clutch plate",
    "clutchcable": "clutch cable",
    "clutchlever": "clutch lever",
    "sparkplug": "spark plug",
    "ballracer": "ball racer",
    "sidestand": "side stand",
    "mainstand": "main stand",
    "footrest": "foot rest",
    "kicklever": "kick lever",
    "gearlever": "gear lever",
    "shockabsorber": "shock absorber",
    "shocksorber": "shock absorber",
    "shockupsorber": "shock absorber",
    "frontfork": "front fork",
    "handguard": "hand guard",
    "numberplate": "number plate",
    "fueltank": "fuel tank",
    "petroltank": "petrol tank",
    "petrolcock": "petrol cock",
    "fueltap": "fuel tap",
    "speedometer": "speedo meter",
    "startermotor": "starter motor",
    "keychain": "key chain",
}

# Bidirectional single-token synonym/typo groups. Every term in a group maps to the whole group.
_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("brake", "break", "brike", "brk"),
    ("tire", "tyre"),
    ("silencer", "exhaust", "muffler"),
    ("carburetor", "carburettor", "carburator", "carburattor", "carb"),
    ("disc", "disk"),
    ("indicator", "blinker", "winker", "traficator"),
    ("mudguard", "fender"),
    ("speedometer", "meter", "speedo"),
    ("clutch", "cluch", "cluth"),
    ("filter", "filtr", "flter"),
    ("shoe", "sho"),
    ("plate", "plat"),
    ("assembly", "assy"),
    ("strainer", "stainer"),
    ("cock", "cork"),
    ("adapter", "adaptor", "adopter"),
    ("absorber", "upsorber", "shocksorber"),
    ("lever", "levar"),
    ("light", "lamp", "lite"),
    ("chain", "chan"),
    ("sprocket", "sproket"),
    ("mirror", "miror"),
    ("bearing", "bering"),
    ("cable", "wire", "ecable"),
    ("throttle", "accelerator"),
    ("coil", "koil"),
    ("visor", "mask", "visior"),
    ("battery", "battry"),
    ("ignition", "ign"),
    ("piston", "pistn"),
    ("gasket", "gaskit"),
    ("plug", "plg"),
    ("wheel", "rim"),
    ("horn", "hooter"),
)

# Multi-word phrase equivalences expanded as alternative token-sets/terms.
_MULTIWORD_ALIASES: dict[str, tuple[str, ...]] = {
    "chainkit": ("chain", "sprocket"),
    "chain kit": ("chain", "sprocket"),
    "sprocket kit": ("chain", "sprocket"),
    "indicator": ("indicator", "blinker", "winker", "turn signal", "traficator"),
    "blinker": ("indicator", "blinker", "winker", "turn signal"),
    "headlight": ("head light", "headlight", "head lamp", "headlamp"),
    "head light": ("head light", "headlight", "head lamp", "headlamp"),
    "taillight": ("tail light", "taillight", "tail lamp", "taillamp"),
    "tail light": ("tail light", "taillight", "tail lamp", "taillamp"),
    "airfilter": ("air filter", "airfilter"),
    "oilfilter": ("oil filter", "oilfilter"),
    "lockset": ("lock set", "lockset"),
}

_SYNONYM_MAP: dict[str, tuple[str, ...]] = {}
for _group in _SYNONYM_GROUPS:
    for _word in _group:
        existing = set(_SYNONYM_MAP.get(_word, ()))
        existing.update(_group)
        _SYNONYM_MAP[_word] = tuple(sorted(existing))

_PUNCT_RE = re.compile(r"[^a-z0-9]+")
_SPACE_RE = re.compile(r"\s+")
_COMPACT_RE = re.compile(r"[^a-z0-9]+")

_pg_trgm_cache: dict[int, bool] = {}

# Short-TTL in-process cache of cleaned/split compatibility bike names & vocabulary.
_COMPAT_CACHE_TTL_SECONDS = 60.0
_compat_cache: dict[int, tuple[float, list[tuple[str, int, str]], set[str]]] = {}

# Words indicating descriptive prose rather than a clean vehicle name when deciding comma splits.
_PROSE_WORDS = frozenset({
    "is", "it", "are", "was", "were", "models", "model", "durable", "fits", "fit",
    "compatible", "with", "quality", "original", "genuine", "for", "the", "this",
    "that", "only", "all", "and", "from", "made", "high", "very", "easy", "install",
    "replacement", "heavy", "duty", "grade", "type", "set", "kit", "pack",
    "including", "variety", "making", "versatile", "practical", "following", "range",
    "vehicles", "activating", "accessor", "accessory", "accessories",
})

_SEMI_PIPE_RE = re.compile(r"[;|]+")


def reset_compat_cache() -> None:
    _compat_cache.clear()


def _is_clean_vehicle_segment(seg: str) -> bool:
    s = seg.strip()
    if len(s) < 2 or len(s) > 45:
        return False
    words = [w for w in _PUNCT_RE.sub(" ", s.lower()).split() if w]
    if not words:
        return False
    if len(words) > 6:
        return False
    if any(w in _PROSE_WORDS for w in words):
        return False
    # Reject trailing 1-char truncated garbage like "Models, It Is Durable, r"
    if len(words) == 1 and len(words[0]) < 2:
        return False
    return True


def split_compatibility_entry(raw_value: str) -> list[str]:
    """Safely split a multi-vehicle compatibility string into clean bike names.

    Always splits on ';' and '|'. Splits on ',' only when every resulting chunk looks
    like a clean vehicle name (no prose sentences). Falls back to keeping original string.
    """
    cleaned = (raw_value or "").strip()
    if not cleaned:
        return []

    semi_parts = [p.strip() for p in _SEMI_PIPE_RE.split(cleaned) if p.strip()]
    results: list[str] = []
    for chunk in semi_parts:
        if "," in chunk:
            comma_parts = [p.strip() for p in chunk.split(",") if p.strip()]
            if len(comma_parts) >= 2 and all(_is_clean_vehicle_segment(cp) for cp in comma_parts):
                results.extend(comma_parts)
            else:
                results.append(chunk)
        else:
            results.append(chunk)

    # Dedupe within a single part row so a row never double-counts the same bike
    seen: set[str] = set()
    unique: list[str] = []
    for item in results:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _load_bike_index(db: Session) -> tuple[list[tuple[str, int, str]], set[str]]:
    """Return ([(display_name, part_count, normalized_lower), ...], bike_vocab_words).

    Cached per Engine for 60s; call reset_compat_cache() in tests between truncations.
    """
    bind = db.get_bind()
    cache_key = id(bind) if bind is not None else 0
    now = time.monotonic()
    cached = _compat_cache.get(cache_key)
    if cached is not None and (now - cached[0]) < _COMPAT_CACHE_TTL_SECONDS:
        return cached[1], cached[2]

    rows = db.execute(
        select(func.btrim(Part.compatibility_text), func.count(Part.id))
        .where(
            and_(
                Part.is_active.is_(True),
                Part.compatibility_text.is_not(None),
                func.btrim(Part.compatibility_text) != "",
            )
        )
        .group_by(func.btrim(Part.compatibility_text))
    ).all()

    counts_by_key: dict[str, int] = defaultdict(int)
    casing_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    vocab: set[str] = set()

    for raw_val, cnt in rows:
        row_count = int(cnt)
        for bike_name in split_compatibility_entry(str(raw_val or "")):
            key = bike_name.lower()
            counts_by_key[key] += row_count
            casing_counts[key][bike_name] += row_count
            for tok in _PUNCT_RE.sub(" ", key).split():
                if len(tok) >= 3 and not tok.isdigit() and tok not in _PROSE_WORDS:
                    vocab.add(tok)

    entries: list[tuple[str, int, str]] = []
    for key, total_cnt in counts_by_key.items():
        # Pick the most frequent original casing for display
        display = max(casing_counts[key].items(), key=lambda kv: (kv[1], kv[0]))[0]
        norm = " ".join(_PUNCT_RE.sub(" ", key).split())
        entries.append((display, total_cnt, norm))

    entries.sort(key=lambda e: (-e[1], e[0].lower()))
    _compat_cache[cache_key] = (now, entries, vocab)
    return entries, vocab


def _closest_bike_word(token: str, vocab: set[str]) -> Optional[str]:
    """Return closest real bike vocabulary word for a typo token (e.g. splendr -> splendor)."""
    if len(token) < 4 or token.isdigit() or token in vocab:
        return None
    # Restrict candidates to same starting letter and similar length to prevent false matches
    candidates = [w for w in vocab if w[0] == token[0] and abs(len(w) - len(token)) <= 2]
    if not candidates:
        return None
    best = difflib.get_close_matches(token, candidates, n=1, cutoff=0.78)
    return best[0] if best else None


def resolve_bike_typo_groups(
    db: Session,
    tokens: tuple[str, ...],
) -> tuple[list[tuple[str, ...]], bool]:
    """Return expanded token groups replacing bike-name typos with real catalog bike words."""
    _entries, vocab = _load_bike_index(db)
    changed = False
    new_groups: list[tuple[str, ...]] = []
    for tok in tokens:
        match = _closest_bike_word(tok, vocab)
        if match:
            changed = True
            new_groups.append(_expand_token_variants(match))
        else:
            new_groups.append(_expand_token_variants(tok))
    return new_groups, changed


def has_pg_trgm(db: Session) -> bool:
    """Check once per Engine whether pg_trgm extension is installed on PostgreSQL."""
    bind = db.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return False
    cache_key = id(bind)
    cached = _pg_trgm_cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        present = bool(
            db.execute(
                text("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
            ).scalar()
        )
    except Exception:
        present = False
    _pg_trgm_cache[cache_key] = present
    return present


def reset_pg_trgm_cache() -> None:
    _pg_trgm_cache.clear()


def normalize_compact(value: str) -> str:
    return _COMPACT_RE.sub("", (value or "").strip().lower())


def stem_token(token: str) -> str:
    """Conservative singular/plural stemming safe for spare-parts vocabulary."""
    t = token.strip().lower()
    if len(t) <= 3 or t in _NO_STEM_WORDS:
        return t
    if t.endswith("ies") and len(t) > 4:
        return t[:-3] + "y"
    if t.endswith(("ches", "shes", "xes", "zes")) and len(t) > 5:
        return t[:-2]
    if t.endswith("s") and not t.endswith(_KEEP_TRAILING_S):
        return t[:-1]
    return t


@dataclass(frozen=True)
class ParsedSearchQuery:
    raw: str
    normalized_phrase: str
    compact: str
    tokens: tuple[str, ...]
    token_groups: tuple[tuple[str, ...], ...]
    looks_like_part_number: bool


def _expand_token_variants(token: str) -> tuple[str, ...]:
    stemmed = stem_token(token)
    variants: set[str] = {token, stemmed}

    for candidate in (token, stemmed):
        if candidate in _SYNONYM_MAP:
            variants.update(_SYNONYM_MAP[candidate])

    # Avoid tiny 1-char noise while keeping valid short terms like "fz", "r1", "v3"
    cleaned = sorted(v for v in variants if v)
    return tuple(cleaned)


def parse_search_query(raw_query: str) -> ParsedSearchQuery:
    raw = (raw_query or "").strip()
    if not raw:
        return ParsedSearchQuery(
            raw="",
            normalized_phrase="",
            compact="",
            tokens=(),
            token_groups=(),
            looks_like_part_number=False,
        )

    lowered = raw.lower()
    compact = normalize_compact(lowered)

    # Heuristic: single contiguous alphanumeric/separator token containing a digit and len >= 4
    looks_like_pno = (
        len(raw.split()) == 1
        and len(compact) >= 4
        and any(ch.isdigit() for ch in compact)
    )

    spaced = _PUNCT_RE.sub(" ", lowered)
    raw_tokens = [tok for tok in _SPACE_RE.split(spaced) if tok]

    # Expand compound single words (e.g. "airfilter" -> ["air", "filter"])
    expanded_tokens: list[str] = []
    for tok in raw_tokens:
        stemmed = stem_token(tok)
        if tok in COMPOUND_SPLITS:
            expanded_tokens.extend(COMPOUND_SPLITS[tok].split())
        elif stemmed in COMPOUND_SPLITS:
            expanded_tokens.extend(COMPOUND_SPLITS[stemmed].split())
        else:
            expanded_tokens.append(tok)

    # Drop stopwords only if meaningful tokens remain
    meaningful = [t for t in expanded_tokens if t not in STOPWORDS]
    if not meaningful:
        meaningful = expanded_tokens

    # Deduplicate preserving order (after stemming so "filter filters" collapses)
    dedup_tokens: list[str] = []
    seen_stems: set[str] = set()
    for tok in meaningful:
        st = stem_token(tok)
        if st not in seen_stems:
            seen_stems.add(st)
            dedup_tokens.append(st)

    # Check multi-word alias special case (e.g. "chain kit" -> ("chain", "sprocket") group support)
    phrase_joined = " ".join(dedup_tokens)
    token_groups: list[tuple[str, ...]] = []
    for tok in dedup_tokens:
        if tok in ("chain", "sprocket") and phrase_joined in ("chain kit", "sprocket kit"):
            # Let "kit" stay optional when user searches "chain kit" so "chain sprocket" also matches
            token_groups.append(_expand_token_variants(tok))
        elif tok == "kit" and "chain" in dedup_tokens:
            token_groups.append(("kit", "sprocket", "set"))
        elif tok == "headlight":
            token_groups.append(("headlight", "head light", "head lamp", "headlamp"))
        elif tok == "taillight":
            token_groups.append(("taillight", "tail light", "tail lamp", "taillamp"))
        elif tok == "indicator":
            token_groups.append(("indicator", "blinker", "winker", "turn signal", "traficator"))
        else:
            token_groups.append(_expand_token_variants(tok))

    # Special case: if original query had "head light" or "tail light", keep them as
    # individual token groups (already handled cleanly since "head" + "light" both match).
    # For "air filter" / "airfilter", both "air" and "filter" must match somewhere.

    return ParsedSearchQuery(
        raw=raw,
        normalized_phrase=phrase_joined,
        compact=compact,
        tokens=tuple(dedup_tokens),
        token_groups=tuple(token_groups),
        looks_like_part_number=looks_like_pno,
    )


def _matching_category_ids_for_variants(
    categories: list[tuple[int, str]],
    variants: tuple[str, ...],
) -> list[int]:
    return [
        cid
        for cid, cname in categories
        if any(v in cname for v in variants)
    ]


def _load_categories_lower(db: Session) -> list[tuple[int, str]]:
    rows = db.execute(select(Category.id, func.lower(Category.name))).all()
    return [(int(cid), str(cname or "")) for cid, cname in rows]


def _build_group_predicate(
    variants: tuple[str, ...],
    matching_cat_ids: list[int],
    compact_token: Optional[str] = None,
):
    clauses = [PART_SEARCH_DOC_EXPR.like(f"%{v}%") for v in variants]
    if compact_token and len(compact_token) >= 4 and any(ch.isdigit() for ch in compact_token):
        # Exact compact equality hits btree idx_parts_part_num_compact in ~0.2ms (no leading-% scan).
        clauses.append(PART_NUMBER_COMPACT_EXPR == compact_token)
    if matching_cat_ids:
        clauses.append(Part.category_id.in_(matching_cat_ids))
    return or_(*clauses) if len(clauses) > 1 else clauses[0]


def _build_name_group_predicate(variants: tuple[str, ...]):
    name_expr = func.lower(func.coalesce(Part.part_name, ""))
    clauses = [name_expr.like(f"%{v}%") for v in variants]
    return or_(*clauses) if len(clauses) > 1 else clauses[0]


def _build_relevance_score(
    parsed: ParsedSearchQuery,
    group_predicates: list,
    active_groups: Optional[list[tuple[str, ...]]] = None,
):
    name_expr = func.lower(func.coalesce(Part.part_name, ""))
    compat_expr = func.lower(func.coalesce(Part.compatibility_text, ""))
    groups = active_groups if active_groups is not None else list(parsed.token_groups)
    score = literal(0)

    # Exact compact part number match (ignores -, /, spaces, case) — hits btree index directly.
    if len(parsed.compact) >= 3:
        score = score + case((PART_NUMBER_COMPACT_EXPR == parsed.compact, 1000), else_=0)

    # Exact phrase in part_name
    if parsed.normalized_phrase:
        score = score + case((name_expr.like(f"%{parsed.normalized_phrase}%"), 400), else_=0)
        # Exact bike/model phrase in compatibility_text boosted so bike searches rank compatible parts first
        score = score + case((compat_expr.like(f"%{parsed.normalized_phrase}%"), 300), else_=0)

    # All token groups matched in part_name / compatibility_text
    if group_predicates and groups:
        name_group_preds = [_build_name_group_predicate(g) for g in groups]
        compat_group_preds = [
            or_(*[compat_expr.like(f"%{v}%") for v in g]) if len(g) > 1 else compat_expr.like(f"%{g[0]}%")
            for g in groups
        ]
        score = score + case((and_(*name_group_preds), 250), else_=0)
        score = score + case((and_(*compat_group_preds), 220), else_=0)
        for npred in name_group_preds:
            score = score + case((npred, 40), else_=0)
        for cpred in compat_group_preds:
            score = score + case((cpred, 80), else_=0)
        for gpred in group_predicates:
            score = score + case((gpred, 100), else_=0)

    # In-stock boost above out-of-stock at similar relevance
    score = score + case((Part.quantity > 0, 50), else_=0)
    return score


def build_smart_search_plan(
    db: Session,
    raw_query: str,
    base_conditions: list,
    *,
    limit: int,
    offset: int,
    use_fuzzy: bool = True,
) -> tuple[list[int], int, bool, ParsedSearchQuery]:
    """Execute smart search returning (ordered_part_ids, total_count, relaxed_used, parsed).

    Fast path: uses GIN pg_trgm index on PART_SEARCH_DOC_EXPR when installed.
    Fallback path: if strict AND-across-groups returns 0 rows, relaxes to N-1 groups,
    then pg_trgm word_similarity on part_name (when available). Never returns unrelated rows.
    """
    parsed = parse_search_query(raw_query)
    if not parsed.token_groups:
        return [], 0, False, parsed

    categories = _load_categories_lower(db)
    group_predicates = []
    for g in parsed.token_groups:
        cat_ids = _matching_category_ids_for_variants(categories, g)
        compact_tok = parsed.compact if len(parsed.token_groups) == 1 else None
        group_predicates.append(_build_group_predicate(g, cat_ids, compact_token=compact_tok))

    # Strict all-token predicate (plus exact compact part number match via btree index)
    strict_match = and_(*group_predicates)
    if parsed.looks_like_part_number and len(parsed.compact) >= 4:
        strict_match = or_(PART_NUMBER_COMPACT_EXPR == parsed.compact, strict_match)

    strict_where = and_(*base_conditions, strict_match) if base_conditions else strict_match
    score_expr = _build_relevance_score(parsed, group_predicates)

    # Single-pass window count avoids scanning the GIN index twice for total + page rows.
    win_rows = db.execute(
        select(Part.id, func.count(Part.id).over().label("_total"))
        .where(strict_where)
        .order_by(score_expr.desc(), func.lower(Part.part_name).asc(), Part.id.asc())
        .offset(offset)
        .limit(limit)
    ).all()
    if win_rows:
        return [int(r[0]) for r in win_rows], int(win_rows[0][1]), False, parsed

    if offset > 0:
        total = int(db.execute(select(func.count(Part.id)).where(strict_where)).scalar_one())
        if total > 0:
            return [], total, False, parsed

    # Fallback 0: Bike-name typo correction (e.g. splendr -> splendor, activaa -> activa, pulsr 150 -> pulsar 150)
    # Runs BEFORE relaxed N-1 so "pulsr 150" finds Pulsar 150 instead of generic 150cc parts!
    corrected_groups, bike_typo_fixed = resolve_bike_typo_groups(db, parsed.tokens)
    if bike_typo_fixed:
        corrected_preds = [
            _build_group_predicate(g, _matching_category_ids_for_variants(categories, g))
            for g in corrected_groups
        ]
        corrected_where = (
            and_(*base_conditions, and_(*corrected_preds))
            if base_conditions
            else and_(*corrected_preds)
        )
        corrected_score = _build_relevance_score(parsed, corrected_preds, active_groups=corrected_groups)
        win_rows = db.execute(
            select(Part.id, func.count(Part.id).over().label("_total"))
            .where(corrected_where)
            .order_by(corrected_score.desc(), func.lower(Part.part_name).asc(), Part.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        if win_rows:
            return [int(r[0]) for r in win_rows], int(win_rows[0][1]), True, parsed
        if offset > 0:
            ctotal = int(db.execute(select(func.count(Part.id)).where(corrected_where)).scalar_one())
            if ctotal > 0:
                return [], ctotal, True, parsed

    # Fallback 1: Relaxed partial match (at least N-1 token groups) for multi-token queries
    if len(group_predicates) >= 2:
        min_groups = len(group_predicates) - 1
        match_count_expr = literal(0)
        for gp in group_predicates:
            match_count_expr = match_count_expr + case((gp, 1), else_=0)
        relaxed_cond = match_count_expr >= min_groups
        relaxed_where = and_(*base_conditions, relaxed_cond) if base_conditions else relaxed_cond
        win_rows = db.execute(
            select(Part.id, func.count(Part.id).over().label("_total"))
            .where(relaxed_where)
            .order_by(
                match_count_expr.desc(),
                score_expr.desc(),
                func.lower(Part.part_name).asc(),
                Part.id.asc(),
            )
            .offset(offset)
            .limit(limit)
        ).all()
        if win_rows:
            return [int(r[0]) for r in win_rows], int(win_rows[0][1]), True, parsed
        if offset > 0:
            relaxed_total = int(
                db.execute(select(func.count(Part.id)).where(relaxed_where)).scalar_one()
            )
            if relaxed_total > 0:
                return [], relaxed_total, True, parsed

    # Fallback 2: pg_trgm fuzzy word_similarity against part_name (catches arbitrary typos)
    if use_fuzzy and has_pg_trgm(db) and len(parsed.normalized_phrase) >= 3:
        name_expr = func.lower(func.coalesce(Part.part_name, ""))
        sim_expr = func.word_similarity(parsed.normalized_phrase, name_expr)
        fuzzy_cond = text(":q <% lower(coalesce(parts.part_name, ''))").bindparams(
            q=parsed.normalized_phrase
        )
        fuzzy_where = and_(*base_conditions, fuzzy_cond) if base_conditions else fuzzy_cond
        stock_boost = case((Part.quantity > 0, 1), else_=0)
        win_rows = db.execute(
            select(Part.id, func.count(Part.id).over().label("_total"))
            .where(fuzzy_where)
            .order_by(sim_expr.desc(), stock_boost.desc(), func.lower(Part.part_name).asc(), Part.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        if win_rows:
            return [int(r[0]) for r in win_rows], int(win_rows[0][1]), True, parsed
        if offset > 0:
            fuzzy_total = int(
                db.execute(select(func.count(Part.id)).where(fuzzy_where)).scalar_one()
            )
            if fuzzy_total > 0:
                return [], fuzzy_total, True, parsed

    return [], 0, False, parsed


def smart_part_name_suggestions(
    db: Session,
    raw_query: str,
    limit: int = 15,
) -> list[tuple[str, int]]:
    """Return distinct part name suggestions using the exact same smart-search logic."""
    parsed = parse_search_query(raw_query)
    if not parsed.token_groups:
        rows = db.execute(
            select(func.btrim(Part.part_name).label("val"), func.count(Part.id).label("cnt"))
            .where(and_(Part.is_active.is_(True), func.btrim(Part.part_name) != ""))
            .group_by(func.btrim(Part.part_name))
            .order_by(func.count(Part.id).desc(), func.lower(func.btrim(Part.part_name)).asc())
            .limit(limit)
        ).all()
        return [(str(val), int(cnt)) for val, cnt in rows]

    categories = _load_categories_lower(db)
    group_predicates = []
    for g in parsed.token_groups:
        cat_ids = _matching_category_ids_for_variants(categories, g)
        compact_tok = parsed.compact if len(parsed.token_groups) == 1 else None
        group_predicates.append(_build_group_predicate(g, cat_ids, compact_token=compact_tok))

    base_conds = [Part.is_active.is_(True), func.btrim(Part.part_name) != ""]
    strict_match = and_(*group_predicates)
    if parsed.looks_like_part_number and len(parsed.compact) >= 4:
        strict_match = or_(PART_NUMBER_COMPACT_EXPR == parsed.compact, strict_match)

    name_lower = func.lower(func.btrim(Part.part_name))
    phrase_boost = func.max(
        case((name_lower.like(f"%{parsed.normalized_phrase}%"), 1), else_=0)
    )
    in_stock_cnt = func.sum(case((Part.quantity > 0, 1), else_=0))

    rows = db.execute(
        select(func.btrim(Part.part_name).label("val"), func.count(Part.id).label("cnt"))
        .where(and_(*base_conds, strict_match))
        .group_by(func.btrim(Part.part_name))
        .order_by(phrase_boost.desc(), in_stock_cnt.desc(), func.count(Part.id).desc(), func.lower(func.btrim(Part.part_name)).asc())
        .limit(limit)
    ).all()
    if rows:
        return [(str(val), int(cnt)) for val, cnt in rows]

    # Relaxed N-1 fallback
    if len(group_predicates) >= 2:
        match_count_expr = literal(0)
        for gp in group_predicates:
            match_count_expr = match_count_expr + case((gp, 1), else_=0)
        rows = db.execute(
            select(
                func.btrim(Part.part_name).label("val"),
                func.count(Part.id).label("cnt"),
                func.max(match_count_expr).label("mc"),
            )
            .where(and_(*base_conds, match_count_expr >= len(group_predicates) - 1))
            .group_by(func.btrim(Part.part_name))
            .order_by(
                func.max(match_count_expr).desc(),
                phrase_boost.desc(),
                func.count(Part.id).desc(),
                func.lower(func.btrim(Part.part_name)).asc(),
            )
            .limit(limit)
        ).all()
        if rows:
            return [(str(val), int(cnt)) for val, cnt, _mc in rows]

    # Fuzzy pg_trgm fallback
    if has_pg_trgm(db) and len(parsed.normalized_phrase) >= 3:
        fuzzy_cond = text(":q <% lower(coalesce(parts.part_name, ''))").bindparams(
            q=parsed.normalized_phrase
        )
        sim_max = func.max(
            func.word_similarity(parsed.normalized_phrase, func.lower(func.coalesce(Part.part_name, "")))
        )
        rows = db.execute(
            select(func.btrim(Part.part_name).label("val"), func.count(Part.id).label("cnt"))
            .where(and_(*base_conds, fuzzy_cond))
            .group_by(func.btrim(Part.part_name))
            .order_by(sim_max.desc(), func.count(Part.id).desc(), func.lower(func.btrim(Part.part_name)).asc())
            .limit(limit)
        ).all()
        if rows:
            return [(str(val), int(cnt)) for val, cnt in rows]

    return []


def build_compatibility_filter_condition(db: Session, raw_compatibility: str):
    """Build smart multi-token (with bike typo correction) SQL condition for compatibility filter."""
    parsed = parse_search_query(raw_compatibility)
    if not parsed.tokens:
        return None
    compat_expr = func.lower(func.coalesce(Part.compatibility_text, ""))
    strict_cond = and_(*[compat_expr.like(f"%{tok}%") for tok in parsed.tokens])
    # Quick check whether strict compatibility returns rows; if not, check bike typo correction
    has_match = db.execute(
        select(literal(1)).where(strict_cond).limit(1)
    ).scalar_one_or_none()
    if has_match:
        return strict_cond
    _entries, vocab = _load_bike_index(db)
    corrected = [_closest_bike_word(tok, vocab) or tok for tok in parsed.tokens]
    if corrected != list(parsed.tokens):
        return and_(*[compat_expr.like(f"%{tok}%") for tok in corrected])
    return strict_cond


def smart_compatibility_suggestions(
    db: Session,
    raw_query: str,
    limit: int = 25,
) -> list[tuple[str, int]]:
    """Return clean, deduplicated split bike/vehicle suggestions with accurate part counts.

    Supports jumbled word order (e.g. 'pro passion x' -> 'Hero Passion X Pro') and
    typo bike names (e.g. 'splendr', 'activaa', 'pulsr 150').
    """
    entries, vocab = _load_bike_index(db)
    parsed = parse_search_query(raw_query)
    if not parsed.tokens:
        return [(display, cnt) for display, cnt, _norm in entries[:limit]]

    tokens = parsed.tokens
    phrase = parsed.normalized_phrase

    def _is_clean_suggestion(display: str, norm: str) -> bool:
        if len(display) > 56:
            return False
        words = norm.split()
        if len(words) > 8:
            return False
        if any(w in _PROSE_WORDS for w in words):
            return False
        return True

    def _token_matches_word(tok: str, norm: str, words: list[str]) -> bool:
        if tok in words:
            return True
        if any(w.startswith(tok) for w in words):
            return True
        # Handle joined variants like DISCOVER125 / PULSAR150
        return len(tok) >= 3 and tok in norm

    def _score_and_filter(tok_list: tuple[str, ...] | list[str], *, min_count: int = 1) -> list[tuple[int, int, str]]:
        hits: list[tuple[int, int, str]] = []
        tok_phrase = " ".join(tok_list)
        tok_joined = "".join(tok_list)
        for display, cnt, norm in entries:
            if cnt < min_count:
                continue
            if not _is_clean_suggestion(display, norm):
                continue
            words = norm.split()
            if all(_token_matches_word(t, norm, words) for t in tok_list):
                tier = 0
                if norm == tok_phrase:
                    tier = 3
                elif (
                    f" {tok_phrase} " in f" {norm} "
                    or (len(tok_joined) >= 5 and tok_joined in norm.replace(" ", ""))
                ):
                    tier = 2
                # Primary sort: exact match tier, then part count (so Honda Activa 6370 beats count=1 noise!)
                hits.append((tier, cnt, display))
        hits.sort(key=lambda item: (-item[0], -item[1], item[2].lower()))
        return hits

    hits = _score_and_filter(tokens)
    if not hits:
        corrected = [_closest_bike_word(t, vocab) or t for t in tokens]
        if corrected != list(tokens):
            hits = _score_and_filter(corrected)

    # Bike + part query fallback (e.g. "activa air filter"): still surface relevant bike suggestion
    if not hits and len(tokens) >= 2:
        bike_tokens = [
            _closest_bike_word(t, vocab) or t
            for t in tokens
            if (t in vocab or _closest_bike_word(t, vocab))
        ]
        if bike_tokens:
            hits = _score_and_filter(bike_tokens, min_count=1)
            if not hits:
                # Try individual strongest bike tokens
                for bt in bike_tokens:
                    hits.extend(_score_and_filter([bt], min_count=1))
                seen_disp: set[str] = set()
                dedup_hits = []
                for item in sorted(hits, key=lambda x: (-x[0], -x[1], x[2].lower())):
                    if item[2].lower() not in seen_disp:
                        seen_disp.add(item[2].lower())
                        dedup_hits.append(item)
                hits = dedup_hits

    return [(display, cnt) for _tier, cnt, display in hits[:limit]]

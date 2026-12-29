"""Comprehensive tests for Task V5 Google-like smart search and autocomplete."""

from __future__ import annotations

from decimal import Decimal

from app.models import Category, Part
from app.search import parse_search_query, stem_token


def _seed_search_parts(db_session):
    cat_filter = Category(name="Air Filters", description="Air intake filters")
    cat_brake = Category(name="Brake Shoes", description="Drum brake shoes")
    cat_clutch = Category(name="Clutch Plates", description="Clutch plates")
    cat_body = Category(name="Body Parts", description="Body & fender")
    db_session.add_all([cat_filter, cat_brake, cat_clutch, cat_body])
    db_session.flush()

    parts = [
        Part(
            part_name="Air Filter Assembly Foam",
            part_number="AF-ACT-110",
            brand="Honda",
            part_type="Filter",
            compatibility_text="Honda Activa 110 / Dio",
            category_id=cat_filter.id,
            quantity=5,
            minimum_stock=2,
            purchase_price=Decimal("80.00"),
            selling_price=Decimal("140.00"),
            is_active=True,
        ),
        Part(
            part_name="Paper Element",
            part_number="AF-ACT-125",
            brand="Honda",
            part_type="Filter",
            compatibility_text="Honda Activa 125",
            category_id=cat_filter.id,  # matches 'air filter' via category name!
            quantity=0,
            minimum_stock=2,
            purchase_price=Decimal("90.00"),
            selling_price=Decimal("160.00"),
            is_active=True,
        ),
        Part(
            part_name="Brake Shoe Rear",
            part_number="BS-SPL-01",
            brand="ASK",
            part_type="Brake Shoe",
            compatibility_text="Hero Splendor Plus",
            category_id=cat_brake.id,
            quantity=4,
            minimum_stock=2,
            purchase_price=Decimal("100.00"),
            selling_price=Decimal("175.00"),
            is_active=True,
        ),
        Part(
            part_name="Clutch Plate Set of 5",
            part_number="PF-5514/12",
            brand="Bajaj",
            part_type="Clutch",
            compatibility_text="Bajaj Platina 100 / CT100",
            category_id=cat_clutch.id,
            quantity=2,
            minimum_stock=1,
            purchase_price=Decimal("250.00"),
            selling_price=Decimal("420.00"),
            is_active=True,
        ),
        Part(
            part_name="Rear Fender",
            part_number="MUD-01",
            brand="TVS",
            part_type="Body",
            compatibility_text="TVS Apache RTR",
            category_id=cat_body.id,
            quantity=3,
            minimum_stock=1,
            purchase_price=Decimal("200.00"),
            selling_price=Decimal("350.00"),
            is_active=True,
        ),
        Part(
            part_name="Head Lamp Glass",
            part_number="GLS-100",
            brand="Lumax",
            part_type="Light",
            compatibility_text="Hero Splendor",
            category_id=cat_body.id,
            quantity=1,
            minimum_stock=1,
            purchase_price=Decimal("120.00"),
            selling_price=Decimal("210.00"),
            is_active=True,
        ),
    ]
    db_session.add_all(parts)
    db_session.commit()
    return {
        "cat_filter": cat_filter,
        "cat_brake": cat_brake,
        "parts": parts,
    }


def test_stemming_preserves_glass_and_stems_plurals():
    assert stem_token("filters") == "filter"
    assert stem_token("shoes") == "shoe"
    assert stem_token("plates") == "plate"
    assert stem_token("assemblies") == "assembly"
    assert stem_token("glass") == "glass"
    assert stem_token("disc") == "disc"
    assert stem_token("brass") == "brass"
    assert stem_token("bs6") == "bs6"


def test_query_parser_stopwords_compounds_and_synonyms():
    p = parse_search_query("Airfilter for the Honda Activa!")
    assert "air" in p.tokens and "filter" in p.tokens and "activa" in p.tokens
    assert "for" not in p.tokens and "the" not in p.tokens

    pb = parse_search_query("break shoe splendor")
    assert any("brake" in g and "break" in g for g in pb.token_groups)


def test_smart_search_jumbled_order_category_and_in_stock_ranking(owner_client, db_session):
    _seed_search_parts(db_session)

    for q in (
        "activa air filter",
        "air filter activa",
        "filter air activa",
        "honda activa airfilter",
        "activa filter",
    ):
        resp = owner_client.get("/api/parts", params={"search": q})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total"] == 2, f"query={q!r} expected 2, got {data['total']}"
        assert data["search_relaxed"] is False
        # In-stock Activa 110 air filter ranks ahead of out-of-stock Activa 125
        assert data["items"][0]["part_number"] == "AF-ACT-110"


def test_smart_search_synonyms_typos_and_part_number_separators(owner_client, db_session):
    _seed_search_parts(db_session)

    # break == brake synonym
    for q in ("splendor brake shoe", "break shoe splendor", "break sho", "brake shoes splendor"):
        res = owner_client.get("/api/parts", params={"search": q}).json()
        assert res["total"] >= 1, f"failed for {q!r}"
        assert res["items"][0]["part_number"] == "BS-SPL-01"

    # cluch typo + platina order
    for q in ("platina clutch plate", "clutch platina", "cluch plate"):
        res = owner_client.get("/api/parts", params={"search": q}).json()
        assert res["total"] == 1, f"failed for {q!r}"
        assert res["items"][0]["part_number"] == "PF-5514/12"

    # mudguard == fender bidirectional synonym
    res_mud = owner_client.get("/api/parts", params={"search": "apache mudguard"}).json()
    assert res_mud["total"] == 1
    assert res_mud["items"][0]["part_number"] == "MUD-01"

    # air filtr typo
    res_filtr = owner_client.get("/api/parts", params={"search": "activa air filtr"}).json()
    assert res_filtr["total"] == 2

    # part number ignores -, /, spaces, case and ranks exact #1
    for q in ("PF-5514/12", "pf551412", "pf 5514 12"):
        res_pno = owner_client.get("/api/parts", params={"search": q}).json()
        assert res_pno["total"] == 1, f"failed for {q!r}"
        assert res_pno["items"][0]["part_number"] == "PF-5514/12"

    # glass preserved safely
    res_glass = owner_client.get("/api/parts", params={"search": "splendor glass"}).json()
    assert res_glass["total"] == 1
    assert res_glass["items"][0]["part_number"] == "GLS-100"


def test_smart_search_relaxed_fallback_and_zero_unrelated_rows(owner_client, db_session):
    _seed_search_parts(db_session)

    # 2 of 3 tokens match -> relaxed fallback kicks in cleanly
    res = owner_client.get("/api/parts", params={"search": "activa air zzznotreal"}).json()
    assert res["total"] >= 1
    assert res["search_relaxed"] is True
    assert res["items"][0]["part_number"] == "AF-ACT-110"

    # Completely unrelated single term -> 0 results (never returns default/stale rows)
    res_none = owner_client.get("/api/parts", params={"search": "qqqqqqzzzzz99999"}).json()
    assert res_none["total"] == 0
    assert res_none["items"] == []


def test_smart_search_filters_staff_masking_and_autocomplete(
    owner_client, staff_client, db_session
):
    seeded = _seed_search_parts(db_session)

    # Combine smart search with status filter
    in_stock = owner_client.get(
        "/api/parts",
        params={"search": "activa air filter", "status": "available"},
    ).json()
    assert in_stock["total"] == 1
    assert in_stock["items"][0]["part_number"] == "AF-ACT-110"

    # Combine smart search with category filter
    by_cat = owner_client.get(
        "/api/parts",
        params={"search": "splendor", "category_id": seeded["cat_brake"].id},
    ).json()
    assert by_cat["total"] == 1
    assert by_cat["items"][0]["part_number"] == "BS-SPL-01"

    # Staff buy price masking preserved
    staff_res = staff_client.get("/api/parts", params={"search": "activa air filter"}).json()
    assert staff_res["total"] == 2
    assert all(item["purchase_price"] is None for item in staff_res["items"])

    # Autocomplete /api/catalog/part-names matches jumbled multi-token query
    suggs = staff_client.get("/api/catalog/part-names", params={"q": "activa air filter"}).json()
    assert len(suggs) >= 1
    names = [s["value"] for s in suggs]
    assert "Air Filter Assembly Foam" in names

    # Autocomplete /api/catalog/compatibilities matches multi-token query
    csuggs = staff_client.get("/api/catalog/compatibilities", params={"q": "honda 125"}).json()
    assert len(csuggs) == 1
    assert "Activa 125" in csuggs[0]["value"]


def test_bike_name_search_jumbled_typo_splitting_and_filter_agreement(
    owner_client, staff_client, db_session
):
    from app.search import split_compatibility_entry

    # Safe splitting: ; and | split, clean comma splits, prose comma stays intact
    assert split_compatibility_entry("Bajaj Caliber; Yamaha FZ") == ["Bajaj Caliber", "Yamaha FZ"]
    assert split_compatibility_entry("KTM RC 200; KTM Duke; ktm duke") == ["KTM RC 200", "KTM Duke"]
    prose = "Harley Davidson Street 750 Models, It Is Durable, r"
    assert split_compatibility_entry(prose) == [prose]

    cat = Category(name="Bike Test Cat", description="Test")
    db_session.add(cat)
    db_session.flush()
    db_session.add_all(
        [
            Part(
                part_name="Clutch Assembly",
                part_number="BK-PXP-1",
                brand="Hero",
                compatibility_text="Hero Passion X Pro 110; Hero Splendor",
                category_id=cat.id,
                quantity=3,
                minimum_stock=1,
                purchase_price=Decimal("300.00"),
                selling_price=Decimal("520.00"),
                is_active=True,
            ),
            Part(
                part_name="Generic Hero Bolt",
                part_number="BK-GEN-1",
                brand="Hero",
                compatibility_text="Hero Maestro",
                category_id=cat.id,
                quantity=5,
                minimum_stock=1,
                purchase_price=Decimal("10.00"),
                selling_price=Decimal("25.00"),
                is_active=True,
            ),
            Part(
                part_name="Chain Kit",
                part_number="BK-PUL-150",
                brand="Bajaj",
                compatibility_text="Bajaj Pulsar 150",
                category_id=cat.id,
                quantity=2,
                minimum_stock=1,
                purchase_price=Decimal("500.00"),
                selling_price=Decimal("820.00"),
                is_active=True,
            ),
            Part(
                part_name="Headlight Bulb",
                part_number="BK-ACT-1",
                brand="Honda",
                compatibility_text="Honda Activa",
                category_id=cat.id,
                quantity=4,
                minimum_stock=1,
                purchase_price=Decimal("90.00"),
                selling_price=Decimal("160.00"),
                is_active=True,
            ),
            Part(
                part_name="Brake Shoe 150cc",
                part_number="BK-OTH-150",
                brand="TVS",
                compatibility_text="TVS Apache 150",
                category_id=cat.id,
                quantity=4,
                minimum_stock=1,
                purchase_price=Decimal("100.00"),
                selling_price=Decimal("180.00"),
                is_active=True,
            ),
        ]
    )
    db_session.commit()

    # Bike-only search does not flood with unrelated brand-only Hero Maestro bolt
    spl = owner_client.get("/api/parts", params={"search": "splendor"}).json()
    assert spl["total"] == 1
    assert spl["items"][0]["part_number"] == "BK-PXP-1"

    # Jumbled bike name matches
    for q in ("passion x pro", "pro passion x"):
        res = owner_client.get("/api/parts", params={"search": q}).json()
        assert res["total"] == 1
        assert res["items"][0]["part_number"] == "BK-PXP-1"

    # Typo bike names resolve to exact bike (pulsr 150 does NOT return Apache 150!)
    assert owner_client.get("/api/parts", params={"search": "splendr"}).json()["items"][0]["part_number"] == "BK-PXP-1"
    assert owner_client.get("/api/parts", params={"search": "activaa"}).json()["items"][0]["part_number"] == "BK-ACT-1"
    pulsr = owner_client.get("/api/parts", params={"search": "pulsr 150"}).json()
    assert pulsr["total"] == 1
    assert pulsr["items"][0]["part_number"] == "BK-PUL-150"

    # Clean split bike suggestions with accurate counts
    s_spl = owner_client.get("/api/catalog/compatibilities", params={"q": "splendr"}).json()
    assert s_spl[0]["value"] == "Hero Splendor"
    assert s_spl[0]["count"] == 1

    # Bike + part query still surfaces bike suggestion
    s_bp = owner_client.get("/api/catalog/compatibilities", params={"q": "activa headlight"}).json()
    assert s_bp[0]["value"] == "Honda Activa"

    # Compatibility filter agrees with main search (jumbled + typo)
    cf = staff_client.get("/api/parts", params={"compatibility": "pro passion x"}).json()
    assert cf["total"] == 1
    assert cf["items"][0]["part_number"] == "BK-PXP-1"
    assert cf["items"][0]["purchase_price"] is None  # staff masking preserved

    cf_typo = staff_client.get("/api/parts", params={"compatibility": "pulsr 150"}).json()
    assert cf_typo["total"] == 1
    assert cf_typo["items"][0]["part_number"] == "BK-PUL-150"


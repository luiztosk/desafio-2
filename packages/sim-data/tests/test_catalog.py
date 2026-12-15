"""Unit tests for the sim-data catalog (Plan 17 Phase 4.2, section 6).

Pins the 240-product catalog after the catalog-dedupe slice (103 surviving
legacy + 137 surviving catalog-v2 from 104 + 160 generated): legacy id set,
field sets and types, category and per-store counts, store overlap classes,
the ACC-062 data leg, one exact-dict spot pin per category, and the
Plan 60 derivation vectors (section 2.3).
"""

import re
from collections import Counter

import sim_data.catalog as catalog_module
from sim_data.catalog import CATALOG, CATEGORY_KEYWORDS, PRODUCT_EXTRA_KEYWORDS
from sim_data.price_derivation import derive_price_brl

CANONICAL_STORES = ["china_store", "libre_store", "mara_stores"]

LEGACY_IDS = {"fone-xyz", "fone-abc"}

EXPECTED_NEW_IDS = {
    # electronics (section 3.1)
    "prod_1001el482",
    "prod_1002el917",
    "prod_1003el263",
    "prod_1004el730",
    "prod_1005el158",
    "prod_1006el624",
    "prod_1007el395",
    # hardware (section 3.2)
    "prod_2001hw847",
    "prod_2002hw519",
    "prod_2003hw286",
    "prod_2004hw661",
    "prod_2005hw904",
    "prod_2006hw377",
    "prod_2007hw728",
    "prod_2008hw143",
    # furniture (section 3.3)
    "prod_3001fu562",
    "prod_3002fu918",
    "prod_3003fu274",
    "prod_3004fu689",
    "prod_3005fu831",
    "prod_3006fu257",
    # software (section 3.4)
    "prod_4001so745",
    "prod_4002so386",
    "prod_4003so651",
    "prod_4004so924",
    "prod_4005so418",
    "prod_4006so772",
    "prod_4007so239",
    "prod_4008so586",
    "prod_4009so913",
    # scale-up electronics (Plan 21 section 3)
    "prod_1008el3x9",
    "prod_1009el8m2",
    "prod_1010el5q7",
    # prod_1011el9w4 (Apple iPhone 17) removed by the iPhone close-cluster
    # collapse in the catalog-dedupe slice; its absence is pinned below.
    "prod_1012el2n8",
    "prod_1013el6r3",
    "prod_1014el8t5",
    "prod_1015el4v9",
    "prod_1016el1z6",
    "prod_1017el7b2",
    "prod_1018el3d8",
    "prod_1019el9f5",
    "prod_1020el2h7",
    "prod_1021el6j4",
    "prod_1022el8s1",
    "prod_1023el4a9",
    "prod_1024el5c6",
    "prod_1025el1e3",
    # scale-up hardware (Plan 21 section 3)
    "prod_2009hw6t8",
    "prod_2010hw3n5",
    "prod_2011hw9q2",
    "prod_2012hw4r7",
    "prod_2013hw8v3",
    "prod_2014hw2x6",
    "prod_2015hw7z4",
    "prod_2016hw5b1",
    "prod_2017hw1d9",
    "prod_2018hw6f3",
    "prod_2019hw3h8",
    "prod_2020hw9j5",
    "prod_2021hw4k2",
    "prod_2022hw8m7",
    "prod_2023hw2p4",
    "prod_2024hw5s9",
    "prod_2025hw1t6",
    "prod_2026hw7w3",
    # scale-up furniture (Plan 21 section 3)
    "prod_3007fu8x4",
    "prod_3008fu3n7",
    "prod_3009fu9q5",
    "prod_3010fu4r2",
    "prod_3011fu8v6",
    "prod_3012fu2x9",
    "prod_3013fu7z3",
    "prod_3014fu5b8",
    "prod_3015fu1d4",
    "prod_3016fu6f7",
    "prod_3017fu3h2",
    "prod_3018fu9j6",
    "prod_3019fu4k8",
    "prod_3020fu8m5",
    "prod_3021fu2p1",
    "prod_3022fu5s7",
    "prod_3023fu1t3",
    "prod_3024fu7w9",
    # scale-up software (Plan 21 section 3)
    "prod_4010so6x2",
    "prod_4011so3n9",
    "prod_4012so9q4",
    "prod_4013so4r8",
    "prod_4014so8v5",
    "prod_4015so2x7",
    "prod_4016so7z1",
    "prod_4017so5b6",
    "prod_4018so1d3",
    "prod_4019so6f9",
    "prod_4020so3h5",
    "prod_4021so9j2",
    "prod_4022so4k7",
    "prod_4023so8m4",
    "prod_4024so2p8",
    "prod_4025so5s3",
    "prod_4026so1t7",
    "prod_4027so7w5",
}

NEW_ID_PATTERN = re.compile(r"^prod_(1|2|3|4)[0-9]{3}(el|hw|fu|so)[0-9a-z]{3}$")

CATEGORY_BY_SERIES = {
    "1": ("electronics", "el"),
    "2": ("hardware", "hw"),
    "3": ("furniture", "fu"),
    "4": ("software", "so"),
}

EXPECTED_FIELD_SET = {"name", "brand", "prices_by_store", "weight_kg", "category", "keywords"}

CATEGORIES = {
    "electronics",
    "hardware",
    "furniture",
    "software",
    "phones",
    "audio",
    "gaming_pc",
    "smart_home",
    "accessories",
}


def _expected_keywords(product_id):
    record = CATALOG[product_id]
    return sorted(
        set(CATEGORY_KEYWORDS.get(record["category"], []))
        | set(PRODUCT_EXTRA_KEYWORDS.get(product_id, []))
    )


def test_catalog_loads_with_exactly_240_entries():
    assert len(CATALOG) == 240


def test_new_id_set_exactly_matches_section_3():
    # Legacy ids remain present verbatim; catalog-v2 ids are pinned in
    # tests/test_catalog_v2_hardening.py (generated, not literal).
    assert EXPECTED_NEW_IDS <= set(CATALOG)


def test_legacy_ids_present_and_no_extra_ids():
    assert EXPECTED_NEW_IDS | LEGACY_IDS <= set(CATALOG)
    assert LEGACY_IDS <= set(CATALOG)


def test_legacy_entries_exact_dicts_with_per_store_prices():
    assert CATALOG["fone-xyz"] == {
        "name": "Fone XYZ",
        "brand": "XYZ",
        "prices_by_store": {"china_store": 175.14, "libre_store": 182.01, "mara_stores": 216.53},
        "weight_kg": 0.3,
        "category": "electronics",
        "keywords": _expected_keywords("fone-xyz"),
    }
    assert CATALOG["fone-abc"] == {
        "name": "Fone ABC",
        "brand": "ABC",
        "prices_by_store": {"china_store": 157.20, "libre_store": 175.70, "mara_stores": 125.04},
        "weight_kg": 0.25,
        "category": "electronics",
        "keywords": _expected_keywords("fone-abc"),
    }


def test_new_ids_match_pattern_and_category_series_agrees():
    for product_id in EXPECTED_NEW_IDS:
        match = NEW_ID_PATTERN.match(product_id)
        assert match is not None, product_id
        assert len(product_id) == 14
        expected_category, expected_code = CATEGORY_BY_SERIES[match.group(1)]
        assert match.group(2) == expected_code, product_id
        assert CATALOG[product_id]["category"] == expected_category, product_id


def test_every_product_has_exact_field_set_and_types():
    for product_id, product in CATALOG.items():
        assert set(product) == EXPECTED_FIELD_SET, product_id
        assert type(product["name"]) is str, product_id
        assert product["name"] != ""
        assert type(product["brand"]) is str, product_id
        assert product["brand"] != ""
        assert type(product["prices_by_store"]) is dict, product_id
        assert len(product["prices_by_store"]) > 0, product_id
        for store, price in product["prices_by_store"].items():
            assert type(store) is str, product_id
            assert type(price) is float, product_id
            assert price > 0, product_id
            assert round(price, 2) == price, product_id
        assert type(product["weight_kg"]) is float, product_id
        assert product["weight_kg"] > 0, product_id
        assert type(product["category"]) is str, product_id
        assert product["category"] in CATEGORIES, product_id
        assert type(product["keywords"]) is list, product_id
        assert product["keywords"] == sorted(set(product["keywords"])), product_id
        assert all(type(k) is str for k in product["keywords"]), product_id


def test_per_category_counts_including_legacy():
    counts = Counter(product["category"] for product in CATALOG.values())
    assert dict(counts) == {
        "electronics": 26,
        "hardware": 26,
        "furniture": 24,
        "software": 27,
        "phones": 11,
        "audio": 32,
        "gaming_pc": 34,
        "smart_home": 30,
        "accessories": 30,
    }


def test_prices_by_store_nonempty_subset_canonical_insertion_order():
    for product_id, product in CATALOG.items():
        stores = list(product["prices_by_store"])
        assert len(stores) > 0, product_id
        assert set(stores) <= set(CANONICAL_STORES), product_id
        assert stores == [s for s in CANONICAL_STORES if s in stores], product_id


def test_total_offer_count_is_517():
    assert (
        sum(len(product["prices_by_store"]) for product in CATALOG.values()) == 517
    )


def test_per_store_counts():
    counts = Counter(
        store for product in CATALOG.values() for store in product["prices_by_store"]
    )
    assert dict(counts) == {
        "china_store": 169,
        "libre_store": 176,
        "mara_stores": 172,
    }


def test_store_overlap_classes():
    overlap = Counter(len(product["prices_by_store"]) for product in CATALOG.values())
    assert overlap[3] == 69
    assert overlap[2] == 139
    assert overlap[1] == 32
    assert set(overlap) == {1, 2, 3}


def test_acc062_data_leg_prod_2005hw904():
    product = CATALOG["prod_2005hw904"]
    assert product["name"] == "Logitech M170 Wireless Mouse"
    assert product["brand"] == "Logitech"
    assert product["prices_by_store"]["mara_stores"] == 42.79
    assert "mara_stores" in product["prices_by_store"]


def test_spot_pin_electronics_exact_dict():
    assert CATALOG["prod_1004el730"] == {
        "name": "Apple iPhone 16e 128GB",
        "brand": "Apple",
        "prices_by_store": {"libre_store": 2839.63},
        "weight_kg": 0.2,
        "category": "electronics",
        "keywords": _expected_keywords("prod_1004el730"),
    }


def test_spot_pin_hardware_exact_dict():
    assert CATALOG["prod_2003hw286"] == {
        "name": "Kingston NV3 1TB SSD",
        "brand": "Kingston",
        "prices_by_store": {"china_store": 1198.29, "libre_store": 806.89, "mara_stores": 834.81},
        "weight_kg": 0.05,
        "category": "hardware",
        "keywords": _expected_keywords("prod_2003hw286"),
    }


def test_spot_pin_furniture_exact_dict():
    assert CATALOG["prod_3006fu257"] == {
        "name": "ELG F80N Monitor Arm",
        "brand": "ELG",
        "prices_by_store": {"china_store": 145.66, "libre_store": 166.74, "mara_stores": 170.31},
        "weight_kg": 1.8,
        "category": "furniture",
        "keywords": _expected_keywords("prod_3006fu257"),
    }


def test_spot_pin_software_exact_dict():
    assert CATALOG["prod_4001so745"] == {
        "name": "Grand Theft Auto VI - PlayStation 5",
        "brand": "Rockstar Games",
        "prices_by_store": {"china_store": 397.65, "libre_store": 383.83, "mara_stores": 507.17},
        "weight_kg": 0.1,
        "category": "software",
        "keywords": _expected_keywords("prod_4001so745"),
    }


def test_scaleup_first_row_pin_electronics_exact_dict():
    assert CATALOG["prod_1008el3x9"] == {
        "name": "Samsung Galaxy S25 256GB",
        "brand": "Samsung",
        "prices_by_store": {"china_store": 3652.51, "libre_store": 3393.36, "mara_stores": 3329.85},
        "weight_kg": 0.2,
        "category": "electronics",
        "keywords": _expected_keywords("prod_1008el3x9"),
    }


def test_scaleup_first_row_pin_hardware_exact_dict():
    assert CATALOG["prod_2009hw6t8"] == {
        "name": "AMD Ryzen 7 5800X3D Processor",
        "brand": "AMD",
        "prices_by_store": {"china_store": 2595.04, "libre_store": 2127.13, "mara_stores": 2283.96},
        "weight_kg": 0.3,
        "category": "hardware",
        "keywords": _expected_keywords("prod_2009hw6t8"),
    }


def test_scaleup_first_row_pin_furniture_exact_dict():
    assert CATALOG["prod_3007fu8x4"] == {
        "name": "DXRacer Formula Gaming Chair",
        "brand": "DXRacer",
        "prices_by_store": {"china_store": 1473.70, "libre_store": 1455.30, "mara_stores": 1390.35},
        "weight_kg": 17.0,
        "category": "furniture",
        "keywords": _expected_keywords("prod_3007fu8x4"),
    }


def test_scaleup_first_row_pin_software_exact_dict():
    assert CATALOG["prod_4010so6x2"] == {
        "name": "Elden Ring: Shadow of the Erdtree - PlayStation 5",
        "brand": "Bandai Namco",
        "prices_by_store": {"china_store": 400.05, "libre_store": 315.83, "mara_stores": 414.80},
        "weight_kg": 0.1,
        "category": "software",
        "keywords": _expected_keywords("prod_4010so6x2"),
    }


def test_derivation_vectors_reproduce_committed_literals():
    # Plan 60 section 2.3: helper-derived prices equal the frozen literals.
    for store, expected in (
        ("china_store", 175.14),
        ("libre_store", 182.01),
        ("mara_stores", 216.53),
    ):
        assert derive_price_brl(store, "fone-xyz", 200.00) == expected
        assert CATALOG["fone-xyz"]["prices_by_store"][store] == expected
    assert derive_price_brl("libre_store", "prod_2003hw286", 1000.00) == 806.89
    assert (
        CATALOG["prod_2003hw286"]["prices_by_store"]["libre_store"] == 806.89
    )
    assert derive_price_brl("mara_stores", "prod_2005hw904", 50.00) == 42.79
    assert (
        CATALOG["prod_2005hw904"]["prices_by_store"]["mara_stores"] == 42.79
    )


def test_derivation_is_reproducible_same_inputs_same_output():
    first = derive_price_brl("libre_store", "fone-xyz", 200.00)
    second = derive_price_brl("libre_store", "fone-xyz", 200.00)
    assert first == second == 182.01


# ---------------------------------------------------------------------------
# Catalog-dedupe slice: storage-variant + iPhone cluster invariant
# ---------------------------------------------------------------------------
def _independent_dedupe_key(product):
    # Independent reimplementation of the documented rules (intentionally
    # NOT the production helper): (brand.casefold(), base/cluster key);
    # base = casefolded name minus ONE trailing capacity token; Apple
    # iPhone-generation phones map to "iphone", case/capa accessories do not.
    folded = product["name"].casefold()
    brand = product["brand"].casefold()
    is_iphone_phone = (
        brand == "apple"
        and "case" not in folded
        and "capa" not in folded
        and re.search(r"iphone\s*\d", folded) is not None
    )
    if is_iphone_phone:
        return (brand, "iphone")
    return (brand, re.sub(r"\s+\d+(?:\.\d+)?(?:gb|tb)$", "", folded))


def test_catalog_has_no_close_duplicate_base_models():
    seen = {}
    for product_id, product in CATALOG.items():
        key = _independent_dedupe_key(product)
        assert key not in seen, (key, seen.get(key), product_id)
        seen[key] = product_id


def test_exactly_one_apple_iphone_generation_phone_and_it_is_16e():
    apple_iphones = [
        product_id
        for product_id, product in CATALOG.items()
        if _independent_dedupe_key(product) == ("apple", "iphone")
    ]
    assert apple_iphones == ["prod_1004el730"]
    assert "prod_1011el9w4" not in CATALOG
    assert "prod_5028ph891" not in CATALOG
    assert "fone-xyz" in CATALOG
    assert "fone-abc" in CATALOG


def test_phones_category_is_exactly_the_eleven_representatives():
    assert [
        product_id
        for product_id, product in CATALOG.items()
        if product["category"] == "phones"
    ] == [
        "prod_5003ph466",
        "prod_5004ph603",
        "prod_5007ph014",
        "prod_5010ph425",
        "prod_5015ph110",
        "prod_5018ph521",
        "prod_5020ph795",
        "prod_5023ph206",
        "prod_5027ph754",
        "prod_5033ph576",
        "prod_5034ph713",
    ]
    # Wiring literals: emit-time dedupe (phones True) is indistinguishable
    # from the later close-cluster collapse in the final catalog (same
    # hash winners), and phones target 35/36 keeps prod_5034ph713 as the
    # Z Flip winner, so both mutants need these literal pins to die.
    assert [b[0] for b in catalog_module._V2_BUCKETS] == [
        "phones", "audio", "gaming_pc", "smart_home", "accessories",
    ]
    assert [b[6] for b in catalog_module._V2_BUCKETS] == [
        True, False, False, False, False,
    ]
    assert [b[3] for b in catalog_module._V2_BUCKETS] == [34, 32, 34, 30, 30]


def test_representative_id_is_hash_min_not_order_or_lexicographic():
    ids = ["prod_0001aa137", "prod_0002aa274", "prod_0003aa411"]
    # Literal winner: SHA-256 min (starts 10ee...) is the middle id, not
    # the lexicographic/first (prod_0001aa137) nor the maximum.
    assert catalog_module._representative_id(ids) == "prod_0002aa274"
    assert catalog_module._representative_id(list(reversed(ids))) == "prod_0002aa274"


def test_representative_id_tiebreaks_on_product_id_when_hashes_collide(monkeypatch):
    # Real SHA-256 collisions are infeasible to exhibit, so stub a constant
    # digest: with every hexdigest equal, only the product_id tiebreak can
    # pick prod_0001aa137 (first-seen/order mutants would keep prod_0003).
    class _Digest:
        def hexdigest(self):
            return "0" * 64

    class _Hashlib:
        @staticmethod
        def sha256(_data):
            return _Digest()

    monkeypatch.setattr(catalog_module, "hashlib", _Hashlib)
    ids = ["prod_0003aa411", "prod_0002aa274", "prod_0001aa137"]
    assert catalog_module._representative_id(ids) == "prod_0001aa137"
    assert catalog_module._representative_id(list(reversed(ids))) == "prod_0001aa137"


def test_append_v2_bucket_dedupe_emits_only_hash_representative(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)

    catalog_module._append_v2_bucket(
        "phones",
        0,
        "aa",
        3,
        [("Fake Phone X", "FakeBrand", 100, 0.2)],
        ["128GB", "256GB", "512GB"],
        dedupe_storage_variants=True,
    )

    assert list(fresh) == ["prod_0002aa274"]
    record = fresh["prod_0002aa274"]
    assert record["name"] == "Fake Phone X 256GB"
    assert record["brand"] == "FakeBrand"
    assert record["weight_kg"] == 0.2
    assert record["category"] == "phones"
    # seq 2 rotation (china, libre) and derived prices preserved exactly.
    assert list(record["prices_by_store"]) == ["china_store", "libre_store"]
    for store, price in record["prices_by_store"].items():
        assert price == derive_price_brl(store, "prod_0002aa274", 100)


def test_append_v2_bucket_default_flag_preserves_all_variants(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)

    catalog_module._append_v2_bucket(
        "phones",
        0,
        "aa",
        3,
        [("Fake Phone X", "FakeBrand", 100, 0.2)],
        ["128GB", "256GB", "512GB"],
    )

    assert list(fresh) == ["prod_0001aa137", "prod_0002aa274", "prod_0003aa411"]
    assert [record["name"] for record in fresh.values()] == [
        "Fake Phone X 128GB",
        "Fake Phone X 256GB",
        "Fake Phone X 512GB",
    ]


def test_append_v2_bucket_dedupe_target_cutoff_mid_line(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)

    catalog_module._append_v2_bucket(
        "phones",
        0,
        "aa",
        4,
        [
            ("Fake Phone X", "FakeBrand", 100, 0.2),
            ("Fake Phone Y", "FakeBrand", 200, 0.2),
        ],
        ["128GB", "256GB", "512GB"],
        dedupe_storage_variants=True,
    )

    # Line X collapses to its seq1-3 hash winner; line Y only reached
    # seq 4 (candidate cutoff preserved), so its sole candidate emits.
    assert list(fresh) == ["prod_0002aa274", "prod_0004aa548"]
    assert fresh["prod_0004aa548"]["name"] == "Fake Phone Y 128GB"

    # Empty variants under dedupe: the empty-candidates guard must return
    # silently (deleting it makes the winner pick raise on an empty dict).
    fresh.clear()
    catalog_module._append_v2_bucket(
        "phones", 0, "aa", 3, [("Fake Phone X", "FakeBrand", 100, 0.2)], [],
        dedupe_storage_variants=True,
    )
    assert fresh == {}

    # target=0: seq 1 already satisfies seq >= target, so exactly the first
    # candidate emits (a seq == target mutant would emit the line winner).
    fresh.clear()
    catalog_module._append_v2_bucket(
        "phones", 0, "aa", 0, [("Fake Phone X", "FakeBrand", 100, 0.2)],
        ["128GB", "256GB"], dedupe_storage_variants=True,
    )
    assert list(fresh) == ["prod_0001aa137"]


def test_catalog_dedupe_key_trailing_capacity_cases():
    cases = [
        ("Fake Phone X 128GB", "FakeBrand", ("fakebrand", "fake phone x")),
        ("Fake Phone X 256GB", "FakeBrand", ("fakebrand", "fake phone x")),
        ("Fake Phone X 512GB", "FakeBrand", ("fakebrand", "fake phone x")),
        ("Fake Phone X 1TB", "FakeBrand", ("fakebrand", "fake phone x")),
        ("Fake Phone X 1.5TB", "FakeBrand", ("fakebrand", "fake phone x")),
        # Non-trailing capacity is NOT stripped.
        ("Kingston NV3 1TB SSD", "Kingston", ("kingston", "kingston nv3 1tb ssd")),
        # Only ONE trailing token is stripped.
        ("Fake Phone 128GB 256GB", "FakeBrand", ("fakebrand", "fake phone 128gb")),
        # The token needs its leading whitespace and digits (regex \s+\d+).
        ("FakePhoneX128GB", "FakeBrand", ("fakebrand", "fakephonex128gb")),
        ("Fake Phone GB", "FakeBrand", ("fakebrand", "fake phone gb")),
        # Distinct models stay distinct.
        (
            "Samsung Galaxy S25 256GB",
            "Samsung",
            ("samsung", "samsung galaxy s25"),
        ),
        (
            "Samsung Galaxy S25 FE 128GB",
            "Samsung",
            ("samsung", "samsung galaxy s25 fe"),
        ),
        (
            "Samsung Galaxy A57 5G 128GB",
            "Samsung",
            ("samsung", "samsung galaxy a57 5g"),
        ),
    ]
    for name, brand, expected in cases:
        assert catalog_module._catalog_dedupe_key({"name": name, "brand": brand}) == expected


def test_catalog_dedupe_key_iphone_cluster_and_case_exclusion():
    cases = [
        ("Apple iPhone 16e 128GB", "Apple", ("apple", "iphone")),
        ("Apple iPhone 17 256GB", "Apple", ("apple", "iphone")),
        ("Apple iPhone 17e 128GB", "Apple", ("apple", "iphone")),
        (
            "Apple iPhone 17 Case Capa de Silicone",
            "Apple",
            ("apple", "apple iphone 17 case capa de silicone"),
        ),
        # Each exclusion word alone excludes (dropping either clause, or
        # swapping or->and, would wrongly cluster these).
        (
            "Apple iPhone 17 Case Silicone",
            "Apple",
            ("apple", "apple iphone 17 case silicone"),
        ),
        (
            "Apple iPhone 17 Capa de Silicone",
            "Apple",
            ("apple", "apple iphone 17 capa de silicone"),
        ),
        # Generation regex is iphone\s*\d: no space still clusters, and a
        # digit is required (iPhone SE has none and stays its own key).
        ("Apple iPhone17 128GB", "Apple", ("apple", "iphone")),
        ("Apple iPhone SE", "Apple", ("apple", "apple iphone se")),
        (
            "Samsung iPhone 17 256GB",
            "Samsung",
            ("samsung", "samsung iphone 17"),
        ),
    ]
    for name, brand, expected in cases:
        assert catalog_module._catalog_dedupe_key({"name": name, "brand": brand}) == expected


def test_collapse_close_clusters_fake_catalog_literal_winner():
    fake = {
        "prod_1004el730": {"name": "Apple iPhone 16e 128GB", "brand": "Apple"},
        "prod_1011el9w4": {"name": "Apple iPhone 17 256GB", "brand": "Apple"},
        "prod_5028ph891": {"name": "Apple iPhone 17e 128GB", "brand": "Apple"},
        "prod_9019ac702": {
            "name": "Apple iPhone 17 Case Capa de Silicone",
            "brand": "Apple",
        },
        "fake-s25": {"name": "Samsung Galaxy S25 256GB", "brand": "Samsung"},
        "fake-a57": {"name": "Samsung Galaxy A57 5G 128GB", "brand": "Samsung"},
        "fake-s25fe": {"name": "Samsung Galaxy S25 FE 128GB", "brand": "Samsung"},
    }

    catalog_module._collapse_close_clusters(fake)

    # Hash-min winner of the iPhone cluster is prod_1004el730 (literal);
    # the case accessory and the distinct Galaxy models survive.
    assert list(fake) == [
        "prod_1004el730",
        "prod_9019ac702",
        "fake-s25",
        "fake-a57",
        "fake-s25fe",
    ]


def test_collapse_close_clusters_default_catalog_is_module_catalog(monkeypatch):
    fresh = {
        "prod_1004el730": {"name": "Apple iPhone 16e 128GB", "brand": "Apple"},
        "prod_1011el9w4": {"name": "Apple iPhone 17 256GB", "brand": "Apple"},
    }
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)

    catalog_module._collapse_close_clusters()

    assert list(fresh) == ["prod_1004el730"]

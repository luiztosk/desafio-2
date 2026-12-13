"""Regenerate the Plan 60 per-store price literals (section 2.3).

Run from the repository root after the per-store change:
    uv run python packages/sim-data/scripts/generate_prices_by_store.py

The output must reproduce the committed ``prices_by_store`` literals in
the sim-data and oracle catalogs exactly.
"""

from sim_data.price_derivation import derive_price_brl

# Plan 60 section 2.3 anchor snapshot 2026-12-13: product_id -> (anchor price,
# stores tuple) read from the pre-change catalogs, where every product still
# carried one global price plus a stores availability list.
ANCHOR_SNAPSHOT: dict[str, tuple[float, tuple[str, ...]]] = {
    "prod_1001el482": (4500.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1002el917": (4000.00, ('libre_store', 'mara_stores')),
    "prod_1003el263": (950.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1004el730": (3300.00, ('libre_store',)),
    "prod_1005el158": (190.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1006el624": (390.00, ('china_store', 'libre_store')),
    "prod_1007el395": (1000.00, ('mara_stores',)),
    "prod_2001hw847": (6000.00, ('libre_store', 'mara_stores')),
    "prod_2002hw519": (650.00, ('china_store',)),
    "prod_2003hw286": (1000.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_2004hw661": (450.00, ('china_store',)),
    "prod_2005hw904": (50.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_2006hw377": (90.00, ('china_store', 'mara_stores')),
    "prod_2007hw728": (650.00, ('mara_stores',)),
    "prod_2008hw143": (170.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_3001fu562": (3500.00, ('libre_store',)),
    "prod_3002fu918": (1200.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_3003fu274": (900.00, ('libre_store', 'mara_stores')),
    "prod_3004fu689": (6000.00, ('libre_store',)),
    "prod_3005fu831": (4000.00, ('mara_stores',)),
    "prod_3006fu257": (150.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4001so745": (450.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4002so386": (320.00, ('libre_store', 'mara_stores')),
    "prod_4003so651": (440.00, ('libre_store', 'mara_stores')),
    "prod_4004so924": (440.00, ('china_store', 'libre_store')),
    "prod_4005so418": (140.00, ('china_store', 'mara_stores')),
    "prod_4006so772": (60.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4007so239": (70.00, ('china_store', 'mara_stores')),
    "prod_4008so586": (300.00, ('libre_store', 'mara_stores')),
    "prod_4009so913": (60.00, ('china_store', 'libre_store')),
    "prod_1008el3x9": (3800.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1009el8m2": (1100.00, ('china_store', 'libre_store')),
    "prod_1010el5q7": (210.00, ('libre_store',)),
    "prod_1011el9w4": (6200.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1012el2n8": (300.00, ('libre_store', 'mara_stores')),
    "prod_1013el6r3": (650.00, ('mara_stores',)),
    "prod_1014el8t5": (2600.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1015el4v9": (2200.00, ('china_store', 'mara_stores')),
    "prod_1016el1z6": (900.00, ('china_store',)),
    "prod_1017el7b2": (3200.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1018el3d8": (1600.00, ('china_store', 'libre_store')),
    "prod_1019el9f5": (2400.00, ('libre_store',)),
    "prod_1020el2h7": (2800.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1021el6j4": (150.00, ('libre_store', 'mara_stores')),
    "prod_1022el8s1": (100.00, ('mara_stores',)),
    "prod_1023el4a9": (630.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_1024el5c6": (2200.00, ('china_store', 'mara_stores')),
    "prod_1025el1e3": (200.00, ('china_store',)),
    "prod_2009hw6t8": (2400.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_2010hw3n5": (3000.00, ('china_store', 'libre_store')),
    "prod_2011hw9q2": (5200.00, ('libre_store',)),
    "prod_2012hw4r7": (1800.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_2013hw8v3": (250.00, ('libre_store', 'mara_stores')),
    "prod_2014hw2x6": (900.00, ('mara_stores',)),
    "prod_2015hw7z4": (900.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_2016hw5b1": (700.00, ('china_store', 'mara_stores')),
    "prod_2017hw1d9": (1800.00, ('china_store',)),
    "prod_2018hw6f3": (2200.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_2019hw3h8": (800.00, ('china_store', 'libre_store')),
    "prod_2020hw9j5": (1300.00, ('libre_store',)),
    "prod_2021hw4k2": (320.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_2022hw8m7": (800.00, ('libre_store', 'mara_stores')),
    "prod_2023hw2p4": (700.00, ('mara_stores',)),
    "prod_2024hw5s9": (650.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_2025hw1t6": (1100.00, ('china_store', 'mara_stores')),
    "prod_2026hw7w3": (250.00, ('china_store',)),
    "prod_3007fu8x4": (1400.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_3008fu3n7": (1600.00, ('china_store', 'libre_store')),
    "prod_3009fu9q5": (3000.00, ('libre_store',)),
    "prod_3010fu4r2": (4500.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_3011fu8v6": (1000.00, ('libre_store', 'mara_stores')),
    "prod_3012fu2x9": (5500.00, ('mara_stores',)),
    "prod_3013fu7z3": (1100.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_3014fu5b8": (1800.00, ('china_store', 'mara_stores')),
    "prod_3015fu1d4": (120.00, ('china_store',)),
    "prod_3016fu6f7": (900.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_3017fu3h2": (600.00, ('china_store', 'libre_store')),
    "prod_3018fu9j6": (1500.00, ('libre_store',)),
    "prod_3019fu4k8": (7500.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_3020fu8m5": (5500.00, ('libre_store', 'mara_stores')),
    "prod_3021fu2p1": (800.00, ('mara_stores',)),
    "prod_3022fu5s7": (850.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_3023fu1t3": (1200.00, ('china_store', 'mara_stores')),
    "prod_3024fu7w9": (2200.00, ('china_store',)),
    "prod_4010so6x2": (350.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4011so3n9": (400.00, ('china_store', 'libre_store')),
    "prod_4012so9q4": (450.00, ('libre_store',)),
    "prod_4013so4r8": (440.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4014so8v5": (450.00, ('libre_store', 'mara_stores')),
    "prod_4015so2x7": (350.00, ('mara_stores',)),
    "prod_4016so7z1": (440.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4017so5b6": (400.00, ('china_store', 'mara_stores')),
    "prod_4018so1d3": (400.00, ('china_store',)),
    "prod_4019so6f9": (900.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4020so3h5": (1200.00, ('china_store', 'libre_store')),
    "prod_4021so9j2": (160.00, ('libre_store',)),
    "prod_4022so4k7": (100.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4023so8m4": (100.00, ('libre_store', 'mara_stores')),
    "prod_4024so2p8": (1400.00, ('mara_stores',)),
    "prod_4025so5s3": (250.00, ('china_store', 'libre_store', 'mara_stores')),
    "prod_4026so1t7": (200.00, ('china_store', 'mara_stores')),
    "prod_4027so7w5": (320.00, ('china_store',)),
    "fone-xyz": (200.00, ('china_store', 'libre_store', 'mara_stores')),
    "fone-abc": (150.00, ('china_store', 'libre_store', 'mara_stores')),
}


CANONICAL_STORES = ("china_store", "libre_store", "mara_stores")


def main() -> None:
    total = 0
    counts = {store: 0 for store in CANONICAL_STORES}
    for product_id, (anchor_price, stores) in ANCHOR_SNAPSHOT.items():
        parts = []
        for store in CANONICAL_STORES:
            if store in stores:
                price = derive_price_brl(store, product_id, anchor_price)
                parts.append(f'"{store}": {price:.2f}')
                counts[store] += 1
                total += 1
        print(f'    "{product_id}": {{{", ".join(parts)}}},')
    print(f"# total offers: {total}")
    print(f"# china_store offers: {counts['china_store']}")
    print(f"# libre_store offers: {counts['libre_store']}")
    print(f"# mara_stores offers: {counts['mara_stores']}")


if __name__ == "__main__":
    main()

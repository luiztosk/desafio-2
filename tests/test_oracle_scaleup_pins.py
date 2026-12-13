"""Per-row exact pins for oracle scale-up rows (Plan 21 Slice B, item 9).

Mutation requirement: mutmut collects only root tests/ (Plan 17 section 11),
so every literal in every new oracle row (72 products + 6 coupons) is
covered by an exact-dict equality assertion in this root-collected file.
Values transcribed from Plan 21 section 3/4, cross-checked against sim_data.
"""

import pytest

from shared_python import oracle

NEW_PRODUCTS: list[tuple[str, dict]] = [
    (
        "prod_1008el3x9",
        {
            "name": "Samsung Galaxy S25 256GB",
            "brand": "Samsung",
            "prices_by_store": {"china_store": 3652.51, "libre_store": 3393.36, "mara_stores": 3329.85},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1009el8m2",
        {
            "name": "Xiaomi Redmi Note 14 128GB",
            "brand": "Xiaomi",
            "prices_by_store": {"china_store": 1274.43, "libre_store": 975.24},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1010el5q7",
        {
            "name": "Samsung Galaxy Fit3 Smartwatch",
            "brand": "Samsung",
            "prices_by_store": {"libre_store": 245.35},
            "weight_kg": 0.03,
            "category": "electronics",
        },
    ),
    (
        "prod_1011el9w4",
        {
            "name": "Apple iPhone 17 256GB",
            "brand": "Apple",
            "prices_by_store": {"china_store": 5716.31, "libre_store": 6177.15, "mara_stores": 5025.70},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1012el2n8",
        {
            "name": "Amazon Fire TV Stick HD",
            "brand": "Amazon",
            "prices_by_store": {"libre_store": 332.48, "mara_stores": 357.34},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1013el6r3",
        {
            "name": "JBL Flip 7 Portable Speaker",
            "brand": "JBL",
            "prices_by_store": {"mara_stores": 657.40},
            "weight_kg": 0.7,
            "category": "electronics",
        },
    ),
    (
        "prod_1014el8t5",
        {
            "name": "Samsung 50-inch Crystal UHD 4K Smart TV",
            "brand": "Samsung",
            "prices_by_store": {"china_store": 2642.03, "libre_store": 2857.49, "mara_stores": 2559.74},
            "weight_kg": 12.0,
            "category": "electronics",
        },
    ),
    (
        "prod_1015el4v9",
        {
            "name": "Samsung Galaxy A57 5G 128GB",
            "brand": "Samsung",
            "prices_by_store": {"china_store": 2483.20, "mara_stores": 1940.07},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1016el1z6",
        {
            "name": "Motorola Moto G35 5G 128GB",
            "brand": "Motorola",
            "prices_by_store": {"china_store": 1056.86},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1017el7b2",
        {
            "name": "Apple Watch Series 11 45mm",
            "brand": "Apple",
            "prices_by_store": {"china_store": 3181.97, "libre_store": 3548.77, "mara_stores": 2924.68},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1018el3d8",
        {
            "name": "Xiaomi Poco X7 256GB",
            "brand": "POCO",
            "prices_by_store": {"china_store": 1476.11, "libre_store": 1561.13},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1019el9f5",
        {
            "name": "Sony WH-1000XM6 Wireless Headphones",
            "brand": "Sony",
            "prices_by_store": {"libre_store": 2426.75},
            "weight_kg": 0.3,
            "category": "electronics",
        },
    ),
    (
        "prod_1020el2h7",
        {
            "name": "LG 55-inch UHD 4K Smart TV",
            "brand": "LG",
            "prices_by_store": {"china_store": 3255.18, "libre_store": 3067.71, "mara_stores": 2425.99},
            "weight_kg": 14.0,
            "category": "electronics",
        },
    ),
    (
        "prod_1021el6j4",
        {
            "name": "Anker Soundcore P20i True Wireless Earbuds",
            "brand": "Anker",
            "prices_by_store": {"libre_store": 157.32, "mara_stores": 175.65},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1022el8s1",
        {
            "name": "Philips TAT1109 True Wireless Earbuds",
            "brand": "Philips",
            "prices_by_store": {"mara_stores": 97.72},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1023el4a9",
        {
            "name": "Amazon Echo Show 5 (3rd Generation)",
            "brand": "Amazon",
            "prices_by_store": {"china_store": 579.43, "libre_store": 748.37, "mara_stores": 549.80},
            "weight_kg": 0.4,
            "category": "electronics",
        },
    ),
    (
        "prod_1024el5c6",
        {
            "name": "Garmin Forerunner 255 Smartwatch",
            "brand": "Garmin",
            "prices_by_store": {"china_store": 1890.82, "mara_stores": 2523.86},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1025el1e3",
        {
            "name": "Roku Streaming Stick HD 2025",
            "brand": "Roku",
            "prices_by_store": {"china_store": 225.55},
            "weight_kg": 0.03,
            "category": "electronics",
        },
    ),
    (
        "prod_2009hw6t8",
        {
            "name": "AMD Ryzen 7 5800X3D Processor",
            "brand": "AMD",
            "prices_by_store": {"china_store": 2595.04, "libre_store": 2127.13, "mara_stores": 2283.96},
            "weight_kg": 0.3,
            "category": "hardware",
        },
    ),
    (
        "prod_2010hw3n5",
        {
            "name": "ASRock Radeon RX 7600 Challenger Pro 8GB Graphics Card",
            "brand": "ASRock",
            "prices_by_store": {"china_store": 3334.13, "libre_store": 3543.87},
            "weight_kg": 0.8,
            "category": "hardware",
        },
    ),
    (
        "prod_2011hw9q2",
        {
            "name": "NVIDIA GeForce RTX 5070 12GB Graphics Card",
            "brand": "NVIDIA",
            "prices_by_store": {"libre_store": 5149.25},
            "weight_kg": 1.1,
            "category": "hardware",
        },
    ),
    (
        "prod_2012hw4r7",
        {
            "name": "Kingston KC3000 2TB SSD",
            "brand": "Kingston",
            "prices_by_store": {"china_store": 1985.12, "libre_store": 1844.94, "mara_stores": 1488.11},
            "weight_kg": 0.06,
            "category": "hardware",
        },
    ),
    (
        "prod_2013hw8v3",
        {
            "name": "XPG Spectrix D35G 8GB DDR4 Memory",
            "brand": "XPG",
            "prices_by_store": {"libre_store": 261.96, "mara_stores": 201.76},
            "weight_kg": 0.05,
            "category": "hardware",
        },
    ),
    (
        "prod_2014hw2x6",
        {
            "name": "Corsair Vengeance RGB 32GB DDR5 Memory",
            "brand": "Corsair",
            "prices_by_store": {"mara_stores": 1005.44},
            "weight_kg": 0.1,
            "category": "hardware",
        },
    ),
    (
        "prod_2015hw7z4",
        {
            "name": "Logitech G PRO X Superlight 2 Wireless Mouse",
            "brand": "Logitech",
            "prices_by_store": {"china_store": 751.25, "libre_store": 926.23, "mara_stores": 913.43},
            "weight_kg": 0.06,
            "category": "hardware",
        },
    ),
    (
        "prod_2016hw5b1",
        {
            "name": "Razer DeathAdder V3 Wireless Mouse",
            "brand": "Razer",
            "prices_by_store": {"china_store": 673.67, "mara_stores": 743.39},
            "weight_kg": 0.07,
            "category": "hardware",
        },
    ),
    (
        "prod_2017hw1d9",
        {
            "name": "Samsung Odyssey G5 27-inch Gaming Monitor",
            "brand": "Samsung",
            "prices_by_store": {"china_store": 2117.30},
            "weight_kg": 5.5,
            "category": "hardware",
        },
    ),
    (
        "prod_2018hw6f3",
        {
            "name": "LG UltraGear 27-inch QHD Gaming Monitor",
            "brand": "LG",
            "prices_by_store": {"china_store": 2378.94, "libre_store": 1965.56, "mara_stores": 2609.48},
            "weight_kg": 5.0,
            "category": "hardware",
        },
    ),
    (
        "prod_2019hw3h8",
        {
            "name": "HyperX Cloud III Wireless Headset",
            "brand": "HyperX",
            "prices_by_store": {"china_store": 769.11, "libre_store": 922.84},
            "weight_kg": 0.35,
            "category": "hardware",
        },
    ),
    (
        "prod_2020hw9j5",
        {
            "name": "ASUS TUF Gaming B650M-Plus Motherboard",
            "brand": "ASUS",
            "prices_by_store": {"libre_store": 1228.50},
            "weight_kg": 1.0,
            "category": "hardware",
        },
    ),
    (
        "prod_2021hw4k2",
        {
            "name": "Gigabyte P650G 650W Power Supply",
            "brand": "Gigabyte",
            "prices_by_store": {"china_store": 269.40, "libre_store": 355.81, "mara_stores": 365.29},
            "weight_kg": 1.4,
            "category": "hardware",
        },
    ),
    (
        "prod_2022hw8m7",
        {
            "name": "Corsair RM850e 850W Power Supply",
            "brand": "Corsair",
            "prices_by_store": {"libre_store": 661.86, "mara_stores": 689.24},
            "weight_kg": 1.6,
            "category": "hardware",
        },
    ),
    (
        "prod_2023hw2p4",
        {
            "name": "Western Digital Black SN7100 1TB SSD",
            "brand": "Western Digital",
            "prices_by_store": {"mara_stores": 819.21},
            "weight_kg": 0.05,
            "category": "hardware",
        },
    ),
    (
        "prod_2024hw5s9",
        {
            "name": "Logitech MX Master 3S Wireless Mouse",
            "brand": "Logitech",
            "prices_by_store": {"china_store": 719.73, "libre_store": 574.98, "mara_stores": 535.62},
            "weight_kg": 0.14,
            "category": "hardware",
        },
    ),
    (
        "prod_2025hw1t6",
        {
            "name": "Razer BlackWidow V4 Mechanical Keyboard",
            "brand": "Razer",
            "prices_by_store": {"china_store": 947.02, "mara_stores": 931.14},
            "weight_kg": 1.2,
            "category": "hardware",
        },
    ),
    (
        "prod_2026hw7w3",
        {
            "name": "Attack Shark X11 Wireless Gaming Mouse",
            "brand": "Attack Shark",
            "prices_by_store": {"china_store": 202.67},
            "weight_kg": 0.08,
            "category": "hardware",
        },
    ),
    (
        "prod_3007fu8x4",
        {
            "name": "DXRacer Formula Gaming Chair",
            "brand": "DXRacer",
            "prices_by_store": {"china_store": 1473.70, "libre_store": 1455.30, "mara_stores": 1390.35},
            "weight_kg": 17.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3008fu3n7",
        {
            "name": "AKRacing Core EX Gaming Chair",
            "brand": "AKRacing",
            "prices_by_store": {"china_store": 1289.76, "libre_store": 1843.50},
            "weight_kg": 20.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3009fu9q5",
        {
            "name": "Steelcase Series 1 Office Chair",
            "brand": "Steelcase",
            "prices_by_store": {"libre_store": 2692.50},
            "weight_kg": 15.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3010fu4r2",
        {
            "name": "Herman Miller Sayl Office Chair",
            "brand": "Herman Miller",
            "prices_by_store": {"china_store": 4377.30, "libre_store": 3660.40, "mara_stores": 4110.89},
            "weight_kg": 16.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3011fu8v6",
        {
            "name": "ThunderX3 XCore Gaming Chair",
            "brand": "ThunderX3",
            "prices_by_store": {"libre_store": 1063.64, "mara_stores": 1084.11},
            "weight_kg": 16.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3012fu2x9",
        {
            "name": "Secretlab MAGNUS Pro XL Sit-to-Stand Desk",
            "brand": "Secretlab",
            "prices_by_store": {"mara_stores": 5813.54},
            "weight_kg": 45.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3013fu7z3",
        {
            "name": "DT3 Diana XL Gaming Chair",
            "brand": "DT3",
            "prices_by_store": {"china_store": 932.71, "libre_store": 1139.61, "mara_stores": 1046.18},
            "weight_kg": 17.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3014fu5b8",
        {
            "name": "Elements Astra Gaming Desk",
            "brand": "Elements",
            "prices_by_store": {"china_store": 1613.62, "mara_stores": 1634.08},
            "weight_kg": 28.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3015fu1d4",
        {
            "name": "Multilaser Monitor Arm",
            "brand": "Multilaser",
            "prices_by_store": {"china_store": 104.26},
            "weight_kg": 1.5,
            "category": "furniture",
        },
    ),
    (
        "prod_3016fu6f7",
        {
            "name": "Husky Gaming G500 Chair",
            "brand": "Husky",
            "prices_by_store": {"china_store": 952.89, "libre_store": 911.23, "mara_stores": 911.38},
            "weight_kg": 15.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3017fu3h2",
        {
            "name": "Secretlab Premium Footrest",
            "brand": "Secretlab",
            "prices_by_store": {"china_store": 568.37, "libre_store": 628.84},
            "weight_kg": 3.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3018fu9j6",
        {
            "name": "DT3 Evo Gaming Desk",
            "brand": "DT3",
            "prices_by_store": {"libre_store": 1548.00},
            "weight_kg": 25.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3019fu4k8",
        {
            "name": "Herman Miller Embody Office Chair",
            "brand": "Herman Miller",
            "prices_by_store": {"china_store": 7248.19, "libre_store": 7351.63, "mara_stores": 6563.07},
            "weight_kg": 22.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3020fu8m5",
        {
            "name": "Steelcase Leap Office Chair",
            "brand": "Steelcase",
            "prices_by_store": {"libre_store": 5885.25, "mara_stores": 5352.97},
            "weight_kg": 18.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3021fu2p1",
        {
            "name": "Mancer Phoenix Gaming Chair",
            "brand": "Mancer",
            "prices_by_store": {"mara_stores": 815.39},
            "weight_kg": 14.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3022fu5s7",
        {
            "name": "Elements Venus Gaming Chair",
            "brand": "Elements",
            "prices_by_store": {"china_store": 992.90, "libre_store": 685.24, "mara_stores": 1005.66},
            "weight_kg": 14.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3023fu1t3",
        {
            "name": "Multilaser Gaming Desk",
            "brand": "Multilaser",
            "prices_by_store": {"china_store": 1334.61, "mara_stores": 1326.02},
            "weight_kg": 25.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3024fu7w9",
        {
            "name": "DXRacer King Series Gaming Chair",
            "brand": "DXRacer",
            "prices_by_store": {"china_store": 1864.28},
            "weight_kg": 24.0,
            "category": "furniture",
        },
    ),
    (
        "prod_4010so6x2",
        {
            "name": "Elden Ring: Shadow of the Erdtree - PlayStation 5",
            "brand": "Bandai Namco",
            "prices_by_store": {"china_store": 400.05, "libre_store": 315.83, "mara_stores": 414.80},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4011so3n9",
        {
            "name": "Black Myth: Wukong - PlayStation 5",
            "brand": "Game Science",
            "prices_by_store": {"china_store": 446.60, "libre_store": 428.36},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4012so9q4",
        {
            "name": "Call of Duty: Black Ops 7 - PlayStation 5",
            "brand": "Activision",
            "prices_by_store": {"libre_store": 377.98},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4013so4r8",
        {
            "name": "Ghost of Yotei - PlayStation 5",
            "brand": "PlayStation",
            "prices_by_store": {"china_store": 502.51, "libre_store": 433.35, "mara_stores": 462.39},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4014so8v5",
        {
            "name": "Death Stranding 2: On the Beach - PlayStation 5",
            "brand": "PlayStation",
            "prices_by_store": {"libre_store": 410.13, "mara_stores": 412.32},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4015so2x7",
        {
            "name": "Super Mario Bros. Wonder - Nintendo Switch",
            "brand": "Nintendo",
            "prices_by_store": {"mara_stores": 300.81},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4016so7z1",
        {
            "name": "Donkey Kong Bananza - Nintendo Switch 2",
            "brand": "Nintendo",
            "prices_by_store": {"china_store": 390.31, "libre_store": 514.55, "mara_stores": 503.60},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4017so5b6",
        {
            "name": "The Legend of Zelda: Tears of the Kingdom - Nintendo Switch",
            "brand": "Nintendo",
            "prices_by_store": {"china_store": 369.70, "mara_stores": 340.09},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4018so1d3",
        {
            "name": "Forza Horizon 6 - Xbox Series X",
            "brand": "Xbox",
            "prices_by_store": {"china_store": 376.92},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4019so6f9",
        {
            "name": "Microsoft Office Home & Student 2024",
            "brand": "Microsoft",
            "prices_by_store": {"china_store": 1070.99, "libre_store": 927.97, "mara_stores": 1019.26},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4020so3h5",
        {
            "name": "Windows 11 Pro (Digital License)",
            "brand": "Microsoft",
            "prices_by_store": {"china_store": 1419.59, "libre_store": 1053.06},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4021so9j2",
        {
            "name": "Xbox Game Pass Ultimate (3 Months)",
            "brand": "Xbox",
            "prices_by_store": {"libre_store": 141.76},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4022so4k7",
        {
            "name": "PlayStation Store Gift Card BRL 100",
            "brand": "PlayStation",
            "prices_by_store": {"china_store": 94.13, "libre_store": 112.10, "mara_stores": 114.60},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4023so8m4",
        {
            "name": "Nintendo eShop Gift Card BRL 100",
            "brand": "Nintendo",
            "prices_by_store": {"libre_store": 87.83, "mara_stores": 102.48},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4024so2p8",
        {
            "name": "Adobe Creative Cloud (1 Year)",
            "brand": "Adobe",
            "prices_by_store": {"mara_stores": 1431.35},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4025so5s3",
        {
            "name": "Spotify Premium (12 Months)",
            "brand": "Spotify",
            "prices_by_store": {"china_store": 234.77, "libre_store": 280.90, "mara_stores": 291.93},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4026so1t7",
        {
            "name": "Kaspersky Premium Antivirus (1 Year)",
            "brand": "Kaspersky",
            "prices_by_store": {"china_store": 182.51, "mara_stores": 161.54},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4027so7w5",
        {
            "name": "EA Sports FC 27 - Nintendo Switch 2",
            "brand": "Electronic Arts",
            "prices_by_store": {"china_store": 287.03},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
]

NEW_COUPONS: list[tuple[str, dict]] = [
    (
        "GAMER10",
        {
            "store": "libre_store",
            "discount_pct": 10.0,
            "first_purchase_only": False,
            "min_total": 1500.0,
            "category": "hardware",
        },
    ),
    (
        "SOFT10",
        {
            "store": "libre_store",
            "discount_pct": 10.0,
            "first_purchase_only": False,
            "min_total": 200.0,
            "category": "software",
        },
    ),
    (
        "CASA20",
        {
            "store": "mara_stores",
            "discount_pct": 20.0,
            "first_purchase_only": False,
            "min_total": 500.0,
            "category": "furniture",
        },
    ),
    (
        "JOGO20",
        {
            "store": "mara_stores",
            "discount_pct": 20.0,
            "first_purchase_only": False,
            "min_total": 300.0,
            "category": "software",
        },
    ),
    (
        "TECH25",
        {
            "store": "china_store",
            "discount_pct": 25.0,
            "first_purchase_only": False,
            "min_total": 500.0,
            "category": "electronics",
        },
    ),
    (
        "SETUP25",
        {
            "store": "china_store",
            "discount_pct": 25.0,
            "first_purchase_only": False,
            "min_total": 800.0,
            "category": "hardware",
        },
    ),
]


@pytest.mark.parametrize(("product_id", "expected"), NEW_PRODUCTS)
def test_scaleup_new_product_exact_dict(product_id, expected):
    assert oracle.CATALOG[product_id] == expected


@pytest.mark.parametrize(("code", "expected"), NEW_COUPONS)
def test_scaleup_new_coupon_exact_dict(code, expected):
    assert oracle.COUPON_DB[code] == expected

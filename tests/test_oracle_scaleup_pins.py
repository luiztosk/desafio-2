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
            "price": 3800.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1009el8m2",
        {
            "name": "Xiaomi Redmi Note 14 128GB",
            "brand": "Xiaomi",
            "price": 1100.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_1010el5q7",
        {
            "name": "Samsung Galaxy Fit3 Smartwatch",
            "brand": "Samsung",
            "price": 210.00,
            "weight_kg": 0.03,
            "category": "electronics",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_1011el9w4",
        {
            "name": "Apple iPhone 17 256GB",
            "brand": "Apple",
            "price": 6200.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1012el2n8",
        {
            "name": "Amazon Fire TV Stick HD",
            "brand": "Amazon",
            "price": 300.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1013el6r3",
        {
            "name": "JBL Flip 7 Portable Speaker",
            "brand": "JBL",
            "price": 650.00,
            "weight_kg": 0.7,
            "category": "electronics",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_1014el8t5",
        {
            "name": "Samsung 50-inch Crystal UHD 4K Smart TV",
            "brand": "Samsung",
            "price": 2600.00,
            "weight_kg": 12.0,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1015el4v9",
        {
            "name": "Samsung Galaxy A57 5G 128GB",
            "brand": "Samsung",
            "price": 2200.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_1016el1z6",
        {
            "name": "Motorola Moto G35 5G 128GB",
            "brand": "Motorola",
            "price": 900.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_1017el7b2",
        {
            "name": "Apple Watch Series 11 45mm",
            "brand": "Apple",
            "price": 3200.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1018el3d8",
        {
            "name": "Xiaomi Poco X7 256GB",
            "brand": "POCO",
            "price": 1600.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_1019el9f5",
        {
            "name": "Sony WH-1000XM6 Wireless Headphones",
            "brand": "Sony",
            "price": 2400.00,
            "weight_kg": 0.3,
            "category": "electronics",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_1020el2h7",
        {
            "name": "LG 55-inch UHD 4K Smart TV",
            "brand": "LG",
            "price": 2800.00,
            "weight_kg": 14.0,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1021el6j4",
        {
            "name": "Anker Soundcore P20i True Wireless Earbuds",
            "brand": "Anker",
            "price": 150.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1022el8s1",
        {
            "name": "Philips TAT1109 True Wireless Earbuds",
            "brand": "Philips",
            "price": 100.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_1023el4a9",
        {
            "name": "Amazon Echo Show 5 (3rd Generation)",
            "brand": "Amazon",
            "price": 630.00,
            "weight_kg": 0.4,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1024el5c6",
        {
            "name": "Garmin Forerunner 255 Smartwatch",
            "brand": "Garmin",
            "price": 2200.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_1025el1e3",
        {
            "name": "Roku Streaming Stick HD 2025",
            "brand": "Roku",
            "price": 200.00,
            "weight_kg": 0.03,
            "category": "electronics",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_2009hw6t8",
        {
            "name": "AMD Ryzen 7 5800X3D Processor",
            "brand": "AMD",
            "price": 2400.00,
            "weight_kg": 0.3,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2010hw3n5",
        {
            "name": "ASRock Radeon RX 7600 Challenger Pro 8GB Graphics Card",
            "brand": "ASRock",
            "price": 3000.00,
            "weight_kg": 0.8,
            "category": "hardware",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_2011hw9q2",
        {
            "name": "NVIDIA GeForce RTX 5070 12GB Graphics Card",
            "brand": "NVIDIA",
            "price": 5200.00,
            "weight_kg": 1.1,
            "category": "hardware",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_2012hw4r7",
        {
            "name": "Kingston KC3000 2TB SSD",
            "brand": "Kingston",
            "price": 1800.00,
            "weight_kg": 0.06,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2013hw8v3",
        {
            "name": "XPG Spectrix D35G 8GB DDR4 Memory",
            "brand": "XPG",
            "price": 250.00,
            "weight_kg": 0.05,
            "category": "hardware",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2014hw2x6",
        {
            "name": "Corsair Vengeance RGB 32GB DDR5 Memory",
            "brand": "Corsair",
            "price": 900.00,
            "weight_kg": 0.1,
            "category": "hardware",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_2015hw7z4",
        {
            "name": "Logitech G PRO X Superlight 2 Wireless Mouse",
            "brand": "Logitech",
            "price": 900.00,
            "weight_kg": 0.06,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2016hw5b1",
        {
            "name": "Razer DeathAdder V3 Wireless Mouse",
            "brand": "Razer",
            "price": 700.00,
            "weight_kg": 0.07,
            "category": "hardware",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_2017hw1d9",
        {
            "name": "Samsung Odyssey G5 27-inch Gaming Monitor",
            "brand": "Samsung",
            "price": 1800.00,
            "weight_kg": 5.5,
            "category": "hardware",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_2018hw6f3",
        {
            "name": "LG UltraGear 27-inch QHD Gaming Monitor",
            "brand": "LG",
            "price": 2200.00,
            "weight_kg": 5.0,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2019hw3h8",
        {
            "name": "HyperX Cloud III Wireless Headset",
            "brand": "HyperX",
            "price": 800.00,
            "weight_kg": 0.35,
            "category": "hardware",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_2020hw9j5",
        {
            "name": "ASUS TUF Gaming B650M-Plus Motherboard",
            "brand": "ASUS",
            "price": 1300.00,
            "weight_kg": 1.0,
            "category": "hardware",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_2021hw4k2",
        {
            "name": "Gigabyte P650G 650W Power Supply",
            "brand": "Gigabyte",
            "price": 320.00,
            "weight_kg": 1.4,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2022hw8m7",
        {
            "name": "Corsair RM850e 850W Power Supply",
            "brand": "Corsair",
            "price": 800.00,
            "weight_kg": 1.6,
            "category": "hardware",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2023hw2p4",
        {
            "name": "Western Digital Black SN7100 1TB SSD",
            "brand": "Western Digital",
            "price": 700.00,
            "weight_kg": 0.05,
            "category": "hardware",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_2024hw5s9",
        {
            "name": "Logitech MX Master 3S Wireless Mouse",
            "brand": "Logitech",
            "price": 650.00,
            "weight_kg": 0.14,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2025hw1t6",
        {
            "name": "Razer BlackWidow V4 Mechanical Keyboard",
            "brand": "Razer",
            "price": 1100.00,
            "weight_kg": 1.2,
            "category": "hardware",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_2026hw7w3",
        {
            "name": "Attack Shark X11 Wireless Gaming Mouse",
            "brand": "Attack Shark",
            "price": 250.00,
            "weight_kg": 0.08,
            "category": "hardware",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_3007fu8x4",
        {
            "name": "DXRacer Formula Gaming Chair",
            "brand": "DXRacer",
            "price": 1400.00,
            "weight_kg": 17.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3008fu3n7",
        {
            "name": "AKRacing Core EX Gaming Chair",
            "brand": "AKRacing",
            "price": 1600.00,
            "weight_kg": 20.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_3009fu9q5",
        {
            "name": "Steelcase Series 1 Office Chair",
            "brand": "Steelcase",
            "price": 3000.00,
            "weight_kg": 15.0,
            "category": "furniture",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_3010fu4r2",
        {
            "name": "Herman Miller Sayl Office Chair",
            "brand": "Herman Miller",
            "price": 4500.00,
            "weight_kg": 16.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3011fu8v6",
        {
            "name": "ThunderX3 XCore Gaming Chair",
            "brand": "ThunderX3",
            "price": 1000.00,
            "weight_kg": 16.0,
            "category": "furniture",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3012fu2x9",
        {
            "name": "Secretlab MAGNUS Pro XL Sit-to-Stand Desk",
            "brand": "Secretlab",
            "price": 5500.00,
            "weight_kg": 45.0,
            "category": "furniture",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_3013fu7z3",
        {
            "name": "DT3 Diana XL Gaming Chair",
            "brand": "DT3",
            "price": 1100.00,
            "weight_kg": 17.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3014fu5b8",
        {
            "name": "Elements Astra Gaming Desk",
            "brand": "Elements",
            "price": 1800.00,
            "weight_kg": 28.0,
            "category": "furniture",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_3015fu1d4",
        {
            "name": "Multilaser Monitor Arm",
            "brand": "Multilaser",
            "price": 120.00,
            "weight_kg": 1.5,
            "category": "furniture",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_3016fu6f7",
        {
            "name": "Husky Gaming G500 Chair",
            "brand": "Husky",
            "price": 900.00,
            "weight_kg": 15.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3017fu3h2",
        {
            "name": "Secretlab Premium Footrest",
            "brand": "Secretlab",
            "price": 600.00,
            "weight_kg": 3.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_3018fu9j6",
        {
            "name": "DT3 Evo Gaming Desk",
            "brand": "DT3",
            "price": 1500.00,
            "weight_kg": 25.0,
            "category": "furniture",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_3019fu4k8",
        {
            "name": "Herman Miller Embody Office Chair",
            "brand": "Herman Miller",
            "price": 7500.00,
            "weight_kg": 22.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3020fu8m5",
        {
            "name": "Steelcase Leap Office Chair",
            "brand": "Steelcase",
            "price": 5500.00,
            "weight_kg": 18.0,
            "category": "furniture",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3021fu2p1",
        {
            "name": "Mancer Phoenix Gaming Chair",
            "brand": "Mancer",
            "price": 800.00,
            "weight_kg": 14.0,
            "category": "furniture",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_3022fu5s7",
        {
            "name": "Elements Venus Gaming Chair",
            "brand": "Elements",
            "price": 850.00,
            "weight_kg": 14.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3023fu1t3",
        {
            "name": "Multilaser Gaming Desk",
            "brand": "Multilaser",
            "price": 1200.00,
            "weight_kg": 25.0,
            "category": "furniture",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_3024fu7w9",
        {
            "name": "DXRacer King Series Gaming Chair",
            "brand": "DXRacer",
            "price": 2200.00,
            "weight_kg": 24.0,
            "category": "furniture",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_4010so6x2",
        {
            "name": "Elden Ring: Shadow of the Erdtree - PlayStation 5",
            "brand": "Bandai Namco",
            "price": 350.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4011so3n9",
        {
            "name": "Black Myth: Wukong - PlayStation 5",
            "brand": "Game Science",
            "price": 400.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_4012so9q4",
        {
            "name": "Call of Duty: Black Ops 7 - PlayStation 5",
            "brand": "Activision",
            "price": 450.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_4013so4r8",
        {
            "name": "Ghost of Yotei - PlayStation 5",
            "brand": "PlayStation",
            "price": 440.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4014so8v5",
        {
            "name": "Death Stranding 2: On the Beach - PlayStation 5",
            "brand": "PlayStation",
            "price": 450.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4015so2x7",
        {
            "name": "Super Mario Bros. Wonder - Nintendo Switch",
            "brand": "Nintendo",
            "price": 350.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_4016so7z1",
        {
            "name": "Donkey Kong Bananza - Nintendo Switch 2",
            "brand": "Nintendo",
            "price": 440.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4017so5b6",
        {
            "name": "The Legend of Zelda: Tears of the Kingdom - Nintendo Switch",
            "brand": "Nintendo",
            "price": 400.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_4018so1d3",
        {
            "name": "Forza Horizon 6 - Xbox Series X",
            "brand": "Xbox",
            "price": 400.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_4019so6f9",
        {
            "name": "Microsoft Office Home & Student 2024",
            "brand": "Microsoft",
            "price": 900.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4020so3h5",
        {
            "name": "Windows 11 Pro (Digital License)",
            "brand": "Microsoft",
            "price": 1200.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_4021so9j2",
        {
            "name": "Xbox Game Pass Ultimate (3 Months)",
            "brand": "Xbox",
            "price": 160.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_4022so4k7",
        {
            "name": "PlayStation Store Gift Card BRL 100",
            "brand": "PlayStation",
            "price": 100.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4023so8m4",
        {
            "name": "Nintendo eShop Gift Card BRL 100",
            "brand": "Nintendo",
            "price": 100.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4024so2p8",
        {
            "name": "Adobe Creative Cloud (1 Year)",
            "brand": "Adobe",
            "price": 1400.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_4025so5s3",
        {
            "name": "Spotify Premium (12 Months)",
            "brand": "Spotify",
            "price": 250.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4026so1t7",
        {
            "name": "Kaspersky Premium Antivirus (1 Year)",
            "brand": "Kaspersky",
            "price": 200.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_4027so7w5",
        {
            "name": "EA Sports FC 27 - Nintendo Switch 2",
            "brand": "Electronic Arts",
            "price": 320.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store"],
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

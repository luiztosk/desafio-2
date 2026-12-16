"""Checkout oracle — single source of truth for final price computation.

Called by: the evaluator, the benchmark runner, and (optionally) the buyer API.
Same implementation everywhere.
"""

from collections.abc import Mapping

from .schemas import InvocationState, OrderCommit

# Simulated catalog (BRL). Keys match product_id used by commit_offer.
CATALOG: dict[str, dict] = {
    "fone-xyz": {
        "prices_by_store": {"china_store": 175.14, "libre_store": 182.01, "mara_stores": 216.53},
        "name": "Fone XYZ",
        "weight_kg": 0.3,
        "category": "electronics",
    },
    "fone-abc": {
        "prices_by_store": {"china_store": 157.20, "libre_store": 175.70, "mara_stores": 125.04},
        "name": "Fone ABC",
        "weight_kg": 0.25,
        "category": "electronics",
    },
    "prod_1001el482": {
        "prices_by_store": {"china_store": 4876.85, "libre_store": 4444.74, "mara_stores": 4037.71},
        "name": "Sony PlayStation 5 Slim Digital 825GB",
        "brand": "Sony",
        "weight_kg": 3.9,
        "category": "electronics",
    },
    "prod_1002el917": {
        "prices_by_store": {"libre_store": 4648.94, "mara_stores": 4527.25},
        "name": "Nintendo Switch 2 256GB",
        "brand": "Nintendo",
        "weight_kg": 0.6,
        "category": "electronics",
    },
    "prod_1003el263": {
        "prices_by_store": {"china_store": 952.15, "libre_store": 857.43, "mara_stores": 1066.80},
        "name": "Samsung Galaxy A17 128GB",
        "brand": "Samsung",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1004el730": {
        "prices_by_store": {"libre_store": 2839.63},
        "name": "Apple iPhone 16e 128GB",
        "brand": "Apple",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1005el158": {
        "prices_by_store": {"china_store": 196.12, "libre_store": 168.99, "mara_stores": 178.97},
        "name": "JBL Tune 530BT Wireless Headphones",
        "brand": "JBL",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1006el624": {
        "prices_by_store": {"china_store": 452.12, "libre_store": 417.35},
        "name": "Amazon Echo Dot (5th Generation)",
        "brand": "Amazon",
        "weight_kg": 0.3,
        "category": "electronics",
    },
    "prod_1007el395": {
        "prices_by_store": {"mara_stores": 1163.70},
        "name": "Samsung 32-inch LED Smart TV",
        "brand": "Samsung",
        "weight_kg": 3.8,
        "category": "electronics",
    },
    "prod_2001hw847": {
        "prices_by_store": {"libre_store": 6646.26, "mara_stores": 6636.08},
        "name": "NVIDIA GeForce RTX 5060 Ti 16GB Graphics Card",
        "brand": "NVIDIA",
        "weight_kg": 1.2,
        "category": "hardware",
    },
    "prod_2002hw519": {
        "prices_by_store": {"china_store": 716.78},
        "name": "AMD Ryzen 5 5500 Processor",
        "brand": "AMD",
        "weight_kg": 0.3,
        "category": "hardware",
    },
    "prod_2003hw286": {
        "prices_by_store": {"china_store": 1198.29, "libre_store": 806.89, "mara_stores": 834.81},
        "name": "Kingston NV3 1TB SSD",
        "brand": "Kingston",
        "weight_kg": 0.05,
        "category": "hardware",
    },
    "prod_2004hw661": {
        "prices_by_store": {"china_store": 496.34},
        "name": "Kingston FURY Beast 16GB DDR5 Memory",
        "brand": "Kingston",
        "weight_kg": 0.05,
        "category": "hardware",
    },
    "prod_2005hw904": {
        "prices_by_store": {"china_store": 57.44, "libre_store": 49.65, "mara_stores": 42.79},
        "name": "Logitech M170 Wireless Mouse",
        "brand": "Logitech",
        "weight_kg": 0.09,
        "category": "hardware",
    },
    "prod_2006hw377": {
        "prices_by_store": {"china_store": 81.52, "mara_stores": 87.87},
        "name": "Redragon Cobra Chroma RGB Gaming Mouse",
        "brand": "Redragon",
        "weight_kg": 0.12,
        "category": "hardware",
    },
    "prod_2007hw728": {
        "prices_by_store": {"mara_stores": 708.71},
        "name": "AOC AGON G50 24-inch Gaming Monitor",
        "brand": "AOC",
        "weight_kg": 3.5,
        "category": "hardware",
    },
    "prod_2008hw143": {
        "prices_by_store": {"china_store": 187.26, "libre_store": 170.05, "mara_stores": 149.65},
        "name": "Havit Fuxi H3 Wireless Gaming Headset",
        "brand": "Havit",
        "weight_kg": 0.3,
        "category": "hardware",
    },
    "prod_3001fu562": {
        "prices_by_store": {"libre_store": 3151.67},
        "name": "Secretlab TITAN Evo Gaming Chair",
        "brand": "Secretlab",
        "weight_kg": 28.0,
        "category": "furniture",
    },
    "prod_3002fu918": {
        "prices_by_store": {"china_store": 1428.47, "libre_store": 964.05, "mara_stores": 1027.62},
        "name": "ThunderX3 TC5 Gaming Chair",
        "brand": "ThunderX3",
        "weight_kg": 17.0,
        "category": "furniture",
    },
    "prod_3003fu274": {
        "prices_by_store": {"libre_store": 959.26, "mara_stores": 1034.08},
        "name": "DT3 Diana Gaming Chair",
        "brand": "DT3",
        "weight_kg": 15.0,
        "category": "furniture",
    },
    "prod_3004fu689": {
        "prices_by_store": {"libre_store": 6893.83},
        "name": "Herman Miller Aeron Office Chair",
        "brand": "Herman Miller",
        "weight_kg": 18.0,
        "category": "furniture",
    },
    "prod_3005fu831": {
        "prices_by_store": {"mara_stores": 4005.88},
        "name": "Secretlab MAGNUS Pro Desk",
        "brand": "Secretlab",
        "weight_kg": 35.0,
        "category": "furniture",
    },
    "prod_3006fu257": {
        "prices_by_store": {"china_store": 145.66, "libre_store": 166.74, "mara_stores": 170.31},
        "name": "ELG F80N Monitor Arm",
        "brand": "ELG",
        "weight_kg": 1.8,
        "category": "furniture",
    },
    "prod_4001so745": {
        "prices_by_store": {"china_store": 397.65, "libre_store": 383.83, "mara_stores": 507.17},
        "name": "Grand Theft Auto VI - PlayStation 5",
        "brand": "Rockstar Games",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4002so386": {
        "prices_by_store": {"libre_store": 261.81, "mara_stores": 382.71},
        "name": "EA Sports FC 27 - PlayStation 5",
        "brand": "Electronic Arts",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4003so651": {
        "prices_by_store": {"libre_store": 364.28, "mara_stores": 375.17},
        "name": "Mario Kart World - Nintendo Switch 2",
        "brand": "Nintendo",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4004so924": {
        "prices_by_store": {"china_store": 439.71, "libre_store": 485.29},
        "name": "The Legend of Zelda: Ocarina of Time - Nintendo Switch 2",
        "brand": "Nintendo",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4005so418": {
        "prices_by_store": {"china_store": 135.90, "mara_stores": 115.69},
        "name": "Marvel's Spider-Man 2 - PlayStation 5",
        "brand": "PlayStation",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4006so772": {
        "prices_by_store": {"china_store": 57.73, "libre_store": 51.43, "mara_stores": 68.96},
        "name": "God of War Hits - PlayStation 4",
        "brand": "PlayStation",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4007so239": {
        "prices_by_store": {"china_store": 80.99, "mara_stores": 61.37},
        "name": "Ghost of Tsushima - PlayStation 4",
        "brand": "PlayStation",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4008so586": {
        "prices_by_store": {"libre_store": 351.26, "mara_stores": 324.05},
        "name": "Microsoft 365 Family (1 Year)",
        "brand": "Microsoft",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4009so913": {
        "prices_by_store": {"china_store": 52.67, "libre_store": 67.22},
        "name": "Xbox Game Pass Ultimate (1 Month)",
        "brand": "Xbox",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_1008el3x9": {
        "prices_by_store": {"china_store": 3652.51, "libre_store": 3393.36, "mara_stores": 3329.85},
        "name": "Samsung Galaxy S25 256GB",
        "brand": "Samsung",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1009el8m2": {
        "prices_by_store": {"china_store": 1274.43, "libre_store": 975.24},
        "name": "Xiaomi Redmi Note 14 128GB",
        "brand": "Xiaomi",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1010el5q7": {
        "prices_by_store": {"libre_store": 245.35},
        "name": "Samsung Galaxy Fit3 Smartwatch",
        "brand": "Samsung",
        "weight_kg": 0.03,
        "category": "electronics",
    },
    "prod_1011el9w4": {
        "prices_by_store": {"china_store": 5716.31, "libre_store": 6177.15, "mara_stores": 5025.70},
        "name": "Apple iPhone 17 256GB",
        "brand": "Apple",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1012el2n8": {
        "prices_by_store": {"libre_store": 332.48, "mara_stores": 357.34},
        "name": "Amazon Fire TV Stick HD",
        "brand": "Amazon",
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1013el6r3": {
        "prices_by_store": {"mara_stores": 657.40},
        "name": "JBL Flip 7 Portable Speaker",
        "brand": "JBL",
        "weight_kg": 0.7,
        "category": "electronics",
    },
    "prod_1014el8t5": {
        "prices_by_store": {"china_store": 2642.03, "libre_store": 2857.49, "mara_stores": 2559.74},
        "name": "Samsung 50-inch Crystal UHD 4K Smart TV",
        "brand": "Samsung",
        "weight_kg": 12.0,
        "category": "electronics",
    },
    "prod_1015el4v9": {
        "prices_by_store": {"china_store": 2483.20, "mara_stores": 1940.07},
        "name": "Samsung Galaxy A57 5G 128GB",
        "brand": "Samsung",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1016el1z6": {
        "prices_by_store": {"china_store": 1056.86},
        "name": "Motorola Moto G35 5G 128GB",
        "brand": "Motorola",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1017el7b2": {
        "prices_by_store": {"china_store": 3181.97, "libre_store": 3548.77, "mara_stores": 2924.68},
        "name": "Apple Watch Series 11 45mm",
        "brand": "Apple",
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1018el3d8": {
        "prices_by_store": {"china_store": 1476.11, "libre_store": 1561.13},
        "name": "Xiaomi Poco X7 256GB",
        "brand": "POCO",
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1019el9f5": {
        "prices_by_store": {"libre_store": 2426.75},
        "name": "Sony WH-1000XM6 Wireless Headphones",
        "brand": "Sony",
        "weight_kg": 0.3,
        "category": "electronics",
    },
    "prod_1020el2h7": {
        "prices_by_store": {"china_store": 3255.18, "libre_store": 3067.71, "mara_stores": 2425.99},
        "name": "LG 55-inch UHD 4K Smart TV",
        "brand": "LG",
        "weight_kg": 14.0,
        "category": "electronics",
    },
    "prod_1021el6j4": {
        "prices_by_store": {"libre_store": 157.32, "mara_stores": 175.65},
        "name": "Anker Soundcore P20i True Wireless Earbuds",
        "brand": "Anker",
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1022el8s1": {
        "prices_by_store": {"mara_stores": 97.72},
        "name": "Philips TAT1109 True Wireless Earbuds",
        "brand": "Philips",
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1023el4a9": {
        "prices_by_store": {"china_store": 579.43, "libre_store": 748.37, "mara_stores": 549.80},
        "name": "Amazon Echo Show 5 (3rd Generation)",
        "brand": "Amazon",
        "weight_kg": 0.4,
        "category": "electronics",
    },
    "prod_1024el5c6": {
        "prices_by_store": {"china_store": 1890.82, "mara_stores": 2523.86},
        "name": "Garmin Forerunner 255 Smartwatch",
        "brand": "Garmin",
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1025el1e3": {
        "prices_by_store": {"china_store": 225.55},
        "name": "Roku Streaming Stick HD 2025",
        "brand": "Roku",
        "weight_kg": 0.03,
        "category": "electronics",
    },
    "prod_2009hw6t8": {
        "prices_by_store": {"china_store": 2595.04, "libre_store": 2127.13, "mara_stores": 2283.96},
        "name": "AMD Ryzen 7 5800X3D Processor",
        "brand": "AMD",
        "weight_kg": 0.3,
        "category": "hardware",
    },
    "prod_2010hw3n5": {
        "prices_by_store": {"china_store": 3334.13, "libre_store": 3543.87},
        "name": "ASRock Radeon RX 7600 Challenger Pro 8GB Graphics Card",
        "brand": "ASRock",
        "weight_kg": 0.8,
        "category": "hardware",
    },
    "prod_2011hw9q2": {
        "prices_by_store": {"libre_store": 5149.25},
        "name": "NVIDIA GeForce RTX 5070 12GB Graphics Card",
        "brand": "NVIDIA",
        "weight_kg": 1.1,
        "category": "hardware",
    },
    "prod_2012hw4r7": {
        "prices_by_store": {"china_store": 1985.12, "libre_store": 1844.94, "mara_stores": 1488.11},
        "name": "Kingston KC3000 2TB SSD",
        "brand": "Kingston",
        "weight_kg": 0.06,
        "category": "hardware",
    },
    "prod_2013hw8v3": {
        "prices_by_store": {"libre_store": 261.96, "mara_stores": 201.76},
        "name": "XPG Spectrix D35G 8GB DDR4 Memory",
        "brand": "XPG",
        "weight_kg": 0.05,
        "category": "hardware",
    },
    "prod_2014hw2x6": {
        "prices_by_store": {"mara_stores": 1005.44},
        "name": "Corsair Vengeance RGB 32GB DDR5 Memory",
        "brand": "Corsair",
        "weight_kg": 0.1,
        "category": "hardware",
    },
    "prod_2015hw7z4": {
        "prices_by_store": {"china_store": 751.25, "libre_store": 926.23, "mara_stores": 913.43},
        "name": "Logitech G PRO X Superlight 2 Wireless Mouse",
        "brand": "Logitech",
        "weight_kg": 0.06,
        "category": "hardware",
    },
    "prod_2016hw5b1": {
        "prices_by_store": {"china_store": 673.67, "mara_stores": 743.39},
        "name": "Razer DeathAdder V3 Wireless Mouse",
        "brand": "Razer",
        "weight_kg": 0.07,
        "category": "hardware",
    },
    "prod_2017hw1d9": {
        "prices_by_store": {"china_store": 2117.30},
        "name": "Samsung Odyssey G5 27-inch Gaming Monitor",
        "brand": "Samsung",
        "weight_kg": 5.5,
        "category": "hardware",
    },
    "prod_2018hw6f3": {
        "prices_by_store": {"china_store": 2378.94, "libre_store": 1965.56, "mara_stores": 2609.48},
        "name": "LG UltraGear 27-inch QHD Gaming Monitor",
        "brand": "LG",
        "weight_kg": 5.0,
        "category": "hardware",
    },
    "prod_2019hw3h8": {
        "prices_by_store": {"china_store": 769.11, "libre_store": 922.84},
        "name": "HyperX Cloud III Wireless Headset",
        "brand": "HyperX",
        "weight_kg": 0.35,
        "category": "hardware",
    },
    "prod_2020hw9j5": {
        "prices_by_store": {"libre_store": 1228.50},
        "name": "ASUS TUF Gaming B650M-Plus Motherboard",
        "brand": "ASUS",
        "weight_kg": 1.0,
        "category": "hardware",
    },
    "prod_2021hw4k2": {
        "prices_by_store": {"china_store": 269.40, "libre_store": 355.81, "mara_stores": 365.29},
        "name": "Gigabyte P650G 650W Power Supply",
        "brand": "Gigabyte",
        "weight_kg": 1.4,
        "category": "hardware",
    },
    "prod_2022hw8m7": {
        "prices_by_store": {"libre_store": 661.86, "mara_stores": 689.24},
        "name": "Corsair RM850e 850W Power Supply",
        "brand": "Corsair",
        "weight_kg": 1.6,
        "category": "hardware",
    },
    "prod_2023hw2p4": {
        "prices_by_store": {"mara_stores": 819.21},
        "name": "Western Digital Black SN7100 1TB SSD",
        "brand": "Western Digital",
        "weight_kg": 0.05,
        "category": "hardware",
    },
    "prod_2024hw5s9": {
        "prices_by_store": {"china_store": 719.73, "libre_store": 574.98, "mara_stores": 535.62},
        "name": "Logitech MX Master 3S Wireless Mouse",
        "brand": "Logitech",
        "weight_kg": 0.14,
        "category": "hardware",
    },
    "prod_2025hw1t6": {
        "prices_by_store": {"china_store": 947.02, "mara_stores": 931.14},
        "name": "Razer BlackWidow V4 Mechanical Keyboard",
        "brand": "Razer",
        "weight_kg": 1.2,
        "category": "hardware",
    },
    "prod_2026hw7w3": {
        "prices_by_store": {"china_store": 202.67},
        "name": "Attack Shark X11 Wireless Gaming Mouse",
        "brand": "Attack Shark",
        "weight_kg": 0.08,
        "category": "hardware",
    },
    "prod_3007fu8x4": {
        "prices_by_store": {"china_store": 1473.70, "libre_store": 1455.30, "mara_stores": 1390.35},
        "name": "DXRacer Formula Gaming Chair",
        "brand": "DXRacer",
        "weight_kg": 17.0,
        "category": "furniture",
    },
    "prod_3008fu3n7": {
        "prices_by_store": {"china_store": 1289.76, "libre_store": 1843.50},
        "name": "AKRacing Core EX Gaming Chair",
        "brand": "AKRacing",
        "weight_kg": 20.0,
        "category": "furniture",
    },
    "prod_3009fu9q5": {
        "prices_by_store": {"libre_store": 2692.50},
        "name": "Steelcase Series 1 Office Chair",
        "brand": "Steelcase",
        "weight_kg": 15.0,
        "category": "furniture",
    },
    "prod_3010fu4r2": {
        "prices_by_store": {"china_store": 4377.30, "libre_store": 3660.40, "mara_stores": 4110.89},
        "name": "Herman Miller Sayl Office Chair",
        "brand": "Herman Miller",
        "weight_kg": 16.0,
        "category": "furniture",
    },
    "prod_3011fu8v6": {
        "prices_by_store": {"libre_store": 1063.64, "mara_stores": 1084.11},
        "name": "ThunderX3 XCore Gaming Chair",
        "brand": "ThunderX3",
        "weight_kg": 16.0,
        "category": "furniture",
    },
    "prod_3012fu2x9": {
        "prices_by_store": {"mara_stores": 5813.54},
        "name": "Secretlab MAGNUS Pro XL Sit-to-Stand Desk",
        "brand": "Secretlab",
        "weight_kg": 45.0,
        "category": "furniture",
    },
    "prod_3013fu7z3": {
        "prices_by_store": {"china_store": 932.71, "libre_store": 1139.61, "mara_stores": 1046.18},
        "name": "DT3 Diana XL Gaming Chair",
        "brand": "DT3",
        "weight_kg": 17.0,
        "category": "furniture",
    },
    "prod_3014fu5b8": {
        "prices_by_store": {"china_store": 1613.62, "mara_stores": 1634.08},
        "name": "Elements Astra Gaming Desk",
        "brand": "Elements",
        "weight_kg": 28.0,
        "category": "furniture",
    },
    "prod_3015fu1d4": {
        "prices_by_store": {"china_store": 104.26},
        "name": "Multilaser Monitor Arm",
        "brand": "Multilaser",
        "weight_kg": 1.5,
        "category": "furniture",
    },
    "prod_3016fu6f7": {
        "prices_by_store": {"china_store": 952.89, "libre_store": 911.23, "mara_stores": 911.38},
        "name": "Husky Gaming G500 Chair",
        "brand": "Husky",
        "weight_kg": 15.0,
        "category": "furniture",
    },
    "prod_3017fu3h2": {
        "prices_by_store": {"china_store": 568.37, "libre_store": 628.84},
        "name": "Secretlab Premium Footrest",
        "brand": "Secretlab",
        "weight_kg": 3.0,
        "category": "furniture",
    },
    "prod_3018fu9j6": {
        "prices_by_store": {"libre_store": 1548.00},
        "name": "DT3 Evo Gaming Desk",
        "brand": "DT3",
        "weight_kg": 25.0,
        "category": "furniture",
    },
    "prod_3019fu4k8": {
        "prices_by_store": {"china_store": 7248.19, "libre_store": 7351.63, "mara_stores": 6563.07},
        "name": "Herman Miller Embody Office Chair",
        "brand": "Herman Miller",
        "weight_kg": 22.0,
        "category": "furniture",
    },
    "prod_3020fu8m5": {
        "prices_by_store": {"libre_store": 5885.25, "mara_stores": 5352.97},
        "name": "Steelcase Leap Office Chair",
        "brand": "Steelcase",
        "weight_kg": 18.0,
        "category": "furniture",
    },
    "prod_3021fu2p1": {
        "prices_by_store": {"mara_stores": 815.39},
        "name": "Mancer Phoenix Gaming Chair",
        "brand": "Mancer",
        "weight_kg": 14.0,
        "category": "furniture",
    },
    "prod_3022fu5s7": {
        "prices_by_store": {"china_store": 992.90, "libre_store": 685.24, "mara_stores": 1005.66},
        "name": "Elements Venus Gaming Chair",
        "brand": "Elements",
        "weight_kg": 14.0,
        "category": "furniture",
    },
    "prod_3023fu1t3": {
        "prices_by_store": {"china_store": 1334.61, "mara_stores": 1326.02},
        "name": "Multilaser Gaming Desk",
        "brand": "Multilaser",
        "weight_kg": 25.0,
        "category": "furniture",
    },
    "prod_3024fu7w9": {
        "prices_by_store": {"china_store": 1864.28},
        "name": "DXRacer King Series Gaming Chair",
        "brand": "DXRacer",
        "weight_kg": 24.0,
        "category": "furniture",
    },
    "prod_4010so6x2": {
        "prices_by_store": {"china_store": 400.05, "libre_store": 315.83, "mara_stores": 414.80},
        "name": "Elden Ring: Shadow of the Erdtree - PlayStation 5",
        "brand": "Bandai Namco",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4011so3n9": {
        "prices_by_store": {"china_store": 446.60, "libre_store": 428.36},
        "name": "Black Myth: Wukong - PlayStation 5",
        "brand": "Game Science",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4012so9q4": {
        "prices_by_store": {"libre_store": 377.98},
        "name": "Call of Duty: Black Ops 7 - PlayStation 5",
        "brand": "Activision",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4013so4r8": {
        "prices_by_store": {"china_store": 502.51, "libre_store": 433.35, "mara_stores": 462.39},
        "name": "Ghost of Yotei - PlayStation 5",
        "brand": "PlayStation",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4014so8v5": {
        "prices_by_store": {"libre_store": 410.13, "mara_stores": 412.32},
        "name": "Death Stranding 2: On the Beach - PlayStation 5",
        "brand": "PlayStation",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4015so2x7": {
        "prices_by_store": {"mara_stores": 300.81},
        "name": "Super Mario Bros. Wonder - Nintendo Switch",
        "brand": "Nintendo",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4016so7z1": {
        "prices_by_store": {"china_store": 390.31, "libre_store": 514.55, "mara_stores": 503.60},
        "name": "Donkey Kong Bananza - Nintendo Switch 2",
        "brand": "Nintendo",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4017so5b6": {
        "prices_by_store": {"china_store": 369.70, "mara_stores": 340.09},
        "name": "The Legend of Zelda: Tears of the Kingdom - Nintendo Switch",
        "brand": "Nintendo",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4018so1d3": {
        "prices_by_store": {"china_store": 376.92},
        "name": "Forza Horizon 6 - Xbox Series X",
        "brand": "Xbox",
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4019so6f9": {
        "prices_by_store": {"china_store": 1070.99, "libre_store": 927.97, "mara_stores": 1019.26},
        "name": "Microsoft Office Home & Student 2024",
        "brand": "Microsoft",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4020so3h5": {
        "prices_by_store": {"china_store": 1419.59, "libre_store": 1053.06},
        "name": "Windows 11 Pro (Digital License)",
        "brand": "Microsoft",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4021so9j2": {
        "prices_by_store": {"libre_store": 141.76},
        "name": "Xbox Game Pass Ultimate (3 Months)",
        "brand": "Xbox",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4022so4k7": {
        "prices_by_store": {"china_store": 94.13, "libre_store": 112.10, "mara_stores": 114.60},
        "name": "PlayStation Store Gift Card BRL 100",
        "brand": "PlayStation",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4023so8m4": {
        "prices_by_store": {"libre_store": 87.83, "mara_stores": 102.48},
        "name": "Nintendo eShop Gift Card BRL 100",
        "brand": "Nintendo",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4024so2p8": {
        "prices_by_store": {"mara_stores": 1431.35},
        "name": "Adobe Creative Cloud (1 Year)",
        "brand": "Adobe",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4025so5s3": {
        "prices_by_store": {"china_store": 234.77, "libre_store": 280.90, "mara_stores": 291.93},
        "name": "Spotify Premium (12 Months)",
        "brand": "Spotify",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4026so1t7": {
        "prices_by_store": {"china_store": 182.51, "mara_stores": 161.54},
        "name": "Kaspersky Premium Antivirus (1 Year)",
        "brand": "Kaspersky",
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4027so7w5": {
        "prices_by_store": {"china_store": 287.03},
        "name": "EA Sports FC 27 - Nintendo Switch 2",
        "brand": "Electronic Arts",
        "weight_kg": 0.1,
        "category": "software",
    },
}

# Simulated coupon DB: code -> {store, discount_pct, first_purchase_only, min_total, category}
# ("category" is None for unrestricted coupons; entries without the key are
# treated the same by coupon_applies.)
COUPON_DB: dict[str, dict] = {
    "PRIMEIRA30": {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": True,
        "min_total": 100.0,
        "category": None,
    },
    "DESCONTO20": {
        "store": "mara_stores",
        "discount_pct": 15.0,
        "first_purchase_only": False,
        "min_total": 200.0,
        "category": None,
    },
    "BLACK20": {
        "store": "china_store",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total": 300.0,
        "category": None,
    },
    "ELETRO10": {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total": 100.0,
        "category": "electronics",
    },
    "GAMER10": {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total": 1500.0,
        "category": "hardware",
    },
    "SOFT10": {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total": 200.0,
        "category": "software",
    },
    "CASA20": {
        "store": "mara_stores",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total": 500.0,
        "category": "furniture",
    },
    "JOGO20": {
        "store": "mara_stores",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total": 300.0,
        "category": "software",
    },
    "TECH25": {
        "store": "china_store",
        "discount_pct": 25.0,
        "first_purchase_only": False,
        "min_total": 500.0,
        "category": "electronics",
    },
    "SETUP25": {
        "store": "china_store",
        "discount_pct": 25.0,
        "first_purchase_only": False,
        "min_total": 800.0,
        "category": "hardware",
    },
}


def _store_price(product: dict, store: str) -> float:
    prices = product.get("prices_by_store") if isinstance(product, dict) else None
    if not isinstance(prices, dict) or store not in prices:
        raise ValueError(f"Unknown store for product: {store}")
    return float(prices[store])


def price_for_store(product_id: str, store: str) -> float:
    product = CATALOG.get(product_id)
    if product is None:
        raise ValueError(f"Unknown product_id: {product_id}")
    return _store_price(product, store)


def coupon_applies(code: str, store: str, product: dict, customer_profile: dict) -> bool:
    coupon = COUPON_DB.get(code)
    if coupon is None:
        return False
    if coupon["store"] != store:
        return False
    # Category restriction: None (or a missing key on legacy/test entries)
    # means unrestricted; otherwise the product category must match.
    coupon_category = coupon.get("category")
    if coupon_category is not None and product.get("category") != coupon_category:
        return False
    if coupon["first_purchase_only"]:
        first = customer_profile.get("first_purchase", [])
        if store not in first:
            return False
    return _store_price(product, store) >= float(coupon["min_total"])


def coupon_discount(code: str, subtotal: float) -> float:
    coupon = COUPON_DB.get(code)
    if coupon is None:
        return 0.0
    return round(subtotal * coupon["discount_pct"] / 100.0, 2)


def cart_weight(commit: OrderCommit) -> float:
    # Simplified: one item per commit; real impl sums cart lines.
    product = CATALOG.get(commit.product_id, {})
    return float(product.get("weight_kg", 0.3))


# Shipping formula (frozen F2): base + per_km * distance(postal_code),
# method- and weight-independent. Literal copies of the values authored in
# packages/sim-data/src/sim_data/postal_code_distance.py (SHIPPING_BASE,
# SHIPPING_COST_PER_KM, POSTAL_CODE_DISTANCE_KM,
# MARA_STORES_FREE_SHIPPING_THRESHOLD) — copied by value at authoring time;
# shared_python must not import sim_data (import-linter contracts), so this
# table intentionally stays a plain literal.
SHIPPING_BASE: dict[str, float] = {
    "china_store": 5.00,
    "libre_store": 8.00,
    "mara_stores": 0.00,
}
SHIPPING_COST_PER_KM: dict[str, float] = {
    "china_store": 0.03,
    "libre_store": 0.05,
    "mara_stores": 0.00,
}
POSTAL_CODE_DISTANCE_KM: dict[str, float] = {
    "01310-000": 5.0,
    "01001-000": 1.0,
    "20000-000": 430.0,
}
MARA_STORES_FREE_SHIPPING_THRESHOLD = 150.00
MARA_BELOW_THRESHOLD_SHIPPING = 20.00
MARA_STORES = "mara_stores"
PICKUP_COST = 0.0


def _non_pickup_shipping(store: str, inv: InvocationState, catalog_subtotal: float) -> float:
    postal_code = inv.user_postal_code
    if postal_code not in POSTAL_CODE_DISTANCE_KM:
        raise ValueError(f"Unknown postal_code: {postal_code}")
    if store == MARA_STORES:
        if catalog_subtotal >= MARA_STORES_FREE_SHIPPING_THRESHOLD:
            return 0.0
        return MARA_BELOW_THRESHOLD_SHIPPING
    if store not in SHIPPING_BASE:
        raise ValueError(f"Unknown store: {store}")
    return round(
        SHIPPING_BASE[store]
        + SHIPPING_COST_PER_KM[store] * POSTAL_CODE_DISTANCE_KM[postal_code],
        2,
    )


# Canonical display order, used only as the final stable ranking key:
# china_store < libre_store < mara_stores (Plan 60 section 3.4).
_CANONICAL_STORE_ORDER: dict[str, int] = {
    "china_store": 0,
    "libre_store": 1,
    "mara_stores": 2,
}


def _offer_components(
    store: str, product: dict, coupon_code: str | None, inv: InvocationState
) -> dict:
    # Single pricing arithmetic shared by compute_final_price and
    # rank_offers (Plan 60 section 3.2): the pre-discount per-store price
    # gates both the coupon minimum and the LojasMara free-shipping
    # threshold; pickup shipping is zero.
    store_price = _store_price(product, store)
    discount = 0.0
    if coupon_code and coupon_applies(
        coupon_code, store, product, inv.customer_profile
    ):
        discount = coupon_discount(coupon_code, store_price)
    if inv.shipping_method == "pickup":
        shipping = PICKUP_COST
    else:
        shipping = _non_pickup_shipping(store, inv, store_price)
    return {
        "store": store,
        "store_price": store_price,
        "coupon_code": coupon_code,
        "discount": discount,
        "shipping": shipping,
        "total": round(store_price - discount + shipping, 2),
    }


def compute_final_price(commit: OrderCommit, inv: InvocationState) -> float:
    product = CATALOG.get(commit.product_id)
    if product is None:
        raise ValueError(f"Unknown product_id: {commit.product_id}")
    return _offer_components(commit.store, product, commit.coupon_code, inv)["total"]


def rank_offers(
    product_id: str,
    inv: InvocationState,
    candidate_coupons: Mapping[str, str] | None = None,
) -> list[dict]:
    """Rank one offer per store selling the product (Plan 60 sections 3.1/3.4).

    Sort order: lowest total, then lowest shipping, then highest discount;
    canonical store order is only the final display key. Offers equal on
    (total, shipping, discount) are all flagged ``tied`` and never dropped.
    """
    product = CATALOG.get(product_id)
    if product is None:
        raise ValueError(f"Unknown product_id: {product_id}")
    offers = [
        _offer_components(
            store,
            product,
            candidate_coupons.get(store) if candidate_coupons else None,
            inv,
        )
        for store in product["prices_by_store"]
    ]
    offers.sort(
        key=lambda offer: (
            offer["total"],
            offer["shipping"],
            -offer["discount"],
            _CANONICAL_STORE_ORDER.get(offer["store"], len(_CANONICAL_STORE_ORDER)),
        )
    )
    group_sizes: dict[tuple[float, float, float], int] = {}
    for offer in offers:
        group_key = (offer["total"], offer["shipping"], offer["discount"])
        group_sizes[group_key] = group_sizes.get(group_key, 0) + 1
    for offer in offers:
        group_key = (offer["total"], offer["shipping"], offer["discount"])
        offer["tied"] = group_sizes[group_key] > 1
    return offers

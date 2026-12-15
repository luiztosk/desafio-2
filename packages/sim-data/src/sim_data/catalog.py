import hashlib
import re

from .price_derivation import derive_price_brl

CATALOG: dict[str, dict] = {
    "prod_1001el482": {
        "name": "Sony PlayStation 5 Slim Digital 825GB",
        "brand": "Sony",
        "prices_by_store": {"china_store": 4876.85, "libre_store": 4444.74, "mara_stores": 4037.71},
        "weight_kg": 3.9,
        "category": "electronics",
    },
    "prod_1002el917": {
        "name": "Nintendo Switch 2 256GB",
        "brand": "Nintendo",
        "prices_by_store": {"libre_store": 4648.94, "mara_stores": 4527.25},
        "weight_kg": 0.6,
        "category": "electronics",
    },
    "prod_1003el263": {
        "name": "Samsung Galaxy A17 128GB",
        "brand": "Samsung",
        "prices_by_store": {"china_store": 952.15, "libre_store": 857.43, "mara_stores": 1066.80},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1004el730": {
        "name": "Apple iPhone 16e 128GB",
        "brand": "Apple",
        "prices_by_store": {"libre_store": 2839.63},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1005el158": {
        "name": "JBL Tune 530BT Wireless Headphones",
        "brand": "JBL",
        "prices_by_store": {"china_store": 196.12, "libre_store": 168.99, "mara_stores": 178.97},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1006el624": {
        "name": "Amazon Echo Dot (5th Generation)",
        "brand": "Amazon",
        "prices_by_store": {"china_store": 452.12, "libre_store": 417.35},
        "weight_kg": 0.3,
        "category": "electronics",
    },
    "prod_1007el395": {
        "name": "Samsung 32-inch LED Smart TV",
        "brand": "Samsung",
        "prices_by_store": {"mara_stores": 1163.70},
        "weight_kg": 3.8,
        "category": "electronics",
    },
    "prod_2001hw847": {
        "name": "NVIDIA GeForce RTX 5060 Ti 16GB Graphics Card",
        "brand": "NVIDIA",
        "prices_by_store": {"libre_store": 6646.26, "mara_stores": 6636.08},
        "weight_kg": 1.2,
        "category": "hardware",
    },
    "prod_2002hw519": {
        "name": "AMD Ryzen 5 5500 Processor",
        "brand": "AMD",
        "prices_by_store": {"china_store": 716.78},
        "weight_kg": 0.3,
        "category": "hardware",
    },
    "prod_2003hw286": {
        "name": "Kingston NV3 1TB SSD",
        "brand": "Kingston",
        "prices_by_store": {"china_store": 1198.29, "libre_store": 806.89, "mara_stores": 834.81},
        "weight_kg": 0.05,
        "category": "hardware",
    },
    "prod_2004hw661": {
        "name": "Kingston FURY Beast 16GB DDR5 Memory",
        "brand": "Kingston",
        "prices_by_store": {"china_store": 496.34},
        "weight_kg": 0.05,
        "category": "hardware",
    },
    "prod_2005hw904": {
        "name": "Logitech M170 Wireless Mouse",
        "brand": "Logitech",
        "prices_by_store": {"china_store": 57.44, "libre_store": 49.65, "mara_stores": 42.79},
        "weight_kg": 0.09,
        "category": "hardware",
    },
    "prod_2006hw377": {
        "name": "Redragon Cobra Chroma RGB Gaming Mouse",
        "brand": "Redragon",
        "prices_by_store": {"china_store": 81.52, "mara_stores": 87.87},
        "weight_kg": 0.12,
        "category": "hardware",
    },
    "prod_2007hw728": {
        "name": "AOC AGON G50 24-inch Gaming Monitor",
        "brand": "AOC",
        "prices_by_store": {"mara_stores": 708.71},
        "weight_kg": 3.5,
        "category": "hardware",
    },
    "prod_2008hw143": {
        "name": "Havit Fuxi H3 Wireless Gaming Headset",
        "brand": "Havit",
        "prices_by_store": {"china_store": 187.26, "libre_store": 170.05, "mara_stores": 149.65},
        "weight_kg": 0.3,
        "category": "hardware",
    },
    "prod_3001fu562": {
        "name": "Secretlab TITAN Evo Gaming Chair",
        "brand": "Secretlab",
        "prices_by_store": {"libre_store": 3151.67},
        "weight_kg": 28.0,
        "category": "furniture",
    },
    "prod_3002fu918": {
        "name": "ThunderX3 TC5 Gaming Chair",
        "brand": "ThunderX3",
        "prices_by_store": {"china_store": 1428.47, "libre_store": 964.05, "mara_stores": 1027.62},
        "weight_kg": 17.0,
        "category": "furniture",
    },
    "prod_3003fu274": {
        "name": "DT3 Diana Gaming Chair",
        "brand": "DT3",
        "prices_by_store": {"libre_store": 959.26, "mara_stores": 1034.08},
        "weight_kg": 15.0,
        "category": "furniture",
    },
    "prod_3004fu689": {
        "name": "Herman Miller Aeron Office Chair",
        "brand": "Herman Miller",
        "prices_by_store": {"libre_store": 6893.83},
        "weight_kg": 18.0,
        "category": "furniture",
    },
    "prod_3005fu831": {
        "name": "Secretlab MAGNUS Pro Desk",
        "brand": "Secretlab",
        "prices_by_store": {"mara_stores": 4005.88},
        "weight_kg": 35.0,
        "category": "furniture",
    },
    "prod_3006fu257": {
        "name": "ELG F80N Monitor Arm",
        "brand": "ELG",
        "prices_by_store": {"china_store": 145.66, "libre_store": 166.74, "mara_stores": 170.31},
        "weight_kg": 1.8,
        "category": "furniture",
    },
    "prod_4001so745": {
        "name": "Grand Theft Auto VI - PlayStation 5",
        "brand": "Rockstar Games",
        "prices_by_store": {"china_store": 397.65, "libre_store": 383.83, "mara_stores": 507.17},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4002so386": {
        "name": "EA Sports FC 27 - PlayStation 5",
        "brand": "Electronic Arts",
        "prices_by_store": {"libre_store": 261.81, "mara_stores": 382.71},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4003so651": {
        "name": "Mario Kart World - Nintendo Switch 2",
        "brand": "Nintendo",
        "prices_by_store": {"libre_store": 364.28, "mara_stores": 375.17},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4004so924": {
        "name": "The Legend of Zelda: Ocarina of Time - Nintendo Switch 2",
        "brand": "Nintendo",
        "prices_by_store": {"china_store": 439.71, "libre_store": 485.29},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4005so418": {
        "name": "Marvel's Spider-Man 2 - PlayStation 5",
        "brand": "PlayStation",
        "prices_by_store": {"china_store": 135.90, "mara_stores": 115.69},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4006so772": {
        "name": "God of War Hits - PlayStation 4",
        "brand": "PlayStation",
        "prices_by_store": {"china_store": 57.73, "libre_store": 51.43, "mara_stores": 68.96},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4007so239": {
        "name": "Ghost of Tsushima - PlayStation 4",
        "brand": "PlayStation",
        "prices_by_store": {"china_store": 80.99, "mara_stores": 61.37},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4008so586": {
        "name": "Microsoft 365 Family (1 Year)",
        "brand": "Microsoft",
        "prices_by_store": {"libre_store": 351.26, "mara_stores": 324.05},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4009so913": {
        "name": "Xbox Game Pass Ultimate (1 Month)",
        "brand": "Xbox",
        "prices_by_store": {"china_store": 52.67, "libre_store": 67.22},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_1008el3x9": {
        "name": "Samsung Galaxy S25 256GB",
        "brand": "Samsung",
        "prices_by_store": {"china_store": 3652.51, "libre_store": 3393.36, "mara_stores": 3329.85},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1009el8m2": {
        "name": "Xiaomi Redmi Note 14 128GB",
        "brand": "Xiaomi",
        "prices_by_store": {"china_store": 1274.43, "libre_store": 975.24},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1010el5q7": {
        "name": "Samsung Galaxy Fit3 Smartwatch",
        "brand": "Samsung",
        "prices_by_store": {"libre_store": 245.35},
        "weight_kg": 0.03,
        "category": "electronics",
    },
    "prod_1011el9w4": {
        "name": "Apple iPhone 17 256GB",
        "brand": "Apple",
        "prices_by_store": {"china_store": 5716.31, "libre_store": 6177.15, "mara_stores": 5025.70},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1012el2n8": {
        "name": "Amazon Fire TV Stick HD",
        "brand": "Amazon",
        "prices_by_store": {"libre_store": 332.48, "mara_stores": 357.34},
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1013el6r3": {
        "name": "JBL Flip 7 Portable Speaker",
        "brand": "JBL",
        "prices_by_store": {"mara_stores": 657.40},
        "weight_kg": 0.7,
        "category": "electronics",
    },
    "prod_1014el8t5": {
        "name": "Samsung 50-inch Crystal UHD 4K Smart TV",
        "brand": "Samsung",
        "prices_by_store": {"china_store": 2642.03, "libre_store": 2857.49, "mara_stores": 2559.74},
        "weight_kg": 12.0,
        "category": "electronics",
    },
    "prod_1015el4v9": {
        "name": "Samsung Galaxy A57 5G 128GB",
        "brand": "Samsung",
        "prices_by_store": {"china_store": 2483.20, "mara_stores": 1940.07},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1016el1z6": {
        "name": "Motorola Moto G35 5G 128GB",
        "brand": "Motorola",
        "prices_by_store": {"china_store": 1056.86},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1017el7b2": {
        "name": "Apple Watch Series 11 45mm",
        "brand": "Apple",
        "prices_by_store": {"china_store": 3181.97, "libre_store": 3548.77, "mara_stores": 2924.68},
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1018el3d8": {
        "name": "Xiaomi Poco X7 256GB",
        "brand": "POCO",
        "prices_by_store": {"china_store": 1476.11, "libre_store": 1561.13},
        "weight_kg": 0.2,
        "category": "electronics",
    },
    "prod_1019el9f5": {
        "name": "Sony WH-1000XM6 Wireless Headphones",
        "brand": "Sony",
        "prices_by_store": {"libre_store": 2426.75},
        "weight_kg": 0.3,
        "category": "electronics",
    },
    "prod_1020el2h7": {
        "name": "LG 55-inch UHD 4K Smart TV",
        "brand": "LG",
        "prices_by_store": {"china_store": 3255.18, "libre_store": 3067.71, "mara_stores": 2425.99},
        "weight_kg": 14.0,
        "category": "electronics",
    },
    "prod_1021el6j4": {
        "name": "Anker Soundcore P20i True Wireless Earbuds",
        "brand": "Anker",
        "prices_by_store": {"libre_store": 157.32, "mara_stores": 175.65},
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1022el8s1": {
        "name": "Philips TAT1109 True Wireless Earbuds",
        "brand": "Philips",
        "prices_by_store": {"mara_stores": 97.72},
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1023el4a9": {
        "name": "Amazon Echo Show 5 (3rd Generation)",
        "brand": "Amazon",
        "prices_by_store": {"china_store": 579.43, "libre_store": 748.37, "mara_stores": 549.80},
        "weight_kg": 0.4,
        "category": "electronics",
    },
    "prod_1024el5c6": {
        "name": "Garmin Forerunner 255 Smartwatch",
        "brand": "Garmin",
        "prices_by_store": {"china_store": 1890.82, "mara_stores": 2523.86},
        "weight_kg": 0.05,
        "category": "electronics",
    },
    "prod_1025el1e3": {
        "name": "Roku Streaming Stick HD 2025",
        "brand": "Roku",
        "prices_by_store": {"china_store": 225.55},
        "weight_kg": 0.03,
        "category": "electronics",
    },
    "prod_2009hw6t8": {
        "name": "AMD Ryzen 7 5800X3D Processor",
        "brand": "AMD",
        "prices_by_store": {"china_store": 2595.04, "libre_store": 2127.13, "mara_stores": 2283.96},
        "weight_kg": 0.3,
        "category": "hardware",
    },
    "prod_2010hw3n5": {
        "name": "ASRock Radeon RX 7600 Challenger Pro 8GB Graphics Card",
        "brand": "ASRock",
        "prices_by_store": {"china_store": 3334.13, "libre_store": 3543.87},
        "weight_kg": 0.8,
        "category": "hardware",
    },
    "prod_2011hw9q2": {
        "name": "NVIDIA GeForce RTX 5070 12GB Graphics Card",
        "brand": "NVIDIA",
        "prices_by_store": {"libre_store": 5149.25},
        "weight_kg": 1.1,
        "category": "hardware",
    },
    "prod_2012hw4r7": {
        "name": "Kingston KC3000 2TB SSD",
        "brand": "Kingston",
        "prices_by_store": {"china_store": 1985.12, "libre_store": 1844.94, "mara_stores": 1488.11},
        "weight_kg": 0.06,
        "category": "hardware",
    },
    "prod_2013hw8v3": {
        "name": "XPG Spectrix D35G 8GB DDR4 Memory",
        "brand": "XPG",
        "prices_by_store": {"libre_store": 261.96, "mara_stores": 201.76},
        "weight_kg": 0.05,
        "category": "hardware",
    },
    "prod_2014hw2x6": {
        "name": "Corsair Vengeance RGB 32GB DDR5 Memory",
        "brand": "Corsair",
        "prices_by_store": {"mara_stores": 1005.44},
        "weight_kg": 0.1,
        "category": "hardware",
    },
    "prod_2015hw7z4": {
        "name": "Logitech G PRO X Superlight 2 Wireless Mouse",
        "brand": "Logitech",
        "prices_by_store": {"china_store": 751.25, "libre_store": 926.23, "mara_stores": 913.43},
        "weight_kg": 0.06,
        "category": "hardware",
    },
    "prod_2016hw5b1": {
        "name": "Razer DeathAdder V3 Wireless Mouse",
        "brand": "Razer",
        "prices_by_store": {"china_store": 673.67, "mara_stores": 743.39},
        "weight_kg": 0.07,
        "category": "hardware",
    },
    "prod_2017hw1d9": {
        "name": "Samsung Odyssey G5 27-inch Gaming Monitor",
        "brand": "Samsung",
        "prices_by_store": {"china_store": 2117.30},
        "weight_kg": 5.5,
        "category": "hardware",
    },
    "prod_2018hw6f3": {
        "name": "LG UltraGear 27-inch QHD Gaming Monitor",
        "brand": "LG",
        "prices_by_store": {"china_store": 2378.94, "libre_store": 1965.56, "mara_stores": 2609.48},
        "weight_kg": 5.0,
        "category": "hardware",
    },
    "prod_2019hw3h8": {
        "name": "HyperX Cloud III Wireless Headset",
        "brand": "HyperX",
        "prices_by_store": {"china_store": 769.11, "libre_store": 922.84},
        "weight_kg": 0.35,
        "category": "hardware",
    },
    "prod_2020hw9j5": {
        "name": "ASUS TUF Gaming B650M-Plus Motherboard",
        "brand": "ASUS",
        "prices_by_store": {"libre_store": 1228.50},
        "weight_kg": 1.0,
        "category": "hardware",
    },
    "prod_2021hw4k2": {
        "name": "Gigabyte P650G 650W Power Supply",
        "brand": "Gigabyte",
        "prices_by_store": {"china_store": 269.40, "libre_store": 355.81, "mara_stores": 365.29},
        "weight_kg": 1.4,
        "category": "hardware",
    },
    "prod_2022hw8m7": {
        "name": "Corsair RM850e 850W Power Supply",
        "brand": "Corsair",
        "prices_by_store": {"libre_store": 661.86, "mara_stores": 689.24},
        "weight_kg": 1.6,
        "category": "hardware",
    },
    "prod_2023hw2p4": {
        "name": "Western Digital Black SN7100 1TB SSD",
        "brand": "Western Digital",
        "prices_by_store": {"mara_stores": 819.21},
        "weight_kg": 0.05,
        "category": "hardware",
    },
    "prod_2024hw5s9": {
        "name": "Logitech MX Master 3S Wireless Mouse",
        "brand": "Logitech",
        "prices_by_store": {"china_store": 719.73, "libre_store": 574.98, "mara_stores": 535.62},
        "weight_kg": 0.14,
        "category": "hardware",
    },
    "prod_2025hw1t6": {
        "name": "Razer BlackWidow V4 Mechanical Keyboard",
        "brand": "Razer",
        "prices_by_store": {"china_store": 947.02, "mara_stores": 931.14},
        "weight_kg": 1.2,
        "category": "hardware",
    },
    "prod_2026hw7w3": {
        "name": "Attack Shark X11 Wireless Gaming Mouse",
        "brand": "Attack Shark",
        "prices_by_store": {"china_store": 202.67},
        "weight_kg": 0.08,
        "category": "hardware",
    },
    "prod_3007fu8x4": {
        "name": "DXRacer Formula Gaming Chair",
        "brand": "DXRacer",
        "prices_by_store": {"china_store": 1473.70, "libre_store": 1455.30, "mara_stores": 1390.35},
        "weight_kg": 17.0,
        "category": "furniture",
    },
    "prod_3008fu3n7": {
        "name": "AKRacing Core EX Gaming Chair",
        "brand": "AKRacing",
        "prices_by_store": {"china_store": 1289.76, "libre_store": 1843.50},
        "weight_kg": 20.0,
        "category": "furniture",
    },
    "prod_3009fu9q5": {
        "name": "Steelcase Series 1 Office Chair",
        "brand": "Steelcase",
        "prices_by_store": {"libre_store": 2692.50},
        "weight_kg": 15.0,
        "category": "furniture",
    },
    "prod_3010fu4r2": {
        "name": "Herman Miller Sayl Office Chair",
        "brand": "Herman Miller",
        "prices_by_store": {"china_store": 4377.30, "libre_store": 3660.40, "mara_stores": 4110.89},
        "weight_kg": 16.0,
        "category": "furniture",
    },
    "prod_3011fu8v6": {
        "name": "ThunderX3 XCore Gaming Chair",
        "brand": "ThunderX3",
        "prices_by_store": {"libre_store": 1063.64, "mara_stores": 1084.11},
        "weight_kg": 16.0,
        "category": "furniture",
    },
    "prod_3012fu2x9": {
        "name": "Secretlab MAGNUS Pro XL Sit-to-Stand Desk",
        "brand": "Secretlab",
        "prices_by_store": {"mara_stores": 5813.54},
        "weight_kg": 45.0,
        "category": "furniture",
    },
    "prod_3013fu7z3": {
        "name": "DT3 Diana XL Gaming Chair",
        "brand": "DT3",
        "prices_by_store": {"china_store": 932.71, "libre_store": 1139.61, "mara_stores": 1046.18},
        "weight_kg": 17.0,
        "category": "furniture",
    },
    "prod_3014fu5b8": {
        "name": "Elements Astra Gaming Desk",
        "brand": "Elements",
        "prices_by_store": {"china_store": 1613.62, "mara_stores": 1634.08},
        "weight_kg": 28.0,
        "category": "furniture",
    },
    "prod_3015fu1d4": {
        "name": "Multilaser Monitor Arm",
        "brand": "Multilaser",
        "prices_by_store": {"china_store": 104.26},
        "weight_kg": 1.5,
        "category": "furniture",
    },
    "prod_3016fu6f7": {
        "name": "Husky Gaming G500 Chair",
        "brand": "Husky",
        "prices_by_store": {"china_store": 952.89, "libre_store": 911.23, "mara_stores": 911.38},
        "weight_kg": 15.0,
        "category": "furniture",
    },
    "prod_3017fu3h2": {
        "name": "Secretlab Premium Footrest",
        "brand": "Secretlab",
        "prices_by_store": {"china_store": 568.37, "libre_store": 628.84},
        "weight_kg": 3.0,
        "category": "furniture",
    },
    "prod_3018fu9j6": {
        "name": "DT3 Evo Gaming Desk",
        "brand": "DT3",
        "prices_by_store": {"libre_store": 1548.00},
        "weight_kg": 25.0,
        "category": "furniture",
    },
    "prod_3019fu4k8": {
        "name": "Herman Miller Embody Office Chair",
        "brand": "Herman Miller",
        "prices_by_store": {"china_store": 7248.19, "libre_store": 7351.63, "mara_stores": 6563.07},
        "weight_kg": 22.0,
        "category": "furniture",
    },
    "prod_3020fu8m5": {
        "name": "Steelcase Leap Office Chair",
        "brand": "Steelcase",
        "prices_by_store": {"libre_store": 5885.25, "mara_stores": 5352.97},
        "weight_kg": 18.0,
        "category": "furniture",
    },
    "prod_3021fu2p1": {
        "name": "Mancer Phoenix Gaming Chair",
        "brand": "Mancer",
        "prices_by_store": {"mara_stores": 815.39},
        "weight_kg": 14.0,
        "category": "furniture",
    },
    "prod_3022fu5s7": {
        "name": "Elements Venus Gaming Chair",
        "brand": "Elements",
        "prices_by_store": {"china_store": 992.90, "libre_store": 685.24, "mara_stores": 1005.66},
        "weight_kg": 14.0,
        "category": "furniture",
    },
    "prod_3023fu1t3": {
        "name": "Multilaser Gaming Desk",
        "brand": "Multilaser",
        "prices_by_store": {"china_store": 1334.61, "mara_stores": 1326.02},
        "weight_kg": 25.0,
        "category": "furniture",
    },
    "prod_3024fu7w9": {
        "name": "DXRacer King Series Gaming Chair",
        "brand": "DXRacer",
        "prices_by_store": {"china_store": 1864.28},
        "weight_kg": 24.0,
        "category": "furniture",
    },
    "prod_4010so6x2": {
        "name": "Elden Ring: Shadow of the Erdtree - PlayStation 5",
        "brand": "Bandai Namco",
        "prices_by_store": {"china_store": 400.05, "libre_store": 315.83, "mara_stores": 414.80},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4011so3n9": {
        "name": "Black Myth: Wukong - PlayStation 5",
        "brand": "Game Science",
        "prices_by_store": {"china_store": 446.60, "libre_store": 428.36},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4012so9q4": {
        "name": "Call of Duty: Black Ops 7 - PlayStation 5",
        "brand": "Activision",
        "prices_by_store": {"libre_store": 377.98},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4013so4r8": {
        "name": "Ghost of Yotei - PlayStation 5",
        "brand": "PlayStation",
        "prices_by_store": {"china_store": 502.51, "libre_store": 433.35, "mara_stores": 462.39},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4014so8v5": {
        "name": "Death Stranding 2: On the Beach - PlayStation 5",
        "brand": "PlayStation",
        "prices_by_store": {"libre_store": 410.13, "mara_stores": 412.32},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4015so2x7": {
        "name": "Super Mario Bros. Wonder - Nintendo Switch",
        "brand": "Nintendo",
        "prices_by_store": {"mara_stores": 300.81},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4016so7z1": {
        "name": "Donkey Kong Bananza - Nintendo Switch 2",
        "brand": "Nintendo",
        "prices_by_store": {"china_store": 390.31, "libre_store": 514.55, "mara_stores": 503.60},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4017so5b6": {
        "name": "The Legend of Zelda: Tears of the Kingdom - Nintendo Switch",
        "brand": "Nintendo",
        "prices_by_store": {"china_store": 369.70, "mara_stores": 340.09},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4018so1d3": {
        "name": "Forza Horizon 6 - Xbox Series X",
        "brand": "Xbox",
        "prices_by_store": {"china_store": 376.92},
        "weight_kg": 0.1,
        "category": "software",
    },
    "prod_4019so6f9": {
        "name": "Microsoft Office Home & Student 2024",
        "brand": "Microsoft",
        "prices_by_store": {"china_store": 1070.99, "libre_store": 927.97, "mara_stores": 1019.26},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4020so3h5": {
        "name": "Windows 11 Pro (Digital License)",
        "brand": "Microsoft",
        "prices_by_store": {"china_store": 1419.59, "libre_store": 1053.06},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4021so9j2": {
        "name": "Xbox Game Pass Ultimate (3 Months)",
        "brand": "Xbox",
        "prices_by_store": {"libre_store": 141.76},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4022so4k7": {
        "name": "PlayStation Store Gift Card BRL 100",
        "brand": "PlayStation",
        "prices_by_store": {"china_store": 94.13, "libre_store": 112.10, "mara_stores": 114.60},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4023so8m4": {
        "name": "Nintendo eShop Gift Card BRL 100",
        "brand": "Nintendo",
        "prices_by_store": {"libre_store": 87.83, "mara_stores": 102.48},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4024so2p8": {
        "name": "Adobe Creative Cloud (1 Year)",
        "brand": "Adobe",
        "prices_by_store": {"mara_stores": 1431.35},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4025so5s3": {
        "name": "Spotify Premium (12 Months)",
        "brand": "Spotify",
        "prices_by_store": {"china_store": 234.77, "libre_store": 280.90, "mara_stores": 291.93},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4026so1t7": {
        "name": "Kaspersky Premium Antivirus (1 Year)",
        "brand": "Kaspersky",
        "prices_by_store": {"china_store": 182.51, "mara_stores": 161.54},
        "weight_kg": 0.01,
        "category": "software",
    },
    "prod_4027so7w5": {
        "name": "EA Sports FC 27 - Nintendo Switch 2",
        "brand": "Electronic Arts",
        "prices_by_store": {"china_store": 287.03},
        "weight_kg": 0.1,
        "category": "software",
    },
    "fone-xyz": {
        "name": "Fone XYZ",
        "brand": "XYZ",
        "prices_by_store": {"china_store": 175.14, "libre_store": 182.01, "mara_stores": 216.53},
        "weight_kg": 0.3,
        "category": "electronics",
    },
    "fone-abc": {
        "name": "Fone ABC",
        "brand": "ABC",
        "prices_by_store": {"china_store": 157.20, "libre_store": 175.70, "mara_stores": 125.04},
        "weight_kg": 0.25,
        "category": "electronics",
    },
}

# ---------------------------------------------------------------------------
# Catalog-v2 generated entries (appended after the legacy literal above).
# Compact bucket tables expanded line-major / variant-minor until each
# bucket target; prices derived per store from the line anchor.
# ---------------------------------------------------------------------------
_V2_PHONES_LINES: list[tuple[str, str, int, float]] = [
    ("Samsung Galaxy A07", "Samsung", 899, 0.2),
    ("Samsung Galaxy A27", "Samsung", 1399, 0.2),
    ("Samsung Galaxy S25 FE", "Samsung", 3499, 0.2),
    ("Motorola Moto G55", "Motorola", 1099, 0.2),
    ("Motorola Moto G85", "Motorola", 1599, 0.2),
    ("Xiaomi Redmi 15", "Xiaomi", 999, 0.2),
    ("POCO X8 Pro", "POCO", 1799, 0.2),
    ("Realme C75", "Realme", 849, 0.2),
    ("Infinix Note 50", "Infinix", 1199, 0.2),
    ("Apple iPhone 17e", "Apple", 3799, 0.2),
    ("Asus ROG Phone 9", "Asus", 5499, 0.25),
    ("Samsung Galaxy Z Flip 7", "Samsung", 5999, 0.2),
]
_V2_PHONES_VARIANTS: list[str] = ["128GB", "256GB", "512GB"]

_V2_AUDIO_LINES: list[tuple[str, str, int, float]] = [
    ("JBL Tune 520BT Headset Bluetooth", "JBL", 299, 0.3),
    ("Sony WH-CH520 Headphones Wireless", "Sony", 349, 0.25),
    ("Bose QuietComfort Ultra Headphones", "Bose", 2299, 0.4),
    ("Anker Soundcore Life P3 Earbuds", "Anker", 329, 0.08),
    ("Philips TAT3216 Earbuds Wireless", "Philips", 199, 0.07),
    ("JBL Flip 8 Caixa de Som Portatil", "JBL", 549, 0.7),
    ("Sony SRS-XG300 Caixa de Som Bluetooth", "Sony", 1499, 3.0),
    ("Xiaomi Redmi Buds 6 Earbuds", "Xiaomi", 249, 0.06),
    ("Bose SoundLink Flex Speaker", "Bose", 899, 0.6),
    ("Beats Studio Pro Headphones", "Beats", 1799, 0.35),
    ("Amazon Echo Dot Smart Speaker", "Amazon", 449, 0.3),
]
_V2_AUDIO_VARIANTS: list[str] = ["Preto", "Branco", "Azul"]

_V2_GAMING_PC_LINES: list[tuple[str, str, int, float]] = [
    ("Logitech G PRO X TKL Keyboard", "Logitech", 899, 1.0),
    ("Razer Huntsman V3 Keyboard", "Razer", 1299, 1.1),
    ("Redragon Kumara K552 Keyboard", "Redragon", 349, 0.9),
    ("HyperX Alloy Elite 2 Keyboard", "HyperX", 649, 1.2),
    ("Logitech G502 X Mouse", "Logitech", 499, 0.1),
    ("Razer Viper V3 Mouse", "Razer", 899, 0.08),
    ("ASUS TUF Gaming 27-inch Monitor", "ASUS", 1899, 6.0),
    ("LG UltraGear 24-inch Monitor", "LG", 1199, 4.5),
    ("Lenovo Legion Slim 5 Notebook Gamer", "Lenovo", 5499, 2.4),
    ("MSI Katana 15 Notebook Gamer", "MSI", 4799, 2.3),
    ("Corsair Vengeance 16GB DDR5 Memory", "Corsair", 399, 0.05),
    ("NVIDIA GeForce RTX 5060 Graphics Card", "NVIDIA", 2899, 1.0),
]
_V2_GAMING_PC_VARIANTS: list[str] = ["", "Edicao Limitada", "Pro"]

_V2_SMART_HOME_LINES: list[tuple[str, str, int, float]] = [
    ("Amazon Echo Pop Smart Speaker", "Amazon", 279, 0.3),
    ("Amazon Echo Show 8 Smart Display", "Amazon", 749, 1.0),
    ("Google Nest Mini Smart Speaker", "Google", 349, 0.2),
    ("Philips Hue Kit Lampadas Inteligentes", "Philips", 499, 0.5),
    ("Intelbras Smart Camera Wi-Fi", "Intelbras", 299, 0.3),
    ("Xiaomi Mi Robot Vacuum S20 Robotic Vacuum", "Xiaomi", 1499, 3.5),
    ("Samsung SmartThings Hub", "Samsung", 699, 0.4),
    ("TP-Link Tapo Smart Plug Tomada Inteligente", "TP-Link", 149, 0.1),
    ("Sonoff Smart Switch Interruptor Inteligente", "Sonoff", 89, 0.1),
    ("LG WashTower Smart Washer Lavadora", "LG", 5499, 65.0),
]
_V2_SMART_HOME_VARIANTS: list[str] = ["Branco", "Preto", "Inox"]

_V2_ACCESSORIES_LINES: list[tuple[str, str, int, float]] = [
    ("Anker PowerCore 20000 Power Bank", "Anker", 229, 0.4),
    ("Baseus MagSafe Charger Carregador Magnetico", "Baseus", 189, 0.2),
    ("Samsung USB-C Cable Cabo 1m", "Samsung", 39, 0.05),
    ("UGREEN USB-C Hub 6-em-1", "UGREEN", 299, 0.15),
    ("Logitech MX Keys Mini Teclado", "Logitech", 799, 0.5),
    ("Samsung Galaxy S25 Case Capa Protetora", "Samsung", 79, 0.05),
    ("Apple iPhone 17 Case Capa de Silicone", "Apple", 149, 0.05),
    ("JBL Carrying Case Estojo para Headphones", "JBL", 129, 0.2),
    ("Kit Ferramentas Tech Tool Kit 32 Pecas", "Multilaser", 119, 0.8),
    ("Suporte Notebook Stand de Aluminio", "Multilaser", 179, 0.6),
]
_V2_ACCESSORIES_VARIANTS: list[str] = ["", "Premium", "Compact"]

_V2_STORES_ROTATION: tuple[tuple[str, ...], ...] = (
    ("china_store", "libre_store", "mara_stores"),
    ("china_store", "libre_store"),
    ("libre_store", "mara_stores"),
    ("china_store", "mara_stores"),
)


def _representative_id(product_ids):
    """Return the deterministic representative product_id.

    Rule: the minimum by (seeded SHA-256 of product_id hexdigest,
    product_id). Seeded here means the hash input is exactly the
    product_id string; the choice is deterministic and deliberately
    NOT dict/insertion order.
    """
    return min(
        product_ids,
        key=lambda product_id: (
            hashlib.sha256(product_id.encode()).hexdigest(),
            product_id,
        ),
    )


def _v2_candidate(category, digit, code, seq, line_name, brand, anchor, weight, variant):
    suffix = (seq * 137 + digit * 11) % 1000
    product_id = f"prod_{digit}{seq:03d}{code}{suffix:03d}"
    stores = _V2_STORES_ROTATION[(seq - 1) % 4]
    record = {
        "name": f"{line_name} {variant}".strip(),
        "brand": brand,
        "prices_by_store": {
            store: derive_price_brl(store, product_id, anchor) for store in stores
        },
        "weight_kg": weight,
        "category": category,
    }
    return product_id, record


def _emit_v2_line_candidates(candidates, dedupe_storage_variants):
    if not candidates:
        return
    if not dedupe_storage_variants:
        for product_id, record in candidates:
            CATALOG[product_id] = record
        return
    # Storage-variant dedupe (phones bucket only): every candidate of
    # the line was enumerated exactly as undeduplicated generation
    # would (same seq allocation, ids, stores, prices); emit only the
    # seeded SHA-256-of-product_id minimum (see _representative_id).
    by_id = dict(candidates)
    winner = _representative_id(by_id)
    CATALOG[winner] = by_id[winner]


def _append_v2_bucket(
    category, digit, code, target, lines, variants, dedupe_storage_variants=False
):
    seq = 0
    for line_name, brand, anchor, weight in lines:
        candidates = []
        for variant in variants:
            seq += 1
            candidates.append(
                _v2_candidate(
                    category, digit, code, seq, line_name, brand, anchor, weight, variant
                )
            )
            if seq >= target:
                _emit_v2_line_candidates(candidates, dedupe_storage_variants)
                return
        _emit_v2_line_candidates(candidates, dedupe_storage_variants)


_TRAILING_CAPACITY_RE = re.compile(r"\s+\d+(?:\.\d+)?(?:gb|tb)$")
_IPHONE_GENERATION_RE = re.compile(r"iphone\s*\d")


def _is_iphone_cluster_name(brand, casefolded_name):
    """True for Apple iPhone-generation phone names (16e/17/17e ...).

    Accessories are excluded: a name containing ``case`` or ``capa``
    (e.g. "Apple iPhone 17 Case Capa de Silicone") is a case, not a
    phone, and must never collapse with the iPhone phones.
    """
    if brand != "apple":
        return False
    if "case" in casefolded_name or "capa" in casefolded_name:
        return False
    return _IPHONE_GENERATION_RE.search(casefolded_name) is not None


def _catalog_dedupe_key(product):
    """Group key: (brand.casefold(), base-model/cluster key).

    Base key is the casefolded name with ONE trailing capacity token
    stripped (regex ``\\s+\\d+(?:\\.\\d+)?(?:gb|tb)$``), so storage
    variants (128GB/256GB/512GB/1TB ...) share a key while distinct
    models stay distinct: ``Galaxy S25`` vs ``Galaxy S25 FE``,
    ``Galaxy A07``/``A17``/``A27``/``A57``, and ``Moto G55``/``G85``
    differ by more than the trailing token and never merge. The named
    iPhone cluster maps every Apple iPhone-generation phone to the
    cluster key ``"iphone"`` (see _is_iphone_cluster_name for the
    case/capa exclusion).
    """
    casefolded_name = product["name"].casefold()
    brand = product["brand"].casefold()
    if _is_iphone_cluster_name(brand, casefolded_name):
        return (brand, "iphone")
    return (brand, _TRAILING_CAPACITY_RE.sub("", casefolded_name))


def _collapse_close_clusters(catalog=None):
    """Collapse close-duplicate base models in ``catalog``.

    Groups entries by _catalog_dedupe_key; in each group the winner is
    the minimum by (SHA-256(product_id) hexdigest, product_id) — the
    same seeded rule as storage dedupe — and every other entry is
    deleted. Runs after v2 generation and before keyword
    materialization, so a deleted id never gains keywords. With no
    argument it operates on the module CATALOG (import-time use).
    """
    if catalog is None:
        catalog = CATALOG
    groups: dict[tuple[str, str], list[str]] = {}
    for product_id, product in catalog.items():
        groups.setdefault(_catalog_dedupe_key(product), []).append(product_id)
    for product_ids in groups.values():
        if len(product_ids) < 2:
            continue
        winner = _representative_id(product_ids)
        for product_id in product_ids:
            if product_id != winner:
                del catalog[product_id]


_V2_BUCKETS = [
    ("phones", 5, "ph", 34, _V2_PHONES_LINES, _V2_PHONES_VARIANTS, True),
    ("audio", 6, "au", 32, _V2_AUDIO_LINES, _V2_AUDIO_VARIANTS, False),
    ("gaming_pc", 7, "gp", 34, _V2_GAMING_PC_LINES, _V2_GAMING_PC_VARIANTS, False),
    ("smart_home", 8, "sh", 30, _V2_SMART_HOME_LINES, _V2_SMART_HOME_VARIANTS, False),
    ("accessories", 9, "ac", 30, _V2_ACCESSORIES_LINES, _V2_ACCESSORIES_VARIANTS, False),
]
for _v2_bucket in _V2_BUCKETS:
    _append_v2_bucket(*_v2_bucket)

# Close-cluster collapse (iPhone 16e/17/17e -> one phone; any remaining
# storage/base-model duplicates) runs after generation, before keywords.
_collapse_close_clusters()

# ---------------------------------------------------------------------------
# Search keywords (single source): per-category keywords plus per-product
# extras, materialized onto every catalog record below.
#
# Hygiene (slice/search-relevance): a product carries ONLY its OWN
# category's keywords plus genuine synonyms of that product. Legacy broad
# buckets (electronics/hardware) hold only generic own-bucket terms;
# product-type synonyms (celular, fone, tv, ...) live in
# PRODUCT_EXTRA_KEYWORDS on the products they truly describe, and no
# extra carries another bucket's category-label token (phones/audio/
# gaming_pc/smart_home) or a non-synonym department word (informatica).
# ---------------------------------------------------------------------------
CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "electronics": [
        "eletronico", "eletronicos",
    ],
    "hardware": [
        "fonte", "gamer", "informatica", "memoria ram", "monitor",
        "motherboard", "mouse", "notebook gamer", "pc gamer",
        "placa de video", "processador", "ssd", "teclado",
    ],
    "furniture": [
        "cadeira", "cadeira de escritorio", "cadeira gamer", "chair",
        "desk", "mesa", "monitor arm", "moveis", "suporte monitor",
    ],
    "software": [
        "antivirus", "app", "assinatura", "game", "gift card", "jogo",
        "licenca", "office", "programa", "streaming",
    ],
    "phones": [
        "5g", "android", "aparelho celular", "celular", "iphone",
        "smartphone", "smartfone", "telefone",
    ],
    "audio": [
        "alto-falante", "audio", "caixa de som", "earbud", "earbuds",
        "fone", "fone de ouvido", "headphone", "headphones", "headset",
        "ouvido", "som", "soundbar", "speaker",
    ],
    "gaming_pc": [
        "gamer", "gaming_pc", "informatica", "monitor gamer",
        "mouse gamer", "notebook gamer", "pc gamer", "placa de video",
        "rtx", "ryzen", "setup gamer", "teclado gamer",
    ],
    "smart_home": [
        "alexa", "assistente virtual", "automacao", "camera wifi",
        "casa inteligente", "echo", "hub", "inteligente",
        "lampada inteligente", "robo aspirador", "smart home",
        "smart_home",
    ],
    "accessories": [
        "acessorio", "acessorios", "cabo", "cable", "capa", "carregador",
        "case", "charger", "estojo", "hub usb", "power bank",
        "bateria externa",
    ],
}

PRODUCT_EXTRA_KEYWORDS: dict[str, list[str]] = {
    # legacy phones
    "prod_1003el263": ["celular", "smartfone", "smartphone", "telefone"],
    "prod_1004el730": ["celular", "smartfone", "smartphone", "telefone"],
    "prod_1008el3x9": ["celular", "smartfone", "smartphone", "telefone"],
    "prod_1009el8m2": ["celular", "smartfone", "smartphone", "telefone"],
    "prod_1015el4v9": ["celular", "smartfone", "smartphone", "telefone"],
    "prod_1016el1z6": ["celular", "smartfone", "smartphone", "telefone"],
    "prod_1018el3d8": ["celular", "smartfone", "smartphone", "telefone"],
    # legacy audio
    "prod_1005el158": ["fone de ouvido", "headphone", "headset"],
    "prod_1013el6r3": ["caixa de som", "speaker"],
    "prod_1019el9f5": ["fone de ouvido", "headphone", "headset"],
    "prod_1021el6j4": ["earbud", "earbuds", "fone de ouvido"],
    "prod_1022el8s1": ["earbud", "earbuds", "fone de ouvido"],
    "prod_2008hw143": ["fone de ouvido", "headphone", "headset"],
    "prod_2019hw3h8": ["fone de ouvido", "headphone", "headset"],
    "fone-xyz": ["fone de ouvido", "headphone", "headset"],
    "fone-abc": ["fone de ouvido", "headphone", "headset"],
    # TVs
    "prod_1007el395": ["televisao", "smart tv", "tv"],
    "prod_1014el8t5": ["televisao", "smart tv", "tv"],
    "prod_1020el2h7": ["televisao", "smart tv", "tv"],
    # streaming sticks
    "prod_1012el2n8": ["streaming stick", "tv"],
    "prod_1025el1e3": ["streaming stick"],
    # mice
    # Office mice (M170, MX Master 3S) carry plain "mouse" only; gaming
    # mice keep "mouse gamer". No bucket-label tokens anywhere.
    "prod_2005hw904": ["mouse"],
    "prod_2006hw377": ["mouse gamer"],
    "prod_2015hw7z4": ["mouse gamer"],
    "prod_2016hw5b1": ["mouse gamer"],
    "prod_2024hw5s9": ["mouse"],
    "prod_2026hw7w3": ["mouse gamer"],
    # monitors
    "prod_2007hw728": ["monitor gamer"],
    "prod_2017hw1d9": ["monitor gamer"],
    "prod_2018hw6f3": ["monitor gamer"],
    # gaming chairs
    "prod_3001fu562": ["cadeira gamer"],
    "prod_3002fu918": ["cadeira gamer"],
    "prod_3003fu274": ["cadeira gamer"],
    "prod_3007fu8x4": ["cadeira gamer"],
    "prod_3008fu3n7": ["cadeira gamer"],
    "prod_3011fu8v6": ["cadeira gamer"],
    "prod_3013fu7z3": ["cadeira gamer"],
    "prod_3016fu6f7": ["cadeira gamer"],
    "prod_3021fu2p1": ["cadeira gamer"],
    "prod_3022fu5s7": ["cadeira gamer"],
    "prod_3024fu7w9": ["cadeira gamer"],
    # office chairs
    "prod_3004fu689": ["cadeira de escritorio"],
    "prod_3009fu9q5": ["cadeira de escritorio"],
    "prod_3010fu4r2": ["cadeira de escritorio"],
    "prod_3019fu4k8": ["cadeira de escritorio"],
    "prod_3020fu8m5": ["cadeira de escritorio"],
    # desks
    "prod_3005fu831": ["mesa gamer"],
    "prod_3012fu2x9": ["mesa gamer"],
    "prod_3014fu5b8": ["mesa gamer"],
    "prod_3018fu9j6": ["mesa gamer"],
    "prod_3023fu1t3": ["mesa gamer"],
    # monitor arms
    "prod_3006fu257": ["suporte monitor"],
    "prod_3015fu1d4": ["suporte monitor"],
    # smart speakers
    "prod_1006el624": [
        "casa inteligente", "alexa", "assistente virtual", "smart speaker",
    ],
    "prod_1023el4a9": [
        "casa inteligente", "alexa", "assistente virtual", "smart speaker",
    ],
    # consoles
    "prod_1001el482": ["console", "videogame"],
    "prod_1002el917": ["console", "videogame"],
    # smartwatches
    "prod_1010el5q7": ["smartwatch", "relogio inteligente"],
    "prod_1017el7b2": ["smartwatch", "relogio inteligente"],
    "prod_1024el5c6": ["smartwatch", "relogio inteligente"],
}

for _pid, _record in CATALOG.items():
    _record["keywords"] = sorted(
        set(CATEGORY_KEYWORDS.get(_record["category"], []))
        | set(PRODUCT_EXTRA_KEYWORDS.get(_pid, []))
    )


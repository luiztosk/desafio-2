"""Checkout oracle — single source of truth for final price computation.

Called by: the evaluator, the benchmark runner, and (optionally) the buyer API.
Same implementation everywhere.
"""

from .schemas import InvocationState, OrderCommit

# Simulated catalog (BRL). Keys match product_id used by commit_order.
CATALOG: dict[str, dict] = {
    "fone-xyz": {"name": "Fone XYZ", "price": 200.00, "weight_kg": 0.3, "category": "electronics"},
    "fone-abc": {"name": "Fone ABC", "price": 150.00, "weight_kg": 0.25, "category": "electronics"},
    "prod_1001el482": {
        "name": "Sony PlayStation 5 Slim Digital 825GB",
        "brand": "Sony",
        "price": 4500.00,
        "weight_kg": 3.9,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1002el917": {
        "name": "Nintendo Switch 2 256GB",
        "brand": "Nintendo",
        "price": 4000.00,
        "weight_kg": 0.6,
        "category": "electronics",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_1003el263": {
        "name": "Samsung Galaxy A17 128GB",
        "brand": "Samsung",
        "price": 950.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1004el730": {
        "name": "Apple iPhone 16e 128GB",
        "brand": "Apple",
        "price": 3300.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["libre_store"],
    },
    "prod_1005el158": {
        "name": "JBL Tune 530BT Wireless Headphones",
        "brand": "JBL",
        "price": 190.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1006el624": {
        "name": "Amazon Echo Dot (5th Generation)",
        "brand": "Amazon",
        "price": 390.00,
        "weight_kg": 0.3,
        "category": "electronics",
        "stores": ["china_store", "libre_store"],
    },
    "prod_1007el395": {
        "name": "Samsung 32-inch LED Smart TV",
        "brand": "Samsung",
        "price": 1000.00,
        "weight_kg": 3.8,
        "category": "electronics",
        "stores": ["mara_stores"],
    },
    "prod_2001hw847": {
        "name": "NVIDIA GeForce RTX 5060 Ti 16GB Graphics Card",
        "brand": "NVIDIA",
        "price": 6000.00,
        "weight_kg": 1.2,
        "category": "hardware",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_2002hw519": {
        "name": "AMD Ryzen 5 5500 Processor",
        "brand": "AMD",
        "price": 650.00,
        "weight_kg": 0.3,
        "category": "hardware",
        "stores": ["china_store"],
    },
    "prod_2003hw286": {
        "name": "Kingston NV3 1TB SSD",
        "brand": "Kingston",
        "price": 1000.00,
        "weight_kg": 0.05,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2004hw661": {
        "name": "Kingston FURY Beast 16GB DDR5 Memory",
        "brand": "Kingston",
        "price": 450.00,
        "weight_kg": 0.05,
        "category": "hardware",
        "stores": ["china_store"],
    },
    "prod_2005hw904": {
        "name": "Logitech M170 Wireless Mouse",
        "brand": "Logitech",
        "price": 50.00,
        "weight_kg": 0.09,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2006hw377": {
        "name": "Redragon Cobra Chroma RGB Gaming Mouse",
        "brand": "Redragon",
        "price": 90.00,
        "weight_kg": 0.12,
        "category": "hardware",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_2007hw728": {
        "name": "AOC AGON G50 24-inch Gaming Monitor",
        "brand": "AOC",
        "price": 650.00,
        "weight_kg": 3.5,
        "category": "hardware",
        "stores": ["mara_stores"],
    },
    "prod_2008hw143": {
        "name": "Havit Fuxi H3 Wireless Gaming Headset",
        "brand": "Havit",
        "price": 170.00,
        "weight_kg": 0.3,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3001fu562": {
        "name": "Secretlab TITAN Evo Gaming Chair",
        "brand": "Secretlab",
        "price": 3500.00,
        "weight_kg": 28.0,
        "category": "furniture",
        "stores": ["libre_store"],
    },
    "prod_3002fu918": {
        "name": "ThunderX3 TC5 Gaming Chair",
        "brand": "ThunderX3",
        "price": 1200.00,
        "weight_kg": 17.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3003fu274": {
        "name": "DT3 Diana Gaming Chair",
        "brand": "DT3",
        "price": 900.00,
        "weight_kg": 15.0,
        "category": "furniture",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_3004fu689": {
        "name": "Herman Miller Aeron Office Chair",
        "brand": "Herman Miller",
        "price": 6000.00,
        "weight_kg": 18.0,
        "category": "furniture",
        "stores": ["libre_store"],
    },
    "prod_3005fu831": {
        "name": "Secretlab MAGNUS Pro Desk",
        "brand": "Secretlab",
        "price": 4000.00,
        "weight_kg": 35.0,
        "category": "furniture",
        "stores": ["mara_stores"],
    },
    "prod_3006fu257": {
        "name": "ELG F80N Monitor Arm",
        "brand": "ELG",
        "price": 150.00,
        "weight_kg": 1.8,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4001so745": {
        "name": "Grand Theft Auto VI - PlayStation 5",
        "brand": "Rockstar Games",
        "price": 450.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4002so386": {
        "name": "EA Sports FC 27 - PlayStation 5",
        "brand": "Electronic Arts",
        "price": 320.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_4003so651": {
        "name": "Mario Kart World - Nintendo Switch 2",
        "brand": "Nintendo",
        "price": 440.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_4004so924": {
        "name": "The Legend of Zelda: Ocarina of Time - Nintendo Switch 2",
        "brand": "Nintendo",
        "price": 440.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store"],
    },
    "prod_4005so418": {
        "name": "Marvel's Spider-Man 2 - PlayStation 5",
        "brand": "PlayStation",
        "price": 140.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_4006so772": {
        "name": "God of War Hits - PlayStation 4",
        "brand": "PlayStation",
        "price": 60.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4007so239": {
        "name": "Ghost of Tsushima - PlayStation 4",
        "brand": "PlayStation",
        "price": 70.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_4008so586": {
        "name": "Microsoft 365 Family (1 Year)",
        "brand": "Microsoft",
        "price": 300.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_4009so913": {
        "name": "Xbox Game Pass Ultimate (1 Month)",
        "brand": "Xbox",
        "price": 60.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["china_store", "libre_store"],
    },
    "prod_1008el3x9": {
        "name": "Samsung Galaxy S25 256GB",
        "brand": "Samsung",
        "price": 3800.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1009el8m2": {
        "name": "Xiaomi Redmi Note 14 128GB",
        "brand": "Xiaomi",
        "price": 1100.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "libre_store"],
    },
    "prod_1010el5q7": {
        "name": "Samsung Galaxy Fit3 Smartwatch",
        "brand": "Samsung",
        "price": 210.00,
        "weight_kg": 0.03,
        "category": "electronics",
        "stores": ["libre_store"],
    },
    "prod_1011el9w4": {
        "name": "Apple iPhone 17 256GB",
        "brand": "Apple",
        "price": 6200.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1012el2n8": {
        "name": "Amazon Fire TV Stick HD",
        "brand": "Amazon",
        "price": 300.00,
        "weight_kg": 0.05,
        "category": "electronics",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_1013el6r3": {
        "name": "JBL Flip 7 Portable Speaker",
        "brand": "JBL",
        "price": 650.00,
        "weight_kg": 0.7,
        "category": "electronics",
        "stores": ["mara_stores"],
    },
    "prod_1014el8t5": {
        "name": "Samsung 50-inch Crystal UHD 4K Smart TV",
        "brand": "Samsung",
        "price": 2600.00,
        "weight_kg": 12.0,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1015el4v9": {
        "name": "Samsung Galaxy A57 5G 128GB",
        "brand": "Samsung",
        "price": 2200.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_1016el1z6": {
        "name": "Motorola Moto G35 5G 128GB",
        "brand": "Motorola",
        "price": 900.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store"],
    },
    "prod_1017el7b2": {
        "name": "Apple Watch Series 11 45mm",
        "brand": "Apple",
        "price": 3200.00,
        "weight_kg": 0.05,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1018el3d8": {
        "name": "Xiaomi Poco X7 256GB",
        "brand": "POCO",
        "price": 1600.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "libre_store"],
    },
    "prod_1019el9f5": {
        "name": "Sony WH-1000XM6 Wireless Headphones",
        "brand": "Sony",
        "price": 2400.00,
        "weight_kg": 0.3,
        "category": "electronics",
        "stores": ["libre_store"],
    },
    "prod_1020el2h7": {
        "name": "LG 55-inch UHD 4K Smart TV",
        "brand": "LG",
        "price": 2800.00,
        "weight_kg": 14.0,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1021el6j4": {
        "name": "Anker Soundcore P20i True Wireless Earbuds",
        "brand": "Anker",
        "price": 150.00,
        "weight_kg": 0.05,
        "category": "electronics",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_1022el8s1": {
        "name": "Philips TAT1109 True Wireless Earbuds",
        "brand": "Philips",
        "price": 100.00,
        "weight_kg": 0.05,
        "category": "electronics",
        "stores": ["mara_stores"],
    },
    "prod_1023el4a9": {
        "name": "Amazon Echo Show 5 (3rd Generation)",
        "brand": "Amazon",
        "price": 630.00,
        "weight_kg": 0.4,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1024el5c6": {
        "name": "Garmin Forerunner 255 Smartwatch",
        "brand": "Garmin",
        "price": 2200.00,
        "weight_kg": 0.05,
        "category": "electronics",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_1025el1e3": {
        "name": "Roku Streaming Stick HD 2025",
        "brand": "Roku",
        "price": 200.00,
        "weight_kg": 0.03,
        "category": "electronics",
        "stores": ["china_store"],
    },
    "prod_2009hw6t8": {
        "name": "AMD Ryzen 7 5800X3D Processor",
        "brand": "AMD",
        "price": 2400.00,
        "weight_kg": 0.3,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2010hw3n5": {
        "name": "ASRock Radeon RX 7600 Challenger Pro 8GB Graphics Card",
        "brand": "ASRock",
        "price": 3000.00,
        "weight_kg": 0.8,
        "category": "hardware",
        "stores": ["china_store", "libre_store"],
    },
    "prod_2011hw9q2": {
        "name": "NVIDIA GeForce RTX 5070 12GB Graphics Card",
        "brand": "NVIDIA",
        "price": 5200.00,
        "weight_kg": 1.1,
        "category": "hardware",
        "stores": ["libre_store"],
    },
    "prod_2012hw4r7": {
        "name": "Kingston KC3000 2TB SSD",
        "brand": "Kingston",
        "price": 1800.00,
        "weight_kg": 0.06,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2013hw8v3": {
        "name": "XPG Spectrix D35G 8GB DDR4 Memory",
        "brand": "XPG",
        "price": 250.00,
        "weight_kg": 0.05,
        "category": "hardware",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_2014hw2x6": {
        "name": "Corsair Vengeance RGB 32GB DDR5 Memory",
        "brand": "Corsair",
        "price": 900.00,
        "weight_kg": 0.1,
        "category": "hardware",
        "stores": ["mara_stores"],
    },
    "prod_2015hw7z4": {
        "name": "Logitech G PRO X Superlight 2 Wireless Mouse",
        "brand": "Logitech",
        "price": 900.00,
        "weight_kg": 0.06,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2016hw5b1": {
        "name": "Razer DeathAdder V3 Wireless Mouse",
        "brand": "Razer",
        "price": 700.00,
        "weight_kg": 0.07,
        "category": "hardware",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_2017hw1d9": {
        "name": "Samsung Odyssey G5 27-inch Gaming Monitor",
        "brand": "Samsung",
        "price": 1800.00,
        "weight_kg": 5.5,
        "category": "hardware",
        "stores": ["china_store"],
    },
    "prod_2018hw6f3": {
        "name": "LG UltraGear 27-inch QHD Gaming Monitor",
        "brand": "LG",
        "price": 2200.00,
        "weight_kg": 5.0,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2019hw3h8": {
        "name": "HyperX Cloud III Wireless Headset",
        "brand": "HyperX",
        "price": 800.00,
        "weight_kg": 0.35,
        "category": "hardware",
        "stores": ["china_store", "libre_store"],
    },
    "prod_2020hw9j5": {
        "name": "ASUS TUF Gaming B650M-Plus Motherboard",
        "brand": "ASUS",
        "price": 1300.00,
        "weight_kg": 1.0,
        "category": "hardware",
        "stores": ["libre_store"],
    },
    "prod_2021hw4k2": {
        "name": "Gigabyte P650G 650W Power Supply",
        "brand": "Gigabyte",
        "price": 320.00,
        "weight_kg": 1.4,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2022hw8m7": {
        "name": "Corsair RM850e 850W Power Supply",
        "brand": "Corsair",
        "price": 800.00,
        "weight_kg": 1.6,
        "category": "hardware",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_2023hw2p4": {
        "name": "Western Digital Black SN7100 1TB SSD",
        "brand": "Western Digital",
        "price": 700.00,
        "weight_kg": 0.05,
        "category": "hardware",
        "stores": ["mara_stores"],
    },
    "prod_2024hw5s9": {
        "name": "Logitech MX Master 3S Wireless Mouse",
        "brand": "Logitech",
        "price": 650.00,
        "weight_kg": 0.14,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2025hw1t6": {
        "name": "Razer BlackWidow V4 Mechanical Keyboard",
        "brand": "Razer",
        "price": 1100.00,
        "weight_kg": 1.2,
        "category": "hardware",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_2026hw7w3": {
        "name": "Attack Shark X11 Wireless Gaming Mouse",
        "brand": "Attack Shark",
        "price": 250.00,
        "weight_kg": 0.08,
        "category": "hardware",
        "stores": ["china_store"],
    },
    "prod_3007fu8x4": {
        "name": "DXRacer Formula Gaming Chair",
        "brand": "DXRacer",
        "price": 1400.00,
        "weight_kg": 17.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3008fu3n7": {
        "name": "AKRacing Core EX Gaming Chair",
        "brand": "AKRacing",
        "price": 1600.00,
        "weight_kg": 20.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store"],
    },
    "prod_3009fu9q5": {
        "name": "Steelcase Series 1 Office Chair",
        "brand": "Steelcase",
        "price": 3000.00,
        "weight_kg": 15.0,
        "category": "furniture",
        "stores": ["libre_store"],
    },
    "prod_3010fu4r2": {
        "name": "Herman Miller Sayl Office Chair",
        "brand": "Herman Miller",
        "price": 4500.00,
        "weight_kg": 16.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3011fu8v6": {
        "name": "ThunderX3 XCore Gaming Chair",
        "brand": "ThunderX3",
        "price": 1000.00,
        "weight_kg": 16.0,
        "category": "furniture",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_3012fu2x9": {
        "name": "Secretlab MAGNUS Pro XL Sit-to-Stand Desk",
        "brand": "Secretlab",
        "price": 5500.00,
        "weight_kg": 45.0,
        "category": "furniture",
        "stores": ["mara_stores"],
    },
    "prod_3013fu7z3": {
        "name": "DT3 Diana XL Gaming Chair",
        "brand": "DT3",
        "price": 1100.00,
        "weight_kg": 17.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3014fu5b8": {
        "name": "Elements Astra Gaming Desk",
        "brand": "Elements",
        "price": 1800.00,
        "weight_kg": 28.0,
        "category": "furniture",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_3015fu1d4": {
        "name": "Multilaser Monitor Arm",
        "brand": "Multilaser",
        "price": 120.00,
        "weight_kg": 1.5,
        "category": "furniture",
        "stores": ["china_store"],
    },
    "prod_3016fu6f7": {
        "name": "Husky Gaming G500 Chair",
        "brand": "Husky",
        "price": 900.00,
        "weight_kg": 15.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3017fu3h2": {
        "name": "Secretlab Premium Footrest",
        "brand": "Secretlab",
        "price": 600.00,
        "weight_kg": 3.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store"],
    },
    "prod_3018fu9j6": {
        "name": "DT3 Evo Gaming Desk",
        "brand": "DT3",
        "price": 1500.00,
        "weight_kg": 25.0,
        "category": "furniture",
        "stores": ["libre_store"],
    },
    "prod_3019fu4k8": {
        "name": "Herman Miller Embody Office Chair",
        "brand": "Herman Miller",
        "price": 7500.00,
        "weight_kg": 22.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3020fu8m5": {
        "name": "Steelcase Leap Office Chair",
        "brand": "Steelcase",
        "price": 5500.00,
        "weight_kg": 18.0,
        "category": "furniture",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_3021fu2p1": {
        "name": "Mancer Phoenix Gaming Chair",
        "brand": "Mancer",
        "price": 800.00,
        "weight_kg": 14.0,
        "category": "furniture",
        "stores": ["mara_stores"],
    },
    "prod_3022fu5s7": {
        "name": "Elements Venus Gaming Chair",
        "brand": "Elements",
        "price": 850.00,
        "weight_kg": 14.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3023fu1t3": {
        "name": "Multilaser Gaming Desk",
        "brand": "Multilaser",
        "price": 1200.00,
        "weight_kg": 25.0,
        "category": "furniture",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_3024fu7w9": {
        "name": "DXRacer King Series Gaming Chair",
        "brand": "DXRacer",
        "price": 2200.00,
        "weight_kg": 24.0,
        "category": "furniture",
        "stores": ["china_store"],
    },
    "prod_4010so6x2": {
        "name": "Elden Ring: Shadow of the Erdtree - PlayStation 5",
        "brand": "Bandai Namco",
        "price": 350.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4011so3n9": {
        "name": "Black Myth: Wukong - PlayStation 5",
        "brand": "Game Science",
        "price": 400.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store"],
    },
    "prod_4012so9q4": {
        "name": "Call of Duty: Black Ops 7 - PlayStation 5",
        "brand": "Activision",
        "price": 450.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["libre_store"],
    },
    "prod_4013so4r8": {
        "name": "Ghost of Yotei - PlayStation 5",
        "brand": "PlayStation",
        "price": 440.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4014so8v5": {
        "name": "Death Stranding 2: On the Beach - PlayStation 5",
        "brand": "PlayStation",
        "price": 450.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_4015so2x7": {
        "name": "Super Mario Bros. Wonder - Nintendo Switch",
        "brand": "Nintendo",
        "price": 350.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["mara_stores"],
    },
    "prod_4016so7z1": {
        "name": "Donkey Kong Bananza - Nintendo Switch 2",
        "brand": "Nintendo",
        "price": 440.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4017so5b6": {
        "name": "The Legend of Zelda: Tears of the Kingdom - Nintendo Switch",
        "brand": "Nintendo",
        "price": 400.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_4018so1d3": {
        "name": "Forza Horizon 6 - Xbox Series X",
        "brand": "Xbox",
        "price": 400.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store"],
    },
    "prod_4019so6f9": {
        "name": "Microsoft Office Home & Student 2024",
        "brand": "Microsoft",
        "price": 900.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4020so3h5": {
        "name": "Windows 11 Pro (Digital License)",
        "brand": "Microsoft",
        "price": 1200.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["china_store", "libre_store"],
    },
    "prod_4021so9j2": {
        "name": "Xbox Game Pass Ultimate (3 Months)",
        "brand": "Xbox",
        "price": 160.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["libre_store"],
    },
    "prod_4022so4k7": {
        "name": "PlayStation Store Gift Card BRL 100",
        "brand": "PlayStation",
        "price": 100.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4023so8m4": {
        "name": "Nintendo eShop Gift Card BRL 100",
        "brand": "Nintendo",
        "price": 100.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_4024so2p8": {
        "name": "Adobe Creative Cloud (1 Year)",
        "brand": "Adobe",
        "price": 1400.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["mara_stores"],
    },
    "prod_4025so5s3": {
        "name": "Spotify Premium (12 Months)",
        "brand": "Spotify",
        "price": 250.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4026so1t7": {
        "name": "Kaspersky Premium Antivirus (1 Year)",
        "brand": "Kaspersky",
        "price": 200.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_4027so7w5": {
        "name": "EA Sports FC 27 - Nintendo Switch 2",
        "brand": "Electronic Arts",
        "price": 320.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store"],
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
    return float(product["price"]) >= float(coupon["min_total"])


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


def _non_pickup_shipping(commit: OrderCommit, inv: InvocationState, catalog_subtotal: float) -> float:
    postal_code = inv.user_postal_code
    if postal_code not in POSTAL_CODE_DISTANCE_KM:
        raise ValueError(f"Unknown postal_code: {postal_code}")
    if commit.store == MARA_STORES:
        if catalog_subtotal >= MARA_STORES_FREE_SHIPPING_THRESHOLD:
            return 0.0
        return MARA_BELOW_THRESHOLD_SHIPPING
    if commit.store not in SHIPPING_BASE:
        raise ValueError(f"Unknown store: {commit.store}")
    return SHIPPING_BASE[commit.store] + SHIPPING_COST_PER_KM[commit.store] * POSTAL_CODE_DISTANCE_KM[postal_code]


def compute_final_price(commit: OrderCommit, inv: InvocationState) -> float:
    product = CATALOG.get(commit.product_id)
    if product is None:
        raise ValueError(f"Unknown product_id: {commit.product_id}")

    catalog_subtotal = float(product["price"])
    subtotal = catalog_subtotal

    if commit.coupon_code and coupon_applies(
        commit.coupon_code, commit.store, product, inv.customer_profile
    ):
        subtotal -= coupon_discount(commit.coupon_code, subtotal)

    if inv.shipping_method == "pickup":
        shipping = PICKUP_COST
    else:
        shipping = _non_pickup_shipping(commit, inv, catalog_subtotal)

    return round(subtotal + shipping, 2)

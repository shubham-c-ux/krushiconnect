import hashlib
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(__file__), "krushiconnect.db")


def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name TEXT NOT NULL,
        phone TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('kisan', 'kendra', 'specialist', 'admin')),
        district TEXT NOT NULL,
        taluka TEXT DEFAULT '',
        farmer_id TEXT UNIQUE,
        shop_name TEXT,
        shop_license_no TEXT UNIQUE,
        specialization TEXT,
        qualification TEXT,
        council_reg_no TEXT UNIQUE,
        verification_status TEXT DEFAULT 'verified',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        role TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kendra_id INTEGER,
        name TEXT NOT NULL,
        category TEXT NOT NULL CHECK(category IN ('fawarani_davai', 'equipment', 'seeds', 'fertilizer')),
        target_keywords TEXT NOT NULL,
        price REAL NOT NULL,
        unit TEXT NOT NULL,
        stock INTEGER NOT NULL DEFAULT 50,
        description TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (kendra_id) REFERENCES users(id) ON DELETE SET NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        farmer_id INTEGER NOT NULL,
        product_id INTEGER NOT NULL,
        quantity INTEGER NOT NULL DEFAULT 1,
        total_price REAL NOT NULL,
        status TEXT DEFAULT 'placed',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (farmer_id) REFERENCES users(id),
        FOREIGN KEY (product_id) REFERENCES products(id)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS problems (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        farmer_id INTEGER,
        crop_name TEXT NOT NULL,
        description TEXT NOT NULL,
        severity TEXT DEFAULT 'medium',
        suggested_specialist_id INTEGER,
        suggested_products TEXT,
        status TEXT DEFAULT 'open',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (farmer_id) REFERENCES users(id),
        FOREIGN KEY (suggested_specialist_id) REFERENCES users(id)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS bazar_bhav (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        crop TEXT NOT NULL,
        mandi_name TEXT NOT NULL,
        district TEXT NOT NULL,
        min_price REAL NOT NULL,
        max_price REAL NOT NULL,
        modal_price REAL NOT NULL,
        updated_date TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS buyers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_name TEXT NOT NULL,
        contact_name TEXT NOT NULL,
        phone TEXT NOT NULL,
        crop_needed TEXT NOT NULL,
        offer_price_per_quintal REAL NOT NULL,
        quantity_needed_quintal REAL NOT NULL,
        district TEXT NOT NULL,
        verified INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    conn.commit()
    seed_if_empty(conn)
    conn.close()


def seed_if_empty(conn):
    cur = conn.cursor()
    if cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        return

    users = [
        ("Ramesh Patil", "9800000001", hash_password("1234"), "kisan", "Chandrapur", "Mul", "FM-MH-10001", None, None, None, None, None, "verified"),
        ("Suresh Deshmukh", "9800000002", hash_password("1234"), "kendra", "Chandrapur", "Mul", None, "Deshmukh Krushi Kendra", "MH-KR-44210", None, None, None, "verified"),
        ("Dr. Anil Kulkarni", "9800000003", hash_password("1234"), "specialist", "Chandrapur", "Chandrapur", None, None, None, "Crop Pathology & Pest Control", "Ph.D. Agriculture", "AGRI-SPEC-1024", "verified"),
        ("Dr. Meera Joshi", "9800000004", hash_password("1234"), "specialist", "Nagpur", "Nagpur", None, None, None, "Soil Science & Cotton Nutrition", "M.Sc. Agriculture", "AGRI-SPEC-2048", "verified"),
        ("Vikram Pawar", "9800000005", hash_password("1234"), "specialist", "Wardha", "Hinganghat", None, None, None, "Paddy & Soybean Specialist", "B.Sc. Agriculture", "AGRI-SPEC-3096", "verified"),
        ("Platform Admin", "9999999999", hash_password("admin123"), "admin", "Chandrapur", "Chandrapur", None, None, None, None, None, None, "verified"),
    ]
    cur.executemany("""
        INSERT INTO users (
            full_name, phone, password_hash, role, district, taluka,
            farmer_id, shop_name, shop_license_no, specialization,
            qualification, council_reg_no, verification_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, users)

    kendra_id = cur.execute("SELECT id FROM users WHERE role='kendra' LIMIT 1").fetchone()[0]

    products = [
        (kendra_id, "Imidacloprid 17.8% SL", "fawarani_davai", "aphids,thrips,whitefly,cotton,insect,sucking,leaf curl,pest", 420, "250 ml", 80, "Systemic insecticide for sucking pests on cotton, paddy, and vegetables."),
        (kendra_id, "Mancozeb 75% WP Fungicide", "fawarani_davai", "blight,fungus,yellow,leaf spot,rust,rot,paddy,soybean,tomato", 360, "500 g", 100, "Broad-spectrum contact fungicide to control leaf spot and blight."),
        (kendra_id, "Chlorantraniliprole 18.5% SC", "fawarani_davai", "bollworm,caterpillar,borer,stem,pod,worm,cotton,soybean,paddy", 680, "150 ml", 60, "Effective spray against bollworm, stem borer, and leaf-eating caterpillars."),
        (kendra_id, "Neem Oil 1500 PPM (Organic)", "fawarani_davai", "organic,mite,aphid,whitefly,preventive,pest,leaf", 290, "1 Litre", 120, "Eco-friendly botanical pest repellent suitable for all crops."),
        (kendra_id, "Battery Knapsack Sprayer (16L)", "equipment", "spray,sprayer,fawarani,davai,pump,pest,fungus,bollworm,cotton,soybean", 2850, "1 Unit", 25, "High-pressure 12V battery sprayer with adjustable brass nozzle."),
        (kendra_id, "Digital Soil Moisture & pH Meter", "equipment", "soil,dry,moisture,yellow,root,weak,nutrition,fertilizer,ph", 650, "1 Unit", 40, "3-in-1 tester for soil pH, moisture, and sunlight level."),
        (kendra_id, "Drip Irrigation Starter Kit", "equipment", "water,dry,drought,irrigation,heat,wilt,vegetable,cotton", 3200, "1 Acre Kit", 15, "Water-saving drip kit ideal for low-rainfall seasons."),
        (kendra_id, "Certified Cotton BT Seeds", "seeds", "cotton,seed,sow,germination", 864, "450 g Packet", 90, "High-yield disease-tolerant cotton hybrid seed."),
        (kendra_id, "Soybean JS-335 Certified Seeds", "seeds", "soybean,seed,sow", 1250, "10 kg Bag", 70, "Early maturing high-oil soybean variety."),
        (kendra_id, "NPK 19:19:19 Water Soluble", "fertilizer", "yellow,growth,weak,nutrition,soil,leaf,fertilizer,yield", 340, "1 kg", 150, "Balanced NPK foliar spray for rapid vegetative growth."),
    ]
    cur.executemany("""
        INSERT INTO products (kendra_id, name, category, target_keywords, price, unit, stock, description)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, products)

    bhav = [
        ("Cotton", "Chandrapur APMC", "Chandrapur", 6800, 7450, 7250, "2026-12-31"),
        ("Cotton", "Warora APMC", "Chandrapur", 6900, 7600, 7400, "2026-12-31"),
        ("Cotton", "Hinganghat APMC", "Wardha", 7050, 7820, 7580, "2026-12-31"),
        ("Cotton", "Nagpur APMC", "Nagpur", 6950, 7550, 7320, "2026-12-31"),
        ("Soybean", "Chandrapur APMC", "Chandrapur", 4250, 4700, 4520, "2026-12-31"),
        ("Soybean", "Nagpur APMC", "Nagpur", 4400, 4950, 4780, "2026-12-31"),
        ("Soybean", "Amravati APMC", "Amravati", 4350, 4880, 4690, "2026-12-31"),
        ("Paddy", "Mul APMC", "Chandrapur", 2200, 2650, 2480, "2026-12-31"),
        ("Paddy", "Gondia APMC", "Gondia", 2350, 2820, 2660, "2026-12-31"),
        ("Paddy", "Bhandara APMC", "Bhandara", 2300, 2750, 2590, "2026-12-31"),
        ("Tur (Arhar)", "Chandrapur APMC", "Chandrapur", 8900, 9600, 9350, "2026-12-31"),
        ("Tur (Arhar)", "Wardha APMC", "Wardha", 9100, 9950, 9680, "2026-12-31"),
        ("Wheat", "Nagpur APMC", "Nagpur", 2550, 2900, 2740, "2026-12-31"),
        ("Wheat", "Chandrapur APMC", "Chandrapur", 2480, 2820, 2650, "2026-12-31"),
    ]
    cur.executemany("""
        INSERT INTO bazar_bhav (crop, mandi_name, district, min_price, max_price, modal_price, updated_date)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, bhav)

    buyers = [
        ("Vidarbha Agro Exports", "Rajesh Agrawal", "9822001122", "Cotton", 7650, 500, "Wardha", 1),
        ("Sahyadri Soy Mills", "Prakash Kale", "9822003344", "Soybean", 4860, 300, "Nagpur", 1),
        ("Gondia Rice Traders", "Mahesh Gupta", "9822005566", "Paddy", 2720, 800, "Gondia", 1),
        ("Deccan Pulse Foods", "Sunita Sharma", "9822007788", "Tur (Arhar)", 9800, 200, "Chandrapur", 1),
        ("Maharashtra Flour Mill", "Deepak Verma", "9822009900", "Wheat", 2810, 400, "Nagpur", 1),
    ]
    cur.executemany("""
        INSERT INTO buyers (company_name, contact_name, phone, crop_needed, offer_price_per_quintal, quantity_needed_quintal, district, verified)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, buyers)

    conn.commit()

"""
seed.py - Database setup and initial dataset loader for AnnaSaathi.
Run:
    python seed.py
Populates tables from CSVs in data/, registers default test users (farmer, buyer, admin),
and loads the worked-example deal history (yields score 62.9 for Farmer 1).
"""
import csv
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "annasaathi.db")
DATA_DIR = os.path.join(BASE_DIR, "data")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn):
    schema_file = os.path.join(BASE_DIR, "schema.sql")
    with open(schema_file, encoding="utf-8") as f:
        conn.executescript(f.read())
    print("[*] Schema created successfully.")


def load_csv(conn, filename, table_name, columns):
    path = os.path.join(DATA_DIR, filename)
    if not os.path.exists(path):
        print(f"[!] Warning: {filename} not found, skipping.")
        return 0

    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = []
        for r in reader:
            rows.append(tuple(r.get(c) for c in columns))

    if rows:
        placeholders = ",".join(["?"] * len(columns))
        cols_str = ",".join(columns)
        conn.executemany(f"INSERT OR REPLACE INTO {table_name} ({cols_str}) VALUES ({placeholders})", rows)
        conn.commit()
    print(f"[*] Loaded {len(rows)} records into {table_name} from {filename}.")
    return len(rows)


def seed_demo_accounts(conn):
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

    # default password hashes (farmer123, buyer123, admin123)
    p_farmer = generate_password_hash("farmer123")
    p_buyer = generate_password_hash("buyer123")
    p_admin = generate_password_hash("admin123")

    users = [
        # (id, role, name, phone, password_hash, fpo_name, consent_at, created_at)
        (1, "farmer", "Ramesh Kumar", "9876543210", p_farmer, "Ghaziabad FPO", now_utc, now_utc),
        (101, "buyer", "Suresh Traders", "9876543211", p_buyer, None, now_utc, now_utc),
        (102, "buyer", "Kisan Mandi Traders", "9876543212", p_buyer, None, now_utc, now_utc),
        (103, "buyer", "Agro Corp Ltd", "9876543213", p_buyer, None, now_utc, now_utc),
        (999, "admin", "System Administrator", "9999999999", p_admin, None, now_utc, now_utc),
        # counterparties for buyer network diversity (worked example from trust_score._self_test)
        (201, "farmer", "Satish Chandra", "9876543221", p_farmer, None, now_utc, now_utc),
        (202, "farmer", "Brijesh Singh", "9876543222", p_farmer, None, now_utc, now_utc),
        (203, "farmer", "Harish Pal", "9876543223", p_farmer, None, now_utc, now_utc),
        (204, "farmer", "Kuldeep Tyagi", "9876543224", p_farmer, None, now_utc, now_utc),
        (205, "farmer", "Dharamvir Yadav", "9876543225", p_farmer, None, now_utc, now_utc),
        (206, "farmer", "Virendra Sharma", "9876543226", p_farmer, None, now_utc, now_utc),
        (207, "farmer", "Ashok Tomar", "9876543227", p_farmer, None, now_utc, now_utc),
    ]

    conn.executemany(
        """INSERT OR REPLACE INTO users (id, role, name, phone, password_hash, fpo_name, consent_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        users
    )
    conn.commit()
    print("[*] Seeded demo users (Admin, Ramesh Kumar, Suresh Traders).")


def seed_demo_deals_and_listings(conn):
    now_dt = datetime.now(timezone.utc)
    now_utc = now_dt.strftime("%Y-%m-%dT%H:%M:%S")
    p_buyer = generate_password_hash("buyer123")
    exp_5 = (now_dt + timedelta(days=5)).strftime("%Y-%m-%d")
    exp_6 = (now_dt + timedelta(days=6)).strftime("%Y-%m-%d")
    exp_8 = (now_dt + timedelta(days=8)).strftime("%Y-%m-%d")
    exp_10 = (now_dt + timedelta(days=10)).strftime("%Y-%m-%d")

    # Produce listings (quantities matched to realistic mandi/MSP per-quintal rates)
    listings = [
        (1, 1, 'Wheat', 8.0, 2400, '2026-10-15', 'closed'),
        (2, 1, 'Wheat', 3.5, 2400, '2026-10-15', 'closed'),
        (3, 1, 'Wheat', 2.0, 2400, '2026-10-18', 'closed'),
        (4, 1, 'Wheat', 5.0, 2400, '2026-10-20', 'expired'),
        (5, 201, 'Paddy (Common)', 2.2, 2250, '2026-10-15', 'closed'),
        (6, 202, 'Paddy (Common)', 2.2, 2250, '2026-10-15', 'closed'),
        (7, 203, 'Paddy (Common)', 2.2, 2250, '2026-10-15', 'closed'),
        (8, 204, 'Paddy (Common)', 2.2, 2250, '2026-10-15', 'closed'),
        (9, 205, 'Potato', 3.5, 1400, '2026-10-15', 'closed'),
        (10, 201, 'Tomato', 15.0, 1400, exp_5, 'open'),
        (11, 206, 'Wheat', 2.0, 2400, '2026-10-15', 'closed'),
        (12, 207, 'Wheat', 2.0, 2400, '2026-10-15', 'closed'),
        (13, 1, 'Paddy (Common)', 40.0, 2385, exp_6, 'open'),
        (14, 1, 'Potato', 35.0, 1450, exp_8, 'open'),
        (15, 201, 'Onion', 20.0, 2200, exp_5, 'open'),
        (16, 202, 'Paddy (Common)', 28.0, 2320, exp_10, 'open'),
        (17, 1, 'Wheat', 25.0, 2400, exp_8, 'open'),
    ]
    conn.executemany(
        """INSERT OR REPLACE INTO listings (id, farmer_id, crop, quantity_quintal, asking_price_per_quintal, expiry_date, status)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        listings
    )

    # Worked example deals from trust_score._self_test:
    # Farmer 1 has deals with B1 (20k, 5k), B2 (8k), B3 (12k Expired, blamed on farmer)
    # B1 has 4 other partners (weight 1.0); B2 has 1 other partner (weight 0.33); B3 has 2 other partners (weight 0.67)
    deals_data = [
        # (id, listing_id, farmer_id, buyer_id, status, proposed_value, proposed_by, proposed_at, agreed_value, contacted_at, confirmed_at, blame, flagged, flag_reason)
        (1, 1, 1, 101, "Confirmed", 20000, 101, "2026-10-01T12:00:00", 20000, "2026-10-01T10:00:00", "2026-10-02T10:00:00", None, 0, None),
        (2, 2, 1, 102, "Confirmed", 8000, 102, "2026-10-03T12:00:00", 8000, "2026-10-03T10:00:00", "2026-10-04T10:00:00", None, 0, None),
        (3, 3, 1, 101, "Confirmed", 5000, 101, "2026-10-05T12:00:00", 5000, "2026-10-05T10:00:00", "2026-10-06T10:00:00", None, 0, None),
        (4, 4, 1, 103, "Expired", 12000, 103, "2026-10-07T12:00:00", None, "2026-10-07T10:00:00", None, "farmer", 1, "expired"),
        # B1 other partners (farmers 201..204)
        (5, 5, 201, 101, "Confirmed", 5000, 101, "2026-10-01T12:00:00", 5000, "2026-10-01T10:00:00", "2026-10-02T10:00:00", None, 0, None),
        (6, 6, 202, 101, "Confirmed", 5000, 101, "2026-10-01T12:00:00", 5000, "2026-10-01T10:00:00", "2026-10-02T10:00:00", None, 0, None),
        (7, 7, 203, 101, "Confirmed", 5000, 101, "2026-10-01T12:00:00", 5000, "2026-10-01T10:00:00", "2026-10-02T10:00:00", None, 0, None),
        (8, 8, 204, 101, "Confirmed", 5000, 101, "2026-10-01T12:00:00", 5000, "2026-10-01T10:00:00", "2026-10-02T10:00:00", None, 0, None),
        # B2 other partner (farmer 205)
        (9, 9, 205, 102, "Confirmed", 5000, 102, "2026-10-01T12:00:00", 5000, "2026-10-01T10:00:00", "2026-10-02T10:00:00", None, 0, None),
        # B3 other partners (farmers 206..207)
        (10, 11, 206, 103, "Confirmed", 5000, 103, "2026-10-01T12:00:00", 5000, "2026-10-01T10:00:00", "2026-10-02T10:00:00", None, 0, None),
        (11, 12, 207, 103, "Confirmed", 5000, 103, "2026-10-01T12:00:00", 5000, "2026-10-01T10:00:00", "2026-10-02T10:00:00", None, 0, None),
        # Active Proposed deals (for Accept / Counter negotiation UI & Admin outlier queue)
        (12, 13, 1, 102, "Proposed", 95400, 102, now_utc, None, now_utc, None, None, 0, None),
        (13, 14, 1, 101, "Proposed", 50750, 1, now_utc, None, now_utc, None, None, 0, None),
        (14, 15, 201, 103, "Proposed", 115000, 103, now_utc, None, now_utc, None, None, 1, "price_outlier"),
    ]

    conn.executemany(
        """INSERT OR REPLACE INTO deals (id, listing_id, farmer_id, buyer_id, status, proposed_value, proposed_by, proposed_at, agreed_value, contacted_at, confirmed_at, blame, flagged, flag_reason)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        deals_data
    )

    # Responsiveness for Farmer 1: 10 contact requests from buyers 101..110
    # 8 answered within 24h, 2 delayed -> R = 0.8
    # Score = 70 * C (0.5556) + 30 * R (0.8) = 62.9
    extra_buyers = [
        (104, "Anil Agro Traders"),
        (105, "Gupta Grain House"),
        (106, "Verma Krishi Kendra"),
        (107, "Patel Mandi Buyers"),
        (108, "Kisan Seva Kendra"),
        (109, "Chaudhary Traders"),
        (110, "Shree Ram Agro"),
    ]
    for b, b_name in extra_buyers:
        conn.execute(
            """INSERT OR REPLACE INTO users (id, role, name, phone, password_hash, consent_at, created_at)
               VALUES (?, 'buyer', ?, ?, ?, ?, ?)""",
            (b, b_name, f"9876543{b:03d}", p_buyer, now_utc, now_utc)
        )

    contact_reqs = []
    for b in range(101, 109):
        contact_reqs.append((b, 1, b, '2026-10-01T10:00:00', '2026-10-01T15:00:00'))
    for b in range(109, 111):
        contact_reqs.append((b, 1, b, '2026-10-01T10:00:00', '2026-10-03T10:00:00'))

    conn.executemany(
        """INSERT OR REPLACE INTO contact_requests (id, listing_id, buyer_id, created_at, responded_at)
           VALUES (?, ?, ?, ?, ?)""",
        contact_reqs
    )

    # Sample quality notices across open, responded, and unresolved states
    now_dt = datetime.now(timezone.utc)
    notice1_exp = (now_dt + timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%S")
    notices_data = [
        (
            1, 1, 1, None, 'Bharat Crop Care Ltd', 'Chlorpyrifos 20% EC', 'INV-2026-8812', 'B-9042',
            'text_evidence', '4a5e1e53b6a9e3d74c8f2b1a0e9c8d7e6f5a4b3c2d1e0f112233445566778899',
            'demo-token-sharma-agro-123', notice1_exp, now_utc,
            None, None, None, 'open'
        ),
        (
            2, 201, 2, None, 'UPL Agrochemicals', 'Saaf Fungicide 500g', 'INV-2026-7410', 'UPL-441',
            'uploads/sample_evidence_2.jpg', '9b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c',
            'demo-token-kisan-beej-456', '2026-11-24T10:00:00', '2026-11-22T10:00:00',
            'Replacement batch issued against invoice; manufacturer lab check initiated.', 'dealer_link', '2026-11-23T11:30:00', 'responded'
        ),
        (
            3, 202, 3, None, 'Mahyco Seeds', 'Hybrid Cotton Seed Packet', 'INV-2026-6305', 'MH-209',
            'uploads/sample_evidence_3.jpg', '7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f',
            'demo-token-mahyco-789', '2026-11-22T10:00:00', '2026-11-20T10:00:00',
            None, None, None, 'unresolved'
        ),
    ]
    conn.executemany(
        """INSERT OR REPLACE INTO quality_notices
           (id, farmer_id, dealer_id, dealer_name_free, manufacturer, product, invoice_no, batch_no,
            evidence_path, evidence_sha256, token, token_expires_at, created_at,
            dealer_response, response_source, responded_at, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        notices_data
    )

    # Sample audit log entries for Admin Moderation view
    audit_rows = [
        (1, 'system', 'flag_price_outlier', 'deal', 14, 'Proposed value outside 0.4x-2.5x mandi modal band', '2026-11-27T09:15:00'),
        (2, 'admin:999', 'mark_notice_unresolved', 'quality_notice', 3, '48-hour dealer response window elapsed without reply', '2026-11-22T10:05:00'),
    ]
    conn.executemany(
        """INSERT OR REPLACE INTO admin_actions (id, actor, action, target_type, target_id, note, at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        audit_rows
    )

    conn.commit()
    print("[*] Seeded worked-example deal history (yields 62.9), active deals, quality notices, and audit logs.")


def main():
    conn = get_db()
    init_schema(conn)

    # load external dataset CSVs
    load_csv(conn, "dealers.csv", "dealers", ["id", "name", "district", "address", "phone", "source", "last_updated"])
    load_csv(conn, "msp.csv", "msp", ["commodity", "season", "msp", "effective_from", "source", "status"])
    load_csv(conn, "shelf_life.csv", "shelf_life", ["commodity", "shelf_life_days", "source"])
    load_csv(conn, "mandi_prices.csv", "mandi_prices", ["market", "commodity", "date", "modal_price"])

    # seed accounts and deal traces
    seed_demo_accounts(conn)
    seed_demo_deals_and_listings(conn)

    # verify score calculation on seeded db
    import logic as lg
    import trust_score as ts
    deals = lg.deals_for_score(conn)
    idx = ts.build_index(deals)
    ans, rec = lg.responsiveness(conn, 1)
    score_res = ts.compute_trust_score(1, idx, answered_24h=ans, received=rec)
    score_val = round(score_res['score'], 1) if score_res['score'] is not None else None
    print(f"[*] Verification: Farmer 1 AgriTrust Score = {score_val} (Label: {score_res['label']}, Vouchers: {score_res['backed_by']})")

    conn.close()
    print("[+] Database seeding complete. Ready for development.")


if __name__ == "__main__":
    main()

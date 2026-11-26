"""
create_admin.py - Standalone CLI helper to create or reset an admin user.
Run:
    python create_admin.py [phone] [password]
Defaults to phone 9999999999 / admin123 if not supplied.
"""
import os
import sqlite3
import sys
from datetime import datetime, timezone
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "annasaathi.db")


def create_admin(phone="9999999999", password="admin123", name="System Administrator"):
    if not os.path.exists(DB_PATH):
        print(f"[!] Database {DB_PATH} not found. Run 'python seed.py' first.")
        sys.exit(1)

    # Normalize phone: digits only, last 10
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) >= 10:
        phone = digits[-10:]

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    p_hash = generate_password_hash(password)

    # Check if admin already exists
    row = conn.execute("SELECT id FROM users WHERE phone = ?", (phone,)).fetchone()
    if row:
        conn.execute(
            "UPDATE users SET password_hash = ?, role = 'admin', name = ? WHERE id = ?",
            (p_hash, name, row["id"])
        )
        admin_id = row["id"]
        print(f"[*] Updated existing user ID {admin_id} to admin.")
    else:
        cur = conn.execute(
            """INSERT INTO users (role, name, phone, password_hash, consent_at, created_at)
               VALUES ('admin', ?, ?, ?, ?, ?)""",
            (name, phone, p_hash, now_utc, now_utc)
        )
        admin_id = cur.lastrowid
        print(f"[+] Created new admin user ID {admin_id}.")

    # Log to admin_actions audit table
    import logic as lg
    lg.audit(conn, "system", "create_admin", "user", admin_id, "Admin account created/updated via CLI")
    conn.commit()
    conn.close()
    print(f"[+] Admin ready: Phone: {phone} | Password: {password}")


if __name__ == "__main__":
    p = sys.argv[1] if len(sys.argv) > 1 else "9999999999"
    pw = sys.argv[2] if len(sys.argv) > 2 else "admin123"
    create_admin(p, pw)

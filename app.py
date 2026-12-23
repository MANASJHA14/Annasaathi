"""
app.py - Main Flask Application for AnnaSaathi.

Runs locally via Flask:
    python app.py
Conventions:
  - Integer whole rupees for all monetary values.
  - UTC ISO timestamps for storage; local formatting for display.
  - CSRF protection on all POST forms via security.py.
  - Server-side bilingual toggle (en/hi) via i18n.py.
"""
import hashlib
import os
import sqlite3
from datetime import date as _date, datetime, timedelta, timezone
from flask import Flask, abort, flash, g, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import i18n
import logic as lg
import security
import trust_score as ts

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "annasaathi.db")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")

app = Flask(__name__)
_sk = os.environ.get("SECRET_KEY")
if not _sk:
    import secrets as _sec
    _sk = _sec.token_hex(32)
    print("WARNING: SECRET_KEY env-var not set — using a one-time random key. Sessions will not survive a restart.", flush=True)
app.secret_key = _sk
del _sk

# Security and CSRF hooks
app.before_request(security.check_csrf)
app.jinja_env.globals["csrf_token"] = security.csrf_token
app.jinja_env.globals["t"] = lambda key, **kwargs: i18n.t(key, session.get("lang", "en"), **kwargs)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.template_filter("ist")
def format_ist(iso_ts):
    """Format a UTC ISO-8601 timestamp into readable IST display text."""
    if not iso_ts:
        return ""
    try:
        dt = lg.parse(iso_ts) + timedelta(hours=5, minutes=30)
        return dt.strftime("%d %b %Y, %I:%M %p IST")
    except Exception:
        return str(iso_ts)


def normalize_phone(phone_input):
    """Clean phone numbers: digits only, strips country code +91 or leading zero."""
    digits = "".join(ch for ch in str(phone_input) if ch.isdigit())
    if len(digits) >= 10:
        return digits[-10:]
    return digits


# -----------------------------------------------------------------------------
# Home & Language Routes
# -----------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/lang/<string:code>")
def set_lang(code):
    if code in ("en", "hi"):
        session["lang"] = code
        if "uid" in session:
            conn = get_db()
            conn.execute(
                "UPDATE users SET lang = ? WHERE id = ?",
                (code, session["uid"]),
            )
            conn.commit()
    return redirect(request.referrer or url_for("index"))


def _msp_lookup(conn):
    """Return dict mapping lower-case commodity prefix -> latest official integer MSP."""
    rows = conn.execute("SELECT commodity, msp FROM msp ORDER BY season ASC").fetchall()
    out = {}
    for r in rows:
        if r["msp"]:
            key = r["commodity"].strip().lower()
            out[key] = int(r["msp"])
            out[key.split()[0]] = int(r["msp"])
    return out


def _pair_stats(conn, uid, other_ids):
    """Return {other_id: {'confirmed': int, 'active': int, 'expired': int, 'total': int}} for uid."""
    stats = {oid: {"confirmed": 0, "active": 0, "expired": 0, "total": 0} for oid in other_ids if oid and oid != uid}
    if not uid or not stats:
        return stats
    rows = conn.execute(
        "SELECT farmer_id, buyer_id, status FROM deals WHERE farmer_id = ? OR buyer_id = ?",
        (uid, uid),
    ).fetchall()
    for r in rows:
        other = r["buyer_id"] if r["farmer_id"] == uid else r["farmer_id"]
        if other in stats:
            stats[other]["total"] += 1
            st = (r["status"] or "").lower()
            if st == "confirmed":
                stats[other]["confirmed"] += 1
            elif st == "expired":
                stats[other]["expired"] += 1
            else:
                stats[other]["active"] += 1
    return stats


@app.route("/listings")
def listings():
    conn = get_db()
    lg.sweep_expired(conn)
    q = request.args.get("q", "").strip()
    selected_crop = request.args.get("crop", "").strip()

    today = _date.today().isoformat()

    # Get distinct crops for the filter dropdown (exclude expired lots)
    crop_rows = conn.execute(
        "SELECT DISTINCT crop FROM listings WHERE status = 'open' AND expiry_date >= ? ORDER BY crop",
        (today,),
    ).fetchall()
    crops = [r["crop"] for r in crop_rows]

    query_sql = (
        "SELECT l.id, l.farmer_id, u.name AS farmer_name, u.fpo_name, l.crop, l.quantity_quintal, l.asking_price_per_quintal, l.expiry_date, l.status "
        "FROM listings l JOIN users u ON l.farmer_id = u.id "
        "WHERE l.status = 'open' AND l.expiry_date >= ?"
    )
    params = [today]

    if selected_crop:
        query_sql += " AND l.crop = ?"
        params.append(selected_crop)

    if q:
        query_sql += " AND (l.crop LIKE ? OR u.name LIKE ?)"
        params.append(f"%{q}%")
        params.append(f"%{q}%")

    query_sql += " ORDER BY l.id DESC"
    rows = conn.execute(query_sql, params).fetchall()

    # Precompute farmer trust scores, MSP benchmarks, and personal history
    deals_for_sc = lg.deals_for_score(conn)
    idx = ts.build_index(deals_for_sc)
    msp_map = _msp_lookup(conn)
    farmer_scores = {}
    for r in rows:
        fid = r["farmer_id"]
        if fid not in farmer_scores:
            ans, rec = lg.responsiveness(conn, fid)
            disp = lg.disputes_lost(conn, fid)
            s_info = ts.compute_trust_score(fid, idx, answered_24h=ans, received=rec, disputes_lost=disp)
            farmer_scores[fid] = round(s_info["score"], 1) if s_info["score"] is not None else None

    uid = session.get("uid")
    pair_history = _pair_stats(conn, uid, {r["farmer_id"] for r in rows}) if uid else {}
    my_listing_deals = {}
    if uid:
        for d_row in conn.execute(
            "SELECT id, listing_id, status FROM deals WHERE buyer_id = ? AND status IN ('Contacted', 'Proposed', 'Confirmed')",
            (uid,),
        ).fetchall():
            my_listing_deals[d_row["listing_id"]] = {"id": d_row["id"], "status": d_row["status"]}

    listings_out = []
    for r in rows:
        crop_key = r["crop"].strip().lower()
        msp_val = msp_map.get(crop_key) or msp_map.get(crop_key.split()[0])
        price_val = int(r["asking_price_per_quintal"])
        msp_diff = (price_val - msp_val) if msp_val else None
        listings_out.append({
            "id": r["id"],
            "farmer_id": r["farmer_id"],
            "farmer": r["farmer_name"],
            "farmer_trust": farmer_scores.get(r["farmer_id"]),
            "fpo_name": r["fpo_name"],
            "crop": r["crop"],
            "quantity": r["quantity_quintal"],
            "price": price_val,
            "msp": msp_val,
            "msp_diff": msp_diff,
            "expiry": r["expiry_date"],
            "prior": pair_history.get(r["farmer_id"]),
            "my_deal": my_listing_deals.get(r["id"]),
        })

    return render_template(
        "listings.html",
        listings=listings_out,
        crops=crops,
        selected_crop=selected_crop,
        query=q,
    )


import csv as _csv
_dealers_file = os.path.join(BASE_DIR, "data", "dealers.csv")
with open(_dealers_file, newline="", encoding="utf-8") as _f:
    _DEALERS_ALL = list(_csv.DictReader(_f))
_ALL_DISTRICTS = sorted({d["district"] for d in _DEALERS_ALL})

_ALLOWED_CROPS = {"Wheat", "Paddy (Common)", "Potato", "Onion", "Tomato"}

@app.route("/post-listing", methods=["GET", "POST"])
@security.login_required
def post_listing():
    if session.get("role") != "farmer":
        flash("Only registered farmers can post produce listings.", "error")
        return redirect(url_for("listings"))

    today = _date.today().isoformat()
    if request.method == "POST":
        crop = request.form.get("crop", "").strip()
        if crop not in _ALLOWED_CROPS:
            flash("Please select a valid crop from the list.", "error")
            return render_template("post_listing.html", form=request.form, today=today)
        try:
            quantity = float(request.form.get("quantity_quintal", 0))
            price = int(request.form.get("asking_price_per_quintal", 0))
        except (ValueError, TypeError):
            flash("Please enter valid positive numbers for quantity and price.", "error")
            return render_template("post_listing.html", form=request.form, today=today)

        expiry_date = request.form.get("expiry_date", "").strip()
        if quantity <= 0 or price <= 0 or not expiry_date:
            flash("All fields are required and must have positive values.", "error")
            return render_template("post_listing.html", form=request.form, today=today)
        if expiry_date < today:
            flash("Expiry date cannot be in the past.", "error")
            return render_template("post_listing.html", form=request.form, today=today)

        conn = get_db()
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        conn.execute(
            "INSERT INTO listings (farmer_id, crop, quantity_quintal, asking_price_per_quintal, expiry_date, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'open', ?)",
            (session["uid"], crop, quantity, price, expiry_date, now_utc),
        )
        conn.commit()
        flash(f"Your produce listing for {crop} has been published successfully!", "success")
        return redirect(url_for("listings"))

    return render_template("post_listing.html", form={}, today=today)


@app.route("/listing/<int:listing_id>/contact", methods=["POST"])
@security.login_required
def contact_listing_route(listing_id):
    if session.get("role") != "buyer":
        flash("Only registered buyers can contact sellers for produce lots.", "error")
        return redirect(url_for("listings"))

    conn = get_db()
    listing = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
    if not listing:
        flash("Listing not found.", "error")
        return redirect(url_for("listings"))
    if listing["status"] != "open":
        flash("This produce listing is no longer open.", "error")
        return redirect(url_for("listings"))
    if listing["expiry_date"] and listing["expiry_date"] < _date.today().isoformat():
        flash("This produce listing has expired.", "error")
        return redirect(url_for("listings"))

    buyer_id = session["uid"]
    farmer_id = listing["farmer_id"]

    if buyer_id == farmer_id:
        flash("You cannot contact your own listing.", "error")
        return redirect(url_for("listings"))

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

    try:
        with lg.tx(conn):
            existing_cr = conn.execute(
                "SELECT id FROM contact_requests WHERE listing_id = ? AND buyer_id = ?",
                (listing_id, buyer_id),
            ).fetchone()
            if not existing_cr:
                conn.execute(
                    "INSERT INTO contact_requests (listing_id, buyer_id, created_at) VALUES (?, ?, ?)",
                    (listing_id, buyer_id, now_utc),
                )

            deal = conn.execute(
                "SELECT id, status FROM deals WHERE listing_id = ? AND buyer_id = ?",
                (listing_id, buyer_id),
            ).fetchone()
            asking_total = int(listing["asking_price_per_quintal"] * listing["quantity_quintal"])
            if not deal:
                conn.execute(
                    "INSERT INTO deals (listing_id, farmer_id, buyer_id, status, proposed_value, contacted_at) "
                    "VALUES (?, ?, ?, 'Contacted', ?, ?)",
                    (listing_id, farmer_id, buyer_id, asking_total, now_utc),
                )
                flash("Contact initiated! A direct negotiation deal has been opened.", "success")
            elif deal["status"] == "Expired":
                conn.execute(
                    "UPDATE deals SET status = 'Contacted', proposed_value = ?, proposed_by = NULL, proposed_at = NULL, "
                    "contacted_at = ?, expired_at = NULL, blame = NULL, flagged = 0, flag_reason = NULL WHERE id = ?",
                    (asking_total, now_utc, deal["id"]),
                )
                lg.audit(conn, f"user:{buyer_id}", "reopen_deal", "deal", deal["id"], "Reopened after previous expiry")
                flash("Your previous negotiation had expired. A fresh negotiation has been reopened.", "success")
            else:
                flash("You already have an active negotiation for this lot.", "info")
    except Exception:
        flash("Could not open negotiation. Please try again.", "error")

    return redirect(url_for("my_deals"))


# -----------------------------------------------------------------------------
# Authentication & Privacy Routes (DPDP Compliant)
# -----------------------------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if "uid" in session:
        return redirect(url_for("index"))

    if request.method == "POST":
        role = request.form.get("role", "").strip()
        name = request.form.get("name", "").strip()
        phone_raw = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        fpo_name = request.form.get("fpo_name", "").strip() or None
        consent = request.form.get("consent")

        # Validation
        if role not in ("farmer", "buyer"):
            flash("Invalid account type selected.", "error")
            return render_template("register.html", form=request.form)
        if not name or len(name) > 100:
            flash("Please enter your full name (up to 100 characters).", "error")
            return render_template("register.html", form=request.form)
        phone = normalize_phone(phone_raw)
        if len(phone) != 10:
            flash("Please enter a valid 10-digit mobile number.", "error")
            return render_template("register.html", form=request.form)
        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return render_template("register.html", form=request.form)
        if not consent:
            flash("You must agree to the privacy notice to create an account.", "error")
            return render_template("register.html", form=request.form)

        # After validation, proceed with registration
        conn = get_db()
        existing = conn.execute("SELECT id FROM users WHERE phone = ?", (phone,)).fetchone()
        if existing:
            flash("This phone number is already registered. Please log in.", "error")
            return render_template("register.html", form=request.form)

        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        p_hash = generate_password_hash(password)
        cur = conn.execute(
            """INSERT INTO users (role, name, phone, password_hash, fpo_name, consent_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (role, name, phone, p_hash, fpo_name, now_utc, now_utc)
        )
        user_id = cur.lastrowid
        conn.commit()

        # Log in new user
        session["uid"] = user_id
        session["role"] = role
        session["name"] = name
        session["lang"] = "en"

        flash("Account created.", "success")
        return redirect(url_for("index"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "uid" in session:
        return redirect(url_for("index"))

    if request.method == "POST":
        phone_raw = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        phone = normalize_phone(phone_raw)

        conn = get_db()
        rate_key = f"login:{phone or request.remote_addr}"
        if lg.too_many_attempts(conn, rate_key):
            flash("Too many failed login attempts. Please wait 5 minutes before trying again.", "error")
            return render_template("login.html"), 429

        user = conn.execute("SELECT * FROM users WHERE phone = ? AND deleted_at IS NULL", (phone,)).fetchone()
        if not user or not check_password_hash(user["password_hash"], password):
            lg.record_attempt(conn, rate_key)
            conn.commit()
            flash("Incorrect phone number or password.", "error")
            return render_template("login.html")

        # Session setup on successful login
        session["uid"] = user["id"]
        session["role"] = user["role"]
        session["name"] = user["name"]
        session["lang"] = user["lang"] or "en"

        flash("Signed in.", "success")
        return redirect(url_for("index"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Signed out.", "info")
    return redirect(url_for("index"))


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/delete-account", methods=["POST"])
@security.login_required
def delete_account_route():
    conn = get_db()
    uid = session["uid"]
    try:
        lg.delete_account(conn, uid)
        session.clear()
        flash("Account deleted.", "info")
    except lg.DealError as e:
        flash(str(e), "error")
    return redirect(url_for("index"))


# -----------------------------------------------------------------------------
# Price, Dealer & Marketplace Routes
# -----------------------------------------------------------------------------
@app.route("/prices")
def prices():
    conn = get_db()
    q = request.args.get("q", "").strip()
    selected_commodity = request.args.get("commodity", "").strip()

    # Get distinct commodities for the filter dropdown
    commodities = [
        r["commodity"]
        for r in conn.execute("SELECT DISTINCT commodity FROM mandi_prices ORDER BY commodity").fetchall()
    ]

    where_sql = " WHERE 1=1"
    params = []

    if selected_commodity:
        where_sql += " AND commodity = ?"
        params.append(selected_commodity)

    if q:
        where_sql += " AND (market LIKE ? OR commodity LIKE ?)"
        params.append(f"%{q}%")
        params.append(f"%{q}%")

    total_count = conn.execute(f"SELECT COUNT(*) FROM mandi_prices{where_sql}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT market, commodity, date, modal_price FROM mandi_prices{where_sql} ORDER BY date DESC LIMIT 60",
        params,
    ).fetchall()

    prices_list = [
        {
            "market": r["market"],
            "commodity": r["commodity"],
            "date": r["date"],
            "price": int(r["modal_price"]) if r["modal_price"] is not None else 0,
        }
        for r in rows
    ]

    target_commodity = selected_commodity or (prices_list[0]["commodity"] if prices_list else "Wheat")

    # Latest modal price specifically for the benchmark commodity
    if not selected_commodity and prices_list:
        latest_price = prices_list[0]["price"]
    else:
        latest_row = conn.execute(
            "SELECT modal_price FROM mandi_prices WHERE commodity = ? ORDER BY date DESC LIMIT 1",
            (target_commodity,),
        ).fetchone()
        if latest_row and latest_row["modal_price"] is not None:
            latest_price = int(latest_row["modal_price"])
        else:
            latest_price = prices_list[0]["price"] if prices_list else 2400

    # Check official MSP from msp table
    clean_target = target_commodity.split()[0]
    msp_row = conn.execute(
        "SELECT msp FROM msp WHERE commodity LIKE ? ORDER BY season DESC LIMIT 1",
        (f"%{clean_target}%",)
    ).fetchone()

    if msp_row and msp_row["msp"]:
        calculated_msp = int(msp_row["msp"])
    else:
        calculated_msp = None

    shelf_row = conn.execute(
        "SELECT shelf_life_days FROM shelf_life WHERE commodity = ?",
        (target_commodity,),
    ).fetchone()
    shelf_life_days = int(shelf_row["shelf_life_days"]) if shelf_row else None
    perishable_override = shelf_life_days is not None and shelf_life_days <= 7

    recommendation = lg.recommend_action(latest_price, calculated_msp, shelf_life_days=shelf_life_days)
    today = _date.today().isoformat()
    open_lots_count = conn.execute(
        "SELECT COUNT(*) FROM listings WHERE status = 'open' AND crop = ? AND expiry_date >= ?",
        (target_commodity, today),
    ).fetchone()[0]

    return render_template(
        "prices.html",
        prices=prices_list,
        total_count=total_count,
        commodities=commodities,
        selected_commodity=selected_commodity,
        query=q,
        msp=calculated_msp,
        latest_commodity_price=latest_price,
        recommendation=recommendation,
        target_commodity=target_commodity,
        perishable_override=perishable_override,
        shelf_life_days=shelf_life_days,
        open_lots_count=open_lots_count,
    )


@app.route("/dealers")
def dealers():
    """Dealer directory. Supports ?q= free-text search and ?district= exact filter."""
    q = request.args.get("q", "").strip()
    selected_district = request.args.get("district", "").strip()
    result = _DEALERS_ALL
    if q:
        q_lower = q.lower()
        result = [
            d for d in result
            if q_lower in d["name"].lower()
            or q_lower in d.get("address", "").lower()
            or q_lower in d.get("district", "").lower()
        ]
    if selected_district:
        result = [d for d in result if d["district"].lower() == selected_district.lower()]

    conn = get_db()
    notice_rows = conn.execute(
        "SELECT dealer_id, "
        "COUNT(*) AS total_notices, "
        "SUM(CASE WHEN status IN ('open', 'unresolved') THEN 1 ELSE 0 END) AS active_notices "
        "FROM quality_notices WHERE dealer_id IS NOT NULL GROUP BY dealer_id"
    ).fetchall()
    notice_map = {r["dealer_id"]: {"total": r["total_notices"], "active": r["active_notices"]} for r in notice_rows}

    dealers_enriched = []
    for d in result:
        did = int(d.get("id", 0)) if d.get("id") else 0
        stats = notice_map.get(did, {"total": 0, "active": 0})
        dealer_trust = max(20, 100 - (stats["active"] * 20) - ((stats["total"] - stats["active"]) * 5))
        dealers_enriched.append({
            **d,
            "agri_trust_score": dealer_trust,
            "total_notices": stats["total"],
            "active_notices": stats["active"]
        })

    return render_template(
        "dealers.html",
        dealers=dealers_enriched,
        districts=_ALL_DISTRICTS,
        query=q,
        selected_district=selected_district,
    )


@app.route("/my-deals")
@security.login_required
def my_deals():
    uid = session["uid"]
    conn = get_db()
    lg.sweep_expired(conn)
    rows = conn.execute(
        "SELECT d.id, d.status, d.proposed_value, d.proposed_by, d.proposed_at, d.contacted_at, d.agreed_value, d.window_days, d.blame, "
        "d.farmer_id, d.buyer_id, u_f.name AS farmer, u_f.phone AS farmer_phone, "
        "u_b.name AS buyer, u_b.phone AS buyer_phone, l.crop, l.quantity_quintal, l.asking_price_per_quintal "
        "FROM deals d "
        "JOIN users u_f ON d.farmer_id = u_f.id "
        "JOIN users u_b ON d.buyer_id = u_b.id "
        "JOIN listings l ON d.listing_id = l.id "
        "WHERE d.farmer_id = ? OR d.buyer_id = ? ORDER BY d.id DESC",
        (uid, uid),
    ).fetchall()

    deals_for_sc = lg.deals_for_score(conn)
    idx = ts.build_index(deals_for_sc)
    user_scores = {}
    other_ids = set()
    for r in rows:
        other_ids.add(r["buyer_id"] if r["farmer_id"] == uid else r["farmer_id"])
        for u_id in (r["farmer_id"], r["buyer_id"]):
            if u_id not in user_scores:
                ans, rec = lg.responsiveness(conn, u_id)
                disp = lg.disputes_lost(conn, u_id)
                s_info = ts.compute_trust_score(u_id, idx, answered_24h=ans, received=rec, disputes_lost=disp)
                user_scores[u_id] = round(s_info["score"], 1) if s_info["score"] is not None else None

    pair_history = _pair_stats(conn, uid, other_ids)
    now_dt = lg.now_()
    deals = []
    for r in rows:
        active_val = r["agreed_value"] if r["agreed_value"] else r["proposed_value"]
        qty = float(r["quantity_quintal"] or 0)
        unit_rate = int(round(active_val / qty)) if active_val and qty > 0 else None

        st_low = (r["status"] or "").lower()
        win_days = int(r["window_days"] or lg.DEAL_WINDOW_DAYS)
        your_turn = (st_low == "contacted") or (st_low == "proposed" and r["proposed_by"] != uid)
        days_left = None
        if st_low in ("contacted", "proposed"):
            ref_ts = r["proposed_at"] or r["contacted_at"]
            if ref_ts:
                elapsed = (now_dt - lg.parse(ref_ts)).days
                days_left = max(0, win_days - elapsed)

        counterparty_id = r["buyer_id"] if r["farmer_id"] == uid else r["farmer_id"]
        deals.append({
            "id": r["id"],
            "status": r["status"],
            "proposed": r["proposed_value"],
            "proposed_by": r["proposed_by"],
            "agreed": r["agreed_value"],
            "unit_rate": unit_rate,
            "asking_rate": int(r["asking_price_per_quintal"]),
            "window_days": win_days,
            "blame": r["blame"],
            "your_turn": your_turn,
            "days_left": days_left,
            "pair": pair_history.get(counterparty_id),
            "farmer_id": r["farmer_id"],
            "buyer_id": r["buyer_id"],
            "farmer": r["farmer"],
            "farmer_trust": user_scores.get(r["farmer_id"]),
            "buyer": r["buyer"],
            "buyer_trust": user_scores.get(r["buyer_id"]),
            "farmer_phone": r["farmer_phone"] if r["status"] == "Confirmed" else None,
            "buyer_phone": r["buyer_phone"] if r["status"] == "Confirmed" else None,
            "crop": r["crop"],
            "quantity": r["quantity_quintal"],
        })
    return render_template("my_deals.html", deals=deals)


@app.route("/deal/<int:deal_id>")
@security.login_required
def deal_detail(deal_id):
    uid = session["uid"]
    role = session.get("role")
    conn = get_db()
    lg.sweep_expired(conn)

    row = conn.execute(
        "SELECT d.*, u_f.name AS farmer_name, u_f.phone AS farmer_phone, "
        "u_b.name AS buyer_name, u_b.phone AS buyer_phone, "
        "l.crop, l.quantity_quintal, l.asking_price_per_quintal, l.created_at AS listing_created_at, l.expiry_date "
        "FROM deals d "
        "JOIN users u_f ON d.farmer_id = u_f.id "
        "JOIN users u_b ON d.buyer_id = u_b.id "
        "JOIN listings l ON d.listing_id = l.id "
        "WHERE d.id = ?",
        (deal_id,),
    ).fetchone()

    if not row:
        flash("Deal not found.", "error")
        return redirect(url_for("my_deals"))

    if role != "admin" and uid not in (row["farmer_id"], row["buyer_id"]):
        flash("You do not have permission to view this deal.", "error")
        return redirect(url_for("my_deals"))

    deals_for_sc = lg.deals_for_score(conn)
    idx = ts.build_index(deals_for_sc)
    trust_map = {}
    for u_id in (row["farmer_id"], row["buyer_id"]):
        ans, rec = lg.responsiveness(conn, u_id)
        disp = lg.disputes_lost(conn, u_id)
        s_info = ts.compute_trust_score(u_id, idx, answered_24h=ans, received=rec, disputes_lost=disp)
        trust_map[u_id] = round(s_info["score"], 1) if s_info["score"] is not None else None

    qty = float(row["quantity_quintal"] or 0)
    asking_rate = int(row["asking_price_per_quintal"] or 0)
    asking_total = int(round(qty * asking_rate))
    active_val = row["agreed_value"] if row["agreed_value"] else row["proposed_value"]
    unit_rate = int(round(active_val / qty)) if active_val and qty > 0 else None

    m_row = conn.execute(
        "SELECT modal_price, market, date FROM mandi_prices WHERE commodity LIKE ? ORDER BY date DESC LIMIT 1",
        (f"%{row['crop']}%",),
    ).fetchone()

    st_low = (row["status"] or "").lower()
    win_days = int(row["window_days"] or lg.DEAL_WINDOW_DAYS)
    your_turn = (uid in (row["farmer_id"], row["buyer_id"])) and (
        (st_low == "contacted") or (st_low == "proposed" and row["proposed_by"] != uid)
    )
    days_left = None
    if st_low in ("contacted", "proposed"):
        ref_ts = row["proposed_at"] or row["contacted_at"]
        if ref_ts:
            days_left = max(0, win_days - (lg.now_() - lg.parse(ref_ts)).days)

    proposer_name = None
    if row["proposed_by"] == row["farmer_id"]:
        proposer_name = row["farmer_name"]
    elif row["proposed_by"] == row["buyer_id"]:
        proposer_name = row["buyer_name"]

    # Build chronological lifecycle timeline from start to current state/outcome
    timeline = [
        {
            "state": "done",
            "title": "Produce lot listed",
            "at": row["listing_created_at"],
            "detail": f"{row['farmer_name']} listed {row['quantity_quintal']} qt of {row['crop']} at ₹{asking_rate:,}/qt (asking ₹{asking_total:,}).",
        },
        {
            "state": "done",
            "title": "Negotiation opened",
            "at": row["contacted_at"],
            "detail": f"{row['buyer_name']} contacted the seller and started the {win_days}-day confirmation window.",
        },
    ]

    if row["proposed_value"]:
        rate_txt = f" (₹{int(round(row['proposed_value'] / qty)):,}/qt)" if qty > 0 else ""
        timeline.append({
            "state": "done",
            "title": "Latest offer submitted",
            "at": row["proposed_at"],
            "detail": f"{proposer_name or 'Participant'} proposed ₹{row['proposed_value']:,}{rate_txt}.",
        })

    if st_low == "confirmed":
        rate_txt = f" (₹{unit_rate:,}/qt)" if unit_rate else ""
        timeline.append({
            "state": "done",
            "title": "Deal confirmed & contacts unlocked",
            "at": row["confirmed_at"],
            "detail": f"Both sides agreed on ₹{row['agreed_value']:,}{rate_txt}. Phone numbers are now visible to arrange pickup.",
        })
    elif st_low == "expired":
        blame_map = {
            "farmer": f"{row['farmer_name']} (Farmer) did not respond before the {win_days}-day deadline.",
            "buyer": f"{row['buyer_name']} (Buyer) did not confirm before the {win_days}-day deadline.",
            "both": f"Neither side submitted a price proposal within {win_days} days.",
        }
        timeline.append({
            "state": "danger" if row["blame"] else "neutral",
            "title": f"{win_days}-day window expired" if row["blame"] else "Lot sold to another buyer",
            "at": row["expired_at"],
            "detail": blame_map.get(row["blame"], "This lot was confirmed with another buyer before this offer was accepted."),
        })
    else:
        wait_who = "Your turn to accept or counter" if your_turn else f"Waiting for {row['buyer_name'] if row['proposed_by'] == row['farmer_id'] else row['farmer_name']} to respond"
        timeline.append({
            "state": "active",
            "title": "Awaiting confirmation",
            "at": None,
            "detail": f"{wait_who} ({days_left} days left in the {win_days}-day window)." if days_left is not None else wait_who,
        })

    dispute_rows = conn.execute(
        "SELECT d.*, u.name AS raised_by_name, u_ag.name AS against_name "
        "FROM disputes d "
        "LEFT JOIN users u ON d.raised_by = u.id "
        "LEFT JOIN users u_ag ON d.resolved_against = u_ag.id "
        "WHERE d.deal_id = ? ORDER BY d.id DESC",
        (deal_id,),
    ).fetchall()
    for disp_r in dispute_rows:
        timeline.append({
            "state": "danger",
            "title": f"Dispute {disp_r['status']}",
            "at": disp_r["resolved_at"],
            "detail": f"Reason: {disp_r['reason']}" + (f" (Penalty applied to {disp_r['against_name']})" if disp_r["against_name"] else ""),
        })

    audit_rows = conn.execute(
        "SELECT action, note, at FROM admin_actions WHERE target_type = 'deal' AND target_id = ? ORDER BY id ASC",
        (deal_id,),
    ).fetchall()
    for a in audit_rows:
        timeline.append({
            "state": "neutral",
            "title": f"Moderation: {a['action'].replace('_', ' ')}",
            "at": a["at"],
            "detail": a["note"] or "Reviewed by platform moderation.",
        })

    return render_template(
        "deal_detail.html",
        deal=row,
        farmer_trust=trust_map.get(row["farmer_id"]),
        buyer_trust=trust_map.get(row["buyer_id"]),
        asking_total=asking_total,
        unit_rate=unit_rate,
        mandi_ref=m_row,
        your_turn=your_turn,
        days_left=days_left,
        proposer_name=proposer_name,
        timeline=timeline,
    )


@app.route("/deal/<int:deal_id>/propose", methods=["POST"])
@security.login_required
def propose_deal_route(deal_id):
    try:
        value = int(request.form.get("value", 0))
        if value <= 0:
            raise ValueError()
    except (ValueError, TypeError):
        flash("Enter a valid whole-rupee amount.", "error")
        dest = url_for("deal_detail", deal_id=deal_id) if request.form.get("next") == "detail" else url_for("my_deals")
        return redirect(dest)

    window_raw = request.form.get("window_days", "").strip()
    window_days = None
    if window_raw:
        try:
            window_days = int(window_raw)
        except (ValueError, TypeError):
            flash("Select a valid confirmation window (1 to 7 days).", "error")
            dest = url_for("deal_detail", deal_id=deal_id) if request.form.get("next") == "detail" else url_for("my_deals")
            return redirect(dest)

    conn = get_db()
    try:
        lg.propose_deal(conn, deal_id, session["uid"], value, window_days=window_days)
        if window_days:
            flash(f"Offer of ₹{value:,} sent ({window_days}-day deadline).", "success")
        else:
            flash(f"Offer of ₹{value:,} sent.", "success")
    except lg.DealError as e:
        flash(str(e), "error")
    dest = url_for("deal_detail", deal_id=deal_id) if request.form.get("next") == "detail" else url_for("my_deals")
    return redirect(dest)


@app.route("/deal/<int:deal_id>/accept", methods=["POST"])
@security.login_required
def accept_deal_route(deal_id):
    conn = get_db()
    try:
        deal_info = conn.execute(
            "SELECT d.listing_id, l.crop, l.quantity_quintal "
            "FROM deals d LEFT JOIN listings l ON d.listing_id = l.id WHERE d.id = ?",
            (deal_id,),
        ).fetchone()

        quantity = float(deal_info["quantity_quintal"]) if deal_info and deal_info["quantity_quintal"] else None
        mandi_modal = None
        if deal_info and deal_info["crop"]:
            m_row = conn.execute(
                "SELECT modal_price FROM mandi_prices WHERE commodity LIKE ? ORDER BY date DESC LIMIT 1",
                (f"%{deal_info['crop']}%",),
            ).fetchone()
            if m_row and m_row["modal_price"]:
                mandi_modal = float(m_row["modal_price"])

        agreed = lg.accept_deal(
            conn,
            deal_id,
            session["uid"],
            quantity_quintal=quantity,
            mandi_modal=mandi_modal,
        )
        flash(f"Deal Confirmed! Agreed price: ₹{agreed:,}.", "success")
    except lg.DealError as e:
        flash(str(e), "error")
    dest = url_for("deal_detail", deal_id=deal_id) if request.form.get("next") == "detail" else url_for("my_deals")
    return redirect(dest)


@app.route("/report-input", methods=["GET", "POST"])
@security.login_required
def report_input():
    conn = get_db()
    if request.method == "POST":

        dealer_id_raw = request.form.get("dealer_id")
        dealer_name_free = request.form.get("dealer_name_free", "").strip() or None
        manufacturer = request.form.get("manufacturer", "").strip()
        product = request.form.get("product", "").strip()
        invoice_no = request.form.get("invoice_no", "").strip()
        batch_no = request.form.get("batch_no", "").strip()
        complaint = request.form.get("complaint", "").strip()

        if not manufacturer or not product or not invoice_no or not batch_no:
            flash("Manufacturer, product, invoice number, and batch number are mandatory.", "error")
            return redirect(url_for("report_input"))

        evidence_path = "text_evidence"
        evidence_hash = hashlib.sha256(f"{invoice_no}:{batch_no}:{manufacturer}:{complaint}".encode()).hexdigest()

        uploaded = request.files.get("evidence")
        if uploaded and uploaded.filename:
            try:
                saved_name, evidence_hash = lg.save_image(uploaded.read(), UPLOAD_DIR)
                evidence_path = saved_name
            except lg.UploadError as e:
                flash(str(e), "error")
                return redirect(url_for("report_input"))

        dealer_id = None
        if dealer_id_raw and dealer_id_raw != "other":
            try:
                dealer_id = int(dealer_id_raw)
            except ValueError:
                pass

        token, token_expires_at = lg.new_notice_token()
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

        cur = conn.execute(
            """INSERT INTO quality_notices
               (farmer_id, dealer_id, dealer_name_free, manufacturer, product, invoice_no, batch_no, evidence_path, evidence_sha256, token, token_expires_at, created_at, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')""",
            (session["uid"], dealer_id, dealer_name_free, manufacturer, product, invoice_no, batch_no, evidence_path, evidence_hash, token, token_expires_at, now_utc),
        )
        notice_id = cur.lastrowid
        conn.commit()

        flash("Quality Grievance Notice generated successfully! See your official printable memorandum below.", "success")
        return redirect(url_for("view_notice", notice_id=notice_id))

    # Load dealers for the dropdown and user's own filed notices
    lg.sweep_notices(conn)
    dealers = conn.execute("SELECT id, name, district FROM dealers ORDER BY district, name").fetchall()
    my_notices = conn.execute(
        "SELECT q.*, d.name AS dealer_name "
        "FROM quality_notices q LEFT JOIN dealers d ON q.dealer_id = d.id "
        "WHERE q.farmer_id = ? ORDER BY q.id DESC",
        (session["uid"],),
    ).fetchall()
    preselected_dealer_id = request.args.get("dealer_id", type=int)
    return render_template(
        "report_input.html",
        dealers=dealers,
        preselected_dealer_id=preselected_dealer_id,
        my_notices=my_notices,
    )


def _notice_authorized(notice, token):
    uid = session.get("uid")
    role = session.get("role")
    has_valid_token = bool(token and notice["token"] == token and lg.token_valid(notice))
    allowed = (uid == notice["farmer_id"]) or (role == "admin") or has_valid_token
    return allowed, has_valid_token


@app.route("/notice/<int:notice_id>")
def view_notice(notice_id):
    conn = get_db()
    lg.sweep_notices(conn)
    conn.commit()
    notice = conn.execute("SELECT * FROM quality_notices WHERE id = ?", (notice_id,)).fetchone()
    if not notice:
        flash("Quality notice not found.", "error")
        return redirect(url_for("dealers"))

    token = request.args.get("token", "").strip()
    allowed, has_valid_token = _notice_authorized(notice, token)
    if not allowed:
        flash("You do not have permission to view this notice.", "error")
        return redirect(url_for("index"))

    farmer = conn.execute("SELECT name FROM users WHERE id = ?", (notice["farmer_id"],)).fetchone()
    farmer_name = farmer["name"] if farmer else f"Farmer #{notice['farmer_id']}"

    dealer_name = notice["dealer_name_free"] or "Unlisted Merchant"
    if notice["dealer_id"]:
        d_row = conn.execute("SELECT name, district FROM dealers WHERE id = ?", (notice["dealer_id"],)).fetchone()
        if d_row:
            dealer_name = f"{d_row['name']} ({d_row['district']})"

    ev_name = os.path.basename(notice["evidence_path"] or "")
    has_image_evidence = bool(
        ev_name
        and notice["evidence_path"] != "text_evidence"
        and os.path.isfile(os.path.join(UPLOAD_DIR, ev_name))
    )

    return render_template(
        "notice.html",
        notice=notice,
        farmer_name=farmer_name,
        dealer_name=dealer_name,
        has_valid_token=has_valid_token,
        token=token,
        has_image_evidence=has_image_evidence,
    )


@app.route("/notice/<int:notice_id>/evidence")
def notice_evidence(notice_id):
    conn = get_db()
    notice = conn.execute("SELECT * FROM quality_notices WHERE id = ?", (notice_id,)).fetchone()
    if not notice:
        abort(404)
    token = request.args.get("token", "").strip()
    allowed, _ = _notice_authorized(notice, token)
    if not allowed:
        abort(403)
    ev_name = os.path.basename(notice["evidence_path"] or "")
    if not ev_name or notice["evidence_path"] == "text_evidence" or not os.path.isfile(os.path.join(UPLOAD_DIR, ev_name)):
        abort(404)
    return send_from_directory(UPLOAD_DIR, ev_name)


@app.route("/notice/<int:notice_id>/reply", methods=["POST"])
def notice_dealer_reply(notice_id):
    conn = get_db()
    lg.sweep_notices(conn)
    notice = conn.execute("SELECT * FROM quality_notices WHERE id = ?", (notice_id,)).fetchone()
    if not notice:
        flash("Quality notice not found.", "error")
        return redirect(url_for("dealers"))

    token = request.form.get("token", "").strip()
    if not token or notice["token"] != token or not lg.token_valid(notice):
        flash("Invalid or expired dealer response token.", "error")
        return redirect(url_for("index"))

    if notice["status"] != "open":
        flash("This notice has already been closed or responded to.", "info")
        return redirect(url_for("view_notice", notice_id=notice_id, token=token))

    response_text = request.form.get("dealer_response", "").strip()
    if not response_text or len(response_text) < 5:
        flash("Please enter a clear response (at least 5 characters).", "error")
        return redirect(url_for("view_notice", notice_id=notice_id, token=token))

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute(
        "UPDATE quality_notices SET dealer_response = ?, response_source = 'dealer_link', responded_at = ?, status = 'responded' WHERE id = ?",
        (response_text, now_utc, notice_id),
    )
    lg.audit(conn, f"dealer_token:{notice_id}", "dealer_reply", "quality_notice", notice_id, "Responded via 48h token link")
    conn.commit()
    flash("Your response has been recorded on the quality notice.", "success")
    return redirect(url_for("view_notice", notice_id=notice_id, token=token))


@app.route("/trust/<int:user_id>")
def trust_view(user_id):
    conn = get_db()
    lg.sweep_expired(conn)
    target_user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not target_user:
        flash("User profile not found.", "error")
        return redirect(url_for("index"))

    deals = lg.deals_for_score(conn)
    idx = ts.build_index(deals)
    ans, rec = lg.responsiveness(conn, user_id)
    disp = lg.disputes_lost(conn, user_id)
    score_info = ts.compute_trust_score(user_id, idx, answered_24h=ans, received=rec, disputes_lost=disp)
    score_val = round(score_info["score"], 1) if score_info["score"] is not None else None

    # Personal deal history between logged-in viewer and target_user
    viewer_id = session.get("uid")
    pair_deals = []
    pair_summary = None
    if viewer_id and viewer_id != user_id:
        pair_rows = conn.execute(
            "SELECT d.id, d.status, d.proposed_value, d.agreed_value, d.contacted_at, d.confirmed_at, d.blame, l.crop, l.quantity_quintal "
            "FROM deals d JOIN listings l ON d.listing_id = l.id "
            "WHERE (d.farmer_id = ? AND d.buyer_id = ?) OR (d.farmer_id = ? AND d.buyer_id = ?) "
            "ORDER BY d.id DESC",
            (viewer_id, user_id, user_id, viewer_id),
        ).fetchall()
        confirmed_n = sum(1 for r in pair_rows if r["status"] == "Confirmed")
        active_n = sum(1 for r in pair_rows if r["status"] in ("Contacted", "Proposed"))
        expired_n = sum(1 for r in pair_rows if r["status"] == "Expired")
        total_val = sum((r["agreed_value"] or 0) for r in pair_rows if r["status"] == "Confirmed")
        pair_summary = {
            "total": len(pair_rows),
            "confirmed": confirmed_n,
            "active": active_n,
            "expired": expired_n,
            "total_value": total_val,
        }
        pair_deals = pair_rows

    # Target user's recent public deal track record (names/crops/amounts, no phone numbers)
    history_rows = conn.execute(
        "SELECT d.id, d.status, d.proposed_value, d.agreed_value, d.contacted_at, d.confirmed_at, d.blame, "
        "d.farmer_id, d.buyer_id, u_f.name AS farmer_name, u_b.name AS buyer_name, l.crop, l.quantity_quintal "
        "FROM deals d "
        "JOIN users u_f ON d.farmer_id = u_f.id "
        "JOIN users u_b ON d.buyer_id = u_b.id "
        "JOIN listings l ON d.listing_id = l.id "
        "WHERE (d.farmer_id = ? OR d.buyer_id = ?) AND d.status IN ('Confirmed', 'Expired') "
        "ORDER BY d.id DESC LIMIT 10",
        (user_id, user_id),
    ).fetchall()

    # Enrich voucher IDs with trader names
    voucher_ids = [v["id"] for v in score_info.get("vouchers", [])]
    name_map = {}
    if voucher_ids:
        placeholders = ",".join(["?"] * len(voucher_ids))
        for u in conn.execute(f"SELECT id, name, role FROM users WHERE id IN ({placeholders})", voucher_ids).fetchall():
            name_map[u["id"]] = {"name": u["name"], "role": u["role"]}
    vouchers_enriched = [
        {
            **v,
            "name": name_map.get(v["id"], {}).get("name", f"Trader #{v['id']}"),
            "role": name_map.get(v["id"], {}).get("role", "trader"),
        }
        for v in score_info.get("vouchers", [])
    ]

    return render_template(
        "trust.html",
        target_user=target_user,
        score_info=score_info,
        score_val=score_val,
        disputes_lost=disp,
        ans=ans,
        rec=rec,
        pair_summary=pair_summary,
        pair_deals=pair_deals,
        history_rows=history_rows,
        vouchers_enriched=vouchers_enriched,
    )


@app.route("/admin")
@security.role_required("admin")
def admin_queue():
    conn = get_db()
    lg.sweep_expired(conn)
    lg.sweep_notices(conn)

    flagged_deals = conn.execute(
        "SELECT d.*, u_f.name AS farmer, u_b.name AS buyer, l.crop, l.quantity_quintal "
        "FROM deals d "
        "JOIN users u_f ON d.farmer_id = u_f.id "
        "JOIN users u_b ON d.buyer_id = u_b.id "
        "LEFT JOIN listings l ON d.listing_id = l.id "
        "WHERE d.flagged = 1 ORDER BY d.id DESC"
    ).fetchall()

    notices = conn.execute(
        "SELECT q.*, u.name AS farmer_name, d.name AS dealer_name "
        "FROM quality_notices q "
        "JOIN users u ON q.farmer_id = u.id "
        "LEFT JOIN dealers d ON q.dealer_id = d.id "
        "ORDER BY q.id DESC"
    ).fetchall()

    audit_logs = conn.execute(
        "SELECT * FROM admin_actions ORDER BY id DESC LIMIT 20"
    ).fetchall()

    today = _date.today().isoformat()
    stats = {
        "open_listings": conn.execute("SELECT COUNT(*) FROM listings WHERE status = 'open' AND expiry_date >= ?", (today,)).fetchone()[0],
        "flagged_pending": len(flagged_deals),
        "open_notices": sum(1 for n in notices if n["status"] in ("open", "unresolved")),
        "confirmed_deals": conn.execute("SELECT COUNT(*) FROM deals WHERE status = 'Confirmed'").fetchone()[0],
    }

    return render_template(
        "admin.html",
        flagged_deals=flagged_deals,
        notices=notices,
        audit_logs=audit_logs,
        stats=stats,
    )


@app.route("/admin/deal/<int:deal_id>/clear", methods=["POST"])
@security.role_required("admin")
def admin_clear_deal_flag(deal_id):
    conn = get_db()
    deal = conn.execute("SELECT id, flag_reason FROM deals WHERE id = ?", (deal_id,)).fetchone()
    if not deal:
        flash("Deal not found.", "error")
        return redirect(url_for("admin_queue"))
    conn.execute("UPDATE deals SET flagged = 0, flag_reason = NULL WHERE id = ?", (deal_id,))
    lg.audit(conn, f"admin:{session['uid']}", "clear_deal_flag", "deal", deal_id, f"Cleared {deal['flag_reason']}")
    conn.commit()
    flash(f"Flag on Deal #{deal_id} has been cleared.", "success")
    return redirect(url_for("admin_queue"))


@app.route("/admin/deal/<int:deal_id>/dispute", methods=["POST"])
@security.role_required("admin")
def admin_record_dispute(deal_id):
    against_role = request.form.get("against", "").strip()
    reason = request.form.get("reason", "").strip() or "Administrative review upheld dispute"
    conn = get_db()
    deal = conn.execute("SELECT id, farmer_id, buyer_id FROM deals WHERE id = ?", (deal_id,)).fetchone()
    if not deal or against_role not in ("farmer", "buyer"):
        flash("Invalid dispute selection.", "error")
        return redirect(url_for("admin_queue"))

    target_uid = deal["farmer_id"] if against_role == "farmer" else deal["buyer_id"]
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute(
        "INSERT INTO disputes (deal_id, raised_by, reason, status, resolved_against, resolved_at) VALUES (?, ?, ?, 'resolved', ?, ?)",
        (deal_id, session["uid"], reason, target_uid, now_utc),
    )
    conn.execute("UPDATE deals SET flagged = 0 WHERE id = ?", (deal_id,))
    lg.audit(conn, f"admin:{session['uid']}", "resolve_dispute", "deal", deal_id, f"against={against_role} ({target_uid})")
    conn.commit()
    flash(f"Dispute recorded for Deal #{deal_id} against {against_role} (-10 AgriTrust pts).", "info")
    return redirect(url_for("admin_queue"))


@app.route("/admin/fast-forward", methods=["POST"])
@security.role_required("admin")
def admin_fast_forward():
    try:
        hours = int(request.form.get("hours", 24))
    except (ValueError, TypeError):
        hours = 24

    lg.fast_forward(hours)
    conn = get_db()
    expired_deals = lg.sweep_expired(conn)
    expired_notices = lg.sweep_notices(conn)
    conn.commit()

    flash(f"Simulation fast-forwarded by +{hours} hours. Expired {expired_deals} deal(s) and {expired_notices} notice(s).", "info")
    return redirect(url_for("admin_queue"))


@app.route("/admin/notice/<int:notice_id>/status", methods=["POST"])
@security.role_required("admin")
def admin_update_notice_status(notice_id):
    new_status = request.form.get("status", "").strip()
    if new_status not in ("closed", "responded", "open", "unresolved"):
        flash("Invalid status update.", "error")
        return redirect(url_for("admin_queue"))

    conn = get_db()
    notice = conn.execute("SELECT id FROM quality_notices WHERE id = ?", (notice_id,)).fetchone()
    if not notice:
        flash("Notice not found.", "error")
        return redirect(url_for("admin_queue"))

    conn.execute("UPDATE quality_notices SET status = ? WHERE id = ?", (new_status, notice_id))
    lg.audit(conn, f"admin:{session['uid']}", "update_notice_status", "quality_notice", notice_id, f"status={new_status}")
    conn.commit()
    flash(f"Notice AS-QN-{notice_id} marked as {new_status}.", "success")
    return redirect(url_for("admin_queue"))


# -----------------------------------------------------------------------------
# Error Handlers
# -----------------------------------------------------------------------------
@app.errorhandler(400)
def bad_request(e):
    return render_template("base.html", error_title="400 Bad Request", error_message="Security validation failed or missing form token. Please reload and try again."), 400


@app.errorhandler(403)
def forbidden(e):
    return render_template("base.html", error_title="403 Access Forbidden", error_message="You do not have permission to access this resource."), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("base.html", error_title="404 Page Not Found", error_message="The page you requested does not exist."), 404


@app.errorhandler(500)
def server_error(e):
    return render_template("base.html", error_title="500 Server Error", error_message="An unexpected error occurred. Please try again later."), 500


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1", host="127.0.0.1", port=5000)


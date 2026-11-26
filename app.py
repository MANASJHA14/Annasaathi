"""
app.py - Main Flask Application for AnnaSaathi.

Runs locally for testing and evaluation demo:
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
from datetime import datetime, timezone
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import i18n
import logic as lg
import security
import trust_score as ts

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "annasaathi.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "annasaathi-dev-secret-key-2026")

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


@app.route("/listings")
def listings():
    conn = get_db()
    q = request.args.get("q", "").strip()
    selected_crop = request.args.get("crop", "").strip()

    # Get distinct crops for the filter dropdown
    crop_rows = conn.execute(
        "SELECT DISTINCT crop FROM listings WHERE status = 'open' ORDER BY crop"
    ).fetchall()
    crops = [r["crop"] for r in crop_rows]

    query_sql = (
        "SELECT l.id, u.name AS farmer_name, l.crop, l.quantity_quintal, l.asking_price_per_quintal, l.expiry_date, l.status "
        "FROM listings l JOIN users u ON l.farmer_id = u.id "
        "WHERE l.status = 'open'"
    )
    params = []

    if selected_crop:
        query_sql += " AND l.crop = ?"
        params.append(selected_crop)

    if q:
        query_sql += " AND (l.crop LIKE ? OR u.name LIKE ?)"
        params.append(f"%{q}%")
        params.append(f"%{q}%")

    query_sql += " ORDER BY l.id DESC"
    rows = conn.execute(query_sql, params).fetchall()
    listings = [
        {
            "id": r["id"],
            "farmer": r["farmer_name"],
            "crop": r["crop"],
            "quantity": r["quantity_quintal"],
            "price": r["asking_price_per_quintal"],
            "expiry": r["expiry_date"],
        }
        for r in rows
    ]
    return render_template(
        "listings.html",
        listings=listings,
        crops=crops,
        selected_crop=selected_crop,
        query=q,
    )


@app.route("/post-listing", methods=["GET", "POST"])
@security.login_required
def post_listing():
    if request.method == "POST":
        crop = request.form.get("crop", "").strip()
        try:
            quantity = float(request.form.get("quantity_quintal", 0))
            price = int(request.form.get("asking_price_per_quintal", 0))
        except (ValueError, TypeError):
            flash("Please enter valid positive numbers for quantity and price.", "error")
            return render_template("post_listing.html")

        expiry_date = request.form.get("expiry_date", "").strip()
        if not crop or quantity <= 0 or price <= 0 or not expiry_date:
            flash("All fields are required and must have positive values.", "error")
            return render_template("post_listing.html")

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

    return render_template("post_listing.html")


@app.route("/listing/<int:listing_id>/contact", methods=["POST"])
@security.login_required
def contact_listing_route(listing_id):
    conn = get_db()
    listing = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
    if not listing:
        flash("Listing not found.", "error")
        return redirect(url_for("listings"))

    buyer_id = session["uid"]
    farmer_id = listing["farmer_id"]

    if buyer_id == farmer_id:
        flash("You cannot contact your own listing.", "error")
        return redirect(url_for("listings"))

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

    # Record contact request if not present
    existing_cr = conn.execute(
        "SELECT id FROM contact_requests WHERE listing_id = ? AND buyer_id = ?",
        (listing_id, buyer_id),
    ).fetchone()
    if not existing_cr:
        conn.execute(
            "INSERT INTO contact_requests (listing_id, buyer_id, created_at) VALUES (?, ?, ?)",
            (listing_id, buyer_id, now_utc),
        )

    # Record or get existing deal
    deal = conn.execute(
        "SELECT id FROM deals WHERE listing_id = ? AND buyer_id = ?",
        (listing_id, buyer_id),
    ).fetchone()
    if not deal:
        conn.execute(
            "INSERT INTO deals (listing_id, farmer_id, buyer_id, status, proposed_value, contacted_at) "
            "VALUES (?, ?, ?, 'Contacted', ?, ?)",
            (listing_id, farmer_id, buyer_id, int(listing["asking_price_per_quintal"] * listing["quantity_quintal"]), now_utc),
        )
        conn.commit()
        flash("Contact initiated! A direct negotiation deal has been opened.", "success")
    else:
        conn.commit()
        flash("You already have an active negotiation for this lot.", "info")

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
            return render_template("register.html")
        phone = normalize_phone(phone_raw)
        if len(phone) != 10:
            flash("Please enter a valid 10-digit mobile number.", "error")
            return render_template("register.html")
        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("register.html")
        if not consent:
            flash("You must agree to the privacy notice to create an account.", "error")
            return render_template("register.html")

        # After validation, proceed with registration
        conn = get_db()
        existing = conn.execute("SELECT id FROM users WHERE phone = ?", (phone,)).fetchone()
        if existing:
            flash("This phone number is already registered. Please log in.", "error")
            return redirect(url_for("login"))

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

        flash("Welcome to AnnaSaathi! Your account was created successfully.", "success")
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

        flash(f"Welcome back, {user['name']}!", "success")
        return redirect(url_for("index"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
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
        flash("Your account and personal data have been permanently erased under DPDP terms.", "info")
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

    query_sql = "SELECT market, commodity, date, modal_price FROM mandi_prices WHERE 1=1"
    params = []

    if selected_commodity:
        query_sql += " AND commodity = ?"
        params.append(selected_commodity)

    if q:
        query_sql += " AND (market LIKE ? OR commodity LIKE ?)"
        params.append(f"%{q}%")
        params.append(f"%{q}%")

    query_sql += " ORDER BY date DESC LIMIT 60"
    rows = conn.execute(query_sql, params).fetchall()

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

    # Check official MSP from msp table
    clean_target = target_commodity.split()[0]
    msp_row = conn.execute(
        "SELECT msp FROM msp WHERE commodity LIKE ? ORDER BY season DESC LIMIT 1",
        (f"%{clean_target}%",)
    ).fetchone()

    latest_price = prices_list[0]["price"] if prices_list else 2400
    if msp_row and msp_row["msp"]:
        calculated_msp = int(msp_row["msp"])
    else:
        calculated_msp = lg.calculate_msp(latest_price)

    recommendation = lg.recommend_action(latest_price, calculated_msp)

    return render_template(
        "prices.html",
        prices=prices_list,
        commodities=commodities,
        selected_commodity=selected_commodity,
        query=q,
        msp=calculated_msp,
        recommendation=recommendation,
        target_commodity=target_commodity,
    )


@app.route("/dealers")
def dealers():
    """Day 3 — Dealer directory.

    Loads ``data/dealers.csv`` (sample of 40 dealers). Supports optional
    query parameters:
    * ``q`` — free-text search applied to ``name``, ``address``, and ``district``.
    * ``district`` — exact match filter on the ``district`` column.
    The resulting list of dicts is passed to ``dealers.html`` for rendering.
    """
    import csv
    dealers_file = os.path.join(BASE_DIR, "data", "dealers.csv")
    dealers = []
    with open(dealers_file, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            dealers.append(row)

    # Extract ALL distinct districts before filtering (so dropdown always shows all options).
    all_districts = sorted({d["district"] for d in dealers})

    # Apply search & filter from query string.
    q = request.args.get("q", "").strip()
    selected_district = request.args.get("district", "").strip()
    if q:
        q_lower = q.lower()
        dealers = [
            d for d in dealers
            if q_lower in d["name"].lower()
            or q_lower in d.get("address", "").lower()
            or q_lower in d.get("district", "").lower()
        ]
    if selected_district:
        dealers = [d for d in dealers if d["district"].lower() == selected_district.lower()]

    districts = all_districts
    return render_template(
        "dealers.html",
        dealers=dealers,
        districts=districts,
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
        "SELECT d.id, d.status, d.proposed_value, d.proposed_by, d.agreed_value, u_f.name AS farmer, u_b.name AS buyer "
        "FROM deals d "
        "JOIN users u_f ON d.farmer_id = u_f.id "
        "JOIN users u_b ON d.buyer_id = u_b.id "
        "WHERE d.farmer_id = ? OR d.buyer_id = ? ORDER BY d.id DESC",
        (uid, uid),
    ).fetchall()
    deals = [
        {
            "id": r["id"],
            "status": r["status"],
            "proposed": r["proposed_value"],
            "proposed_by": r["proposed_by"],
            "agreed": r["agreed_value"],
            "farmer": r["farmer"],
            "buyer": r["buyer"],
        }
        for r in rows
    ]
    return render_template("my_deals.html", deals=deals)


@app.route("/deal/<int:deal_id>/propose", methods=["POST"])
@security.login_required
def propose_deal_route(deal_id):
    try:
        value = int(request.form.get("value", 0))
        if value <= 0:
            raise ValueError()
    except (ValueError, TypeError):
        flash("Enter a valid whole-rupee amount.", "error")
        return redirect(url_for("my_deals"))

    conn = get_db()
    try:
        lg.propose_deal(conn, deal_id, session["uid"], value)
        flash(f"Proposal for ₹{value} submitted successfully.", "success")
    except lg.DealError as e:
        flash(str(e), "error")
    return redirect(url_for("my_deals"))


@app.route("/deal/<int:deal_id>/accept", methods=["POST"])
@security.login_required
def accept_deal_route(deal_id):
    conn = get_db()
    try:
        agreed = lg.accept_deal(conn, deal_id, session["uid"])
        flash(f"Deal Confirmed! Agreed price: ₹{agreed}.", "success")
    except lg.DealError as e:
        flash(str(e), "error")
    return redirect(url_for("my_deals"))


@app.route("/report-input", methods=["GET", "POST"])
def report_input():
    conn = get_db()
    if request.method == "POST":
        if "uid" not in session:
            flash("Please log in to submit a quality complaint.", "error")
            return redirect(url_for("login"))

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

        dealer_id = None
        if dealer_id_raw and dealer_id_raw != "other":
            try:
                dealer_id = int(dealer_id_raw)
            except ValueError:
                pass

        token, token_expires_at = lg.new_notice_token()
        evidence_hash = hashlib.sha256(f"{invoice_no}:{batch_no}:{manufacturer}:{complaint}".encode()).hexdigest()
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

        cur = conn.execute(
            """INSERT INTO quality_notices
               (farmer_id, dealer_id, dealer_name_free, manufacturer, product, invoice_no, batch_no, evidence_path, evidence_sha256, token, token_expires_at, created_at, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'text_evidence', ?, ?, ?, ?, 'open')""",
            (session["uid"], dealer_id, dealer_name_free, manufacturer, product, invoice_no, batch_no, evidence_hash, token, token_expires_at, now_utc),
        )
        notice_id = cur.lastrowid
        conn.commit()

        flash("Quality Grievance Notice generated successfully! See your official printable memorandum below.", "success")
        return redirect(url_for("view_notice", notice_id=notice_id))

    # Load dealers for the dropdown
    dealers = conn.execute("SELECT id, name, district FROM dealers ORDER BY district, name").fetchall()
    preselected_dealer_id = request.args.get("dealer_id", type=int)
    return render_template("report_input.html", dealers=dealers, preselected_dealer_id=preselected_dealer_id)


@app.route("/notice/<int:notice_id>")
def view_notice(notice_id):
    conn = get_db()
    notice = conn.execute("SELECT * FROM quality_notices WHERE id = ?", (notice_id,)).fetchone()
    if not notice:
        flash("Quality notice not found.", "error")
        return redirect(url_for("dealers"))

    farmer = conn.execute("SELECT name FROM users WHERE id = ?", (notice["farmer_id"],)).fetchone()
    farmer_name = farmer["name"] if farmer else f"Farmer #{notice['farmer_id']}"

    dealer_name = notice["dealer_name_free"] or "Unlisted Merchant"
    if notice["dealer_id"]:
        d_row = conn.execute("SELECT name, district FROM dealers WHERE id = ?", (notice["dealer_id"],)).fetchone()
        if d_row:
            dealer_name = f"{d_row['name']} ({d_row['district']})"

    return render_template(
        "notice.html",
        notice=notice,
        farmer_name=farmer_name,
        dealer_name=dealer_name,
    )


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
    return render_template(
        "trust.html",
        target_user=target_user,
        score_info=score_info,
        score_val=score_val,
        disputes_lost=disp,
    )


@app.route("/admin")
@security.role_required("admin")
def admin_queue():
    conn = get_db()
    lg.sweep_expired(conn)
    lg.sweep_notices(conn)

    flagged_deals = conn.execute(
        "SELECT d.*, u_f.name AS farmer, u_b.name AS buyer "
        "FROM deals d "
        "JOIN users u_f ON d.farmer_id = u_f.id "
        "JOIN users u_b ON d.buyer_id = u_b.id "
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

    return render_template(
        "admin.html",
        flagged_deals=flagged_deals,
        notices=notices,
        audit_logs=audit_logs,
    )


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


# -----------------------------------------------------------------------------
# Error Handlers
# -----------------------------------------------------------------------------
@app.errorhandler(400)
def bad_request(e):
    return render_template("base.html", content_override="<h3>400 Bad Request</h3><p>Security validation failed or missing form token. Please reload and try again.</p>"), 400


@app.errorhandler(403)
def forbidden(e):
    return render_template("base.html", content_override="<h3>403 Access Forbidden</h3><p>You do not have permission to access this resource.</p>"), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("base.html", content_override="<h3>404 Page Not Found</h3><p>The page you requested does not exist.</p>"), 404


@app.errorhandler(500)
def server_error(e):
    return render_template("base.html", content_override="<h3>500 Server Error</h3><p>An unexpected error occurred. Please try again later.</p>"), 500


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)


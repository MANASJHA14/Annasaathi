"""
AnnaSaathi - deal, notice, upload and safety logic on SQLite. NO Flask in this file, so it is easy to unit-test
(python3 -m unittest tests.test_logic).

Conventions
  * money = INTEGER rupees; timestamps = UTC ISO text; every function takes an optional `now` so tests and
    the admin fast-forward control can move the clock.
  * connect() returns a connection in autocommit mode; multi-step changes run inside tx() (BEGIN IMMEDIATE ... COMMIT),
    so a double click or two browsers cannot both win.
  * sweep_expired() must run before ANY read that shows deal status, a score, or the Admin queue (there is no scheduler).

Deal flow (Propose / Accept)
  Contacted --propose(value)--> Proposed --other side accepts--> Confirmed          (score counts it)
  Proposed --other side proposes a different value--> Proposed (counter-proposal)
  Contacted / Proposed --no action for DEAL_WINDOW_DAYS--> Expired                  (blame = who had to act)
     nobody proposed in time -> blame both; proposal not accepted in time -> blame the person who had to accept
"""
import hashlib, io, os, secrets, sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import trust_score as ts

DEAL_WINDOW_DAYS = 7          # confirmation window in days before a deal expires
NOTICE_WINDOW_HOURS = 48      # app courtesy window for the dealer, NOT a legal requirement
TOKEN_DAYS = 7                # dealer reply link lifetime
RATE_LIMIT, RATE_WINDOW_S = 5, 300     # 5 attempts per 5 minutes per key
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
OFFSET = timedelta(0)         # simulated clock offset for admin time-advancement


class DealError(Exception): pass
class UploadError(Exception): pass

# ------------------------------------------------------------------ time and DB helpers
def now_():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) + OFFSET


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def parse(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S")


def fast_forward(hours):
    """Advance the application clock offset by the given number of hours."""
    global OFFSET
    OFFSET += timedelta(hours=hours)


def connect(path=":memory:"):
    conn = sqlite3.connect(path, isolation_level=None)       # autocommit; we open transactions ourselves
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def tx(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def audit(conn, actor, action, target_type=None, target_id=None, note=None, now=None):
    conn.execute("INSERT INTO admin_actions(actor, action, target_type, target_id, note, at) VALUES (?,?,?,?,?,?)",
                 (actor, action, target_type, target_id, note, iso(now or now_())))


# ------------------------------------------------------------------ deals
def _deal(conn, deal_id, user_id):
    d = conn.execute("SELECT * FROM deals WHERE id=?", (deal_id,)).fetchone()
    if d is None or user_id not in (d["farmer_id"], d["buyer_id"]):
        raise DealError("This deal does not exist or is not yours.")
    return d


def propose_deal(conn, deal_id, user_id, value, now=None, window_days=None):
    """Propose (or counter-propose) an agreed value in whole rupees, optionally setting a 1-7 day confirmation window."""
    now = now or now_()
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise DealError("Enter the value as a whole number of rupees.")
    if window_days is not None:
        if not isinstance(window_days, int) or isinstance(window_days, bool) or not (1 <= window_days <= DEAL_WINDOW_DAYS):
            raise DealError(f"Confirmation window must be between 1 and {DEAL_WINDOW_DAYS} days.")
    with tx(conn):
        d = _deal(conn, deal_id, user_id)
        if d["status"] not in ("Contacted", "Proposed"):
            raise DealError(f"This deal is already {d['status']}.")
        if window_days is not None:
            conn.execute("UPDATE deals SET status='Proposed', proposed_value=?, proposed_by=?, proposed_at=?, window_days=? WHERE id=?",
                         (value, user_id, iso(now), window_days, deal_id))
        else:
            conn.execute("UPDATE deals SET status='Proposed', proposed_value=?, proposed_by=?, proposed_at=? WHERE id=?",
                         (value, user_id, iso(now), deal_id))
        if user_id == d["farmer_id"]:
            conn.execute(
                "UPDATE contact_requests SET responded_at=? WHERE listing_id=? AND buyer_id=? AND responded_at IS NULL",
                (iso(now), d["listing_id"], d["buyer_id"]),
            )


def accept_deal(conn, deal_id, user_id, quantity_quintal=None, mandi_modal=None, now=None):
    """The OTHER side accepts the proposed value. Returns the agreed value. Flags (never penalises) an implausible price."""
    now = now or now_()
    with tx(conn):
        d = _deal(conn, deal_id, user_id)
        if d["status"] != "Proposed":
            raise DealError(f"This deal is {d['status']}; there is nothing to accept.")
        if d["proposed_by"] == user_id:
            raise DealError("The other person has to accept your proposal.")
        flagged, reason = 0, None
        if quantity_quintal and mandi_modal and ts.price_outlier(d["proposed_value"] / quantity_quintal, mandi_modal):
            flagged, reason = 1, "price_outlier"
        cur = conn.execute("UPDATE deals SET status='Confirmed', agreed_value=proposed_value, confirmed_at=?, flagged=?, flag_reason=? "
                           "WHERE id=? AND status='Proposed'", (iso(now), flagged, reason, deal_id))
        if cur.rowcount != 1:
            raise DealError("This deal was just handled.")
        if user_id == d["farmer_id"]:
            conn.execute(
                "UPDATE contact_requests SET responded_at=? WHERE listing_id=? AND buyer_id=? AND responded_at IS NULL",
                (iso(now), d["listing_id"], d["buyer_id"]),
            )
        conn.execute("UPDATE listings SET status='closed' WHERE id=? AND status='open'", (d["listing_id"],))
        # Auto-close competing open/proposed deals on the same listing without blaming either party
        others = conn.execute(
            "SELECT id FROM deals WHERE listing_id=? AND id!=? AND status IN ('Contacted','Proposed')",
            (d["listing_id"], deal_id),
        ).fetchall()
        for other in others:
            conn.execute(
                "UPDATE deals SET status='Expired', expired_at=?, blame=NULL, flagged=0, flag_reason=NULL WHERE id=?",
                (iso(now), other["id"]),
            )
            audit(conn, "system", "close_competing_deal", "deal", other["id"], f"Lot sold via Deal #{deal_id}", now)
        return d["proposed_value"]


def sweep_expired(conn, now=None):
    """Expire stale deals based on each deal's window_days (default 7). Idempotent."""
    now = now or now_()
    n = 0
    with tx(conn):
        active = conn.execute(
            "SELECT id, farmer_id, proposed_by, status, contacted_at, proposed_at, COALESCE(window_days, ?) AS win_days "
            "FROM deals WHERE status IN ('Contacted','Proposed')",
            (DEAL_WINDOW_DAYS,),
        ).fetchall()
        for d in active:
            ref_ts = d["contacted_at"] if d["status"] == "Contacted" else d["proposed_at"]
            if not ref_ts:
                continue
            limit = iso(now - timedelta(days=int(d["win_days"])))
            if ref_ts > limit:
                continue
            if d["status"] == "Contacted":
                blame = "both"                                         # nobody even proposed a value
            else:
                blame = "buyer" if d["proposed_by"] == d["farmer_id"] else "farmer"   # the person who had to accept
            conn.execute("UPDATE deals SET status='Expired', expired_at=?, blame=?, flagged=1, flag_reason='expired' WHERE id=?",
                         (iso(now), blame, d["id"]))
            audit(conn, "system", "expire_deal", "deal", d["id"], f"blame={blame}", now)
            n += 1
    return n


def deals_for_score(conn):
    """Rows -> the dicts trust_score.py expects. An expired deal that had no proposal has no value (0) and is simply not scored."""
    out = []
    for d in conn.execute("SELECT farmer_id, buyer_id, agreed_value, proposed_value, status, blame FROM deals "
                          "WHERE status IN ('Confirmed','Expired')"):
        value = d["agreed_value"] if d["status"] == "Confirmed" else (d["proposed_value"] or 0)
        blamed = {"farmer": [d["farmer_id"]], "buyer": [d["buyer_id"]], "both": [d["farmer_id"], d["buyer_id"]]}.get(d["blame"], [])
        out.append(dict(farmer_id=d["farmer_id"], buyer_id=d["buyer_id"], value=float(value), status=d["status"], blamed=blamed))
    return out


def disputes_lost(conn, user_id):
    return conn.execute("SELECT COUNT(*) FROM disputes WHERE status='resolved' AND resolved_against=?", (user_id,)).fetchone()[0]


def responsiveness(conn, farmer_id, now=None):
    """(answered within 24h, received). Requests younger than 24h that are still unanswered are not counted yet."""
    now, answered, received = now or now_(), 0, 0
    for r in conn.execute("SELECT c.created_at, c.responded_at FROM contact_requests c JOIN listings l ON l.id=c.listing_id "
                          "WHERE l.farmer_id=?", (farmer_id,)):
        created = parse(r["created_at"])
        if r["responded_at"] is None and now - created < timedelta(hours=24):
            continue
        received += 1
        if r["responded_at"] and parse(r["responded_at"]) - created <= timedelta(hours=24):
            answered += 1
    return answered, received


# ------------------------------------------------------------------ quality notice timers
def new_notice_token(now=None):
    return secrets.token_urlsafe(32), iso((now or now_()) + timedelta(days=TOKEN_DAYS))


def sweep_notices(conn, now=None):
    """open -> unresolved after the 48-hour courtesy window. Run before reading notices or the Admin queue."""
    now = now or now_()
    limit = iso(now - timedelta(hours=NOTICE_WINDOW_HOURS))
    with tx(conn):
        cur = conn.execute("UPDATE quality_notices SET status='unresolved' WHERE status='open' AND created_at <= ?", (limit,))
        return cur.rowcount


def token_valid(notice, now=None):
    return notice is not None and notice["token_expires_at"] > iso(now or now_())


# ------------------------------------------------------------------ rate limit (login, notices)
def too_many_attempts(conn, key, now=None):
    since = iso((now or now_()) - timedelta(seconds=RATE_WINDOW_S))
    conn.execute("DELETE FROM attempts WHERE at < ?", (since,))
    return conn.execute("SELECT COUNT(*) FROM attempts WHERE key=? AND at>=?", (key, since)).fetchone()[0] >= RATE_LIMIT


def record_attempt(conn, key, now=None):
    conn.execute("INSERT INTO attempts(key, at) VALUES (?,?)", (key, iso(now or now_())))


# ------------------------------------------------------------------ privacy
def delete_account(conn, user_id, now=None):
    """Wipe personal fields; keep anonymised deal rows so other people's scores stay consistent."""
    now = now or now_()
    with tx(conn):
        cur = conn.execute("UPDATE users SET name='Deleted user', phone=NULL, password_hash='!', fpo_name=NULL, deleted_at=? "
                           "WHERE id=? AND role!='admin' AND deleted_at IS NULL", (iso(now), user_id))
        if cur.rowcount != 1:
            raise DealError("Account not found or already deleted.")
        audit(conn, "system", "delete_account", "user", user_id, None, now)


# ------------------------------------------------------------------ price & MSP helpers
def calculate_msp(latest_price: int) -> int:
    """Return a simple MSP value.

    The project specification does not dictate a concrete formula, so we use a
    lightweight approach that adds a 10 % safety margin and rounds to the nearest
    integer rupee.
    """
    # Ensure we work with an integer rupee amount.
    if not isinstance(latest_price, int):
        raise ValueError("latest_price must be an integer rupee amount")
    msp = int(round(latest_price * 1.10))
    return msp


def recommend_action(latest_price: int, msp: int, shelf_life_days=None) -> str:
    """Suggest whether the farmer should *Sell now* or *Wait*.

    • Perishable crops (shelf life <= 7 days) always advise **Sell now**.
    • Otherwise, if the market price is at least 95 % of the MSP, advise **Sell now**.
    • Otherwise, advise **Wait** for a better price.
    """
    if shelf_life_days is not None and shelf_life_days <= 7:
        return "Sell now"
    threshold = int(round(msp * 0.95))
    return "Sell now" if latest_price >= threshold else "Wait"

# ------------------------------------------------------------------ uploads: validate, strip EXIF, hash

def save_image(data, upload_dir, max_bytes=MAX_UPLOAD_BYTES):
    """Validate an uploaded image, re-encode it as JPEG (this drops EXIF/GPS), store it under a random name OUTSIDE static/,
    and return (filename, sha256 of the stored bytes). Needs Pillow."""
    from PIL import Image, ImageOps
    if len(data) > max_bytes:
        raise UploadError("File is too large (max 5 MB).")
    try:
        Image.open(io.BytesIO(data)).verify()
        im = Image.open(io.BytesIO(data))
    except Exception:
        raise UploadError("This file is not a valid image.")
    if im.format not in ("JPEG", "PNG"):
        raise UploadError("Only JPEG or PNG photos are accepted.")
    im = ImageOps.exif_transpose(im).convert("RGB")           # keep the visual orientation, then re-encode without metadata
    im.thumbnail((1600, 1600))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=85)
    stored = buf.getvalue()
    os.makedirs(upload_dir, exist_ok=True)
    name = secrets.token_hex(16) + ".jpg"
    with open(os.path.join(upload_dir, name), "wb") as f:
        f.write(stored)
    return name, hashlib.sha256(stored).hexdigest()

"""Unit tests for the app logic (no browser, no Flask server needed):  python3 -m unittest tests.test_logic -v"""
import io, os, sys, tempfile, unittest
from datetime import timedelta
_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = _HERE if os.path.exists(os.path.join(_HERE, "schema.sql")) else os.path.dirname(_HERE)   # works from tests/ and from a flat folder
sys.path.insert(0, ROOT)
import logic as lg
import trust_score as ts
from i18n import STR, t

T0 = lg.parse("2026-01-01T10:00:00")

def mkdb():
    conn = lg.connect(":memory:")
    with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as f:
        conn.executescript(f.read())
    for uid, role in ((1, "farmer"), (2, "buyer"), (3, "buyer"), (9, "admin")):
        conn.execute("INSERT INTO users(id, role, name, phone, password_hash) VALUES (?,?,?,?,?)", (uid, role, f"u{uid}", f"900000000{uid}", "x"))
    conn.execute("INSERT INTO listings(id, farmer_id, crop, quantity_quintal, asking_price_per_quintal, expiry_date) VALUES (1,1,'Wheat',10,2400,'2026-02-01')")
    return conn


def contacted(conn, deal_id=1, buyer=2, at=T0):
    conn.execute("INSERT INTO deals(id, listing_id, farmer_id, buyer_id, status, contacted_at) VALUES (?,?,?,?, 'Contacted', ?)",
                 (deal_id, 1, 1, buyer, lg.iso(at)))


class DealFlow(unittest.TestCase):
    def test_propose_then_accept_confirms_with_integer_value(self):
        c = mkdb(); contacted(c)
        lg.propose_deal(c, 1, 1, 24000, T0)
        self.assertEqual(lg.accept_deal(c, 1, 2, now=T0 + timedelta(hours=1)), 24000)
        d = c.execute("SELECT * FROM deals WHERE id=1").fetchone()
        self.assertEqual((d["status"], d["agreed_value"]), ("Confirmed", 24000))

    def test_cannot_accept_own_proposal_or_when_not_participant(self):
        c = mkdb(); contacted(c); lg.propose_deal(c, 1, 1, 24000, T0)
        with self.assertRaises(lg.DealError): lg.accept_deal(c, 1, 1)            # proposer cannot accept own proposal
        with self.assertRaises(lg.DealError): lg.accept_deal(c, 1, 3)            # not a participant
        with self.assertRaises(lg.DealError): lg.propose_deal(c, 1, 3, 100)

    def test_counter_proposal_replaces_value_and_flips_who_must_accept(self):
        c = mkdb(); contacted(c); lg.propose_deal(c, 1, 1, 24000, T0)
        lg.propose_deal(c, 1, 2, 22000, T0 + timedelta(hours=2))
        with self.assertRaises(lg.DealError): lg.accept_deal(c, 1, 2)            # now the FARMER must accept
        self.assertEqual(lg.accept_deal(c, 1, 1), 22000)

    def test_double_click_accept_is_blocked(self):
        c = mkdb(); contacted(c); lg.propose_deal(c, 1, 1, 24000, T0); lg.accept_deal(c, 1, 2)
        with self.assertRaises(lg.DealError): lg.accept_deal(c, 1, 2)
        with self.assertRaises(lg.DealError): lg.propose_deal(c, 1, 1, 5)        # confirmed deals cannot be changed

    def test_value_must_be_whole_positive_rupees(self):
        c = mkdb(); contacted(c)
        for bad in (0, -5, 100.5, "100", True):
            with self.assertRaises(lg.DealError): lg.propose_deal(c, 1, 1, bad)

    def test_price_outlier_is_flagged_not_blocked(self):
        c = mkdb(); contacted(c); lg.propose_deal(c, 1, 1, 60000, T0)            # Rs 6000/quintal for 10 quintal vs mandi 2000
        lg.accept_deal(c, 1, 2, quantity_quintal=10, mandi_modal=2000)
        d = c.execute("SELECT status, flagged, flag_reason FROM deals WHERE id=1").fetchone()
        self.assertEqual((d["status"], d["flagged"], d["flag_reason"]), ("Confirmed", 1, "price_outlier"))

    def test_accept_closes_open_listing_and_updates_farmer_response(self):
        c = mkdb(); contacted(c)
        c.execute("INSERT INTO contact_requests(listing_id, buyer_id, created_at) VALUES (1,2,?)", (lg.iso(T0),))
        lg.propose_deal(c, 1, 2, 24000, T0 + timedelta(hours=1))
        self.assertIsNone(c.execute("SELECT responded_at FROM contact_requests WHERE listing_id=1 AND buyer_id=2").fetchone()[0])
        lg.accept_deal(c, 1, 1, now=T0 + timedelta(hours=2))
        self.assertEqual(c.execute("SELECT status FROM listings WHERE id=1").fetchone()[0], "closed")
        self.assertIsNotNone(c.execute("SELECT responded_at FROM contact_requests WHERE listing_id=1 AND buyer_id=2").fetchone()[0])

    def test_perishable_override_recommends_sell_now(self):
        self.assertEqual(lg.recommend_action(1000, 2500, shelf_life_days=5), "Sell now")
        self.assertEqual(lg.recommend_action(1000, 2500, shelf_life_days=365), "Wait")
        self.assertEqual(lg.recommend_action(1450, None, shelf_life_days=90), "No MSP")
        self.assertEqual(lg.recommend_action(1200, None, shelf_life_days=5), "Sell now")

    def test_custom_window_days_and_competing_deal_autoclose(self):
        c = mkdb()
        contacted(c, deal_id=1, buyer=2, at=T0)
        contacted(c, deal_id=2, buyer=3, at=T0)
        # Buyer 2 sets a 2-day window; buyer 3 keeps default 7 days
        lg.propose_deal(c, 1, 2, 24000, T0, window_days=2)
        lg.propose_deal(c, 2, 3, 25000, T0)
        self.assertEqual(lg.sweep_expired(c, T0 + timedelta(days=2)), 1)
        d1 = c.execute("SELECT status, blame, window_days FROM deals WHERE id=1").fetchone()
        self.assertEqual((d1["status"], d1["blame"], d1["window_days"]), ("Expired", "farmer", 2))
        self.assertEqual(c.execute("SELECT status FROM deals WHERE id=2").fetchone()[0], "Proposed")
        # Accepting competing offer closes any remaining open deal without blame
        c.execute("DELETE FROM deals WHERE id=1")
        contacted(c, deal_id=3, buyer=2, at=T0 + timedelta(days=3))
        lg.accept_deal(c, 2, 1, now=T0 + timedelta(days=4))
        d3 = c.execute("SELECT status, blame FROM deals WHERE id=3").fetchone()
        self.assertEqual((d3["status"], d3["blame"]), ("Expired", None))


class Expiry(unittest.TestCase):
    def test_nothing_expires_inside_the_window(self):
        c = mkdb(); contacted(c)
        self.assertEqual(lg.sweep_expired(c, T0 + timedelta(days=6, hours=23)), 0)

    def test_nobody_proposed_blames_both(self):
        c = mkdb(); contacted(c)
        self.assertEqual(lg.sweep_expired(c, T0 + timedelta(days=7)), 1)
        d = c.execute("SELECT status, blame, flagged FROM deals").fetchone()
        self.assertEqual((d["status"], d["blame"], d["flagged"]), ("Expired", "both", 1))

    def test_unaccepted_proposal_blames_only_the_acceptor(self):
        c = mkdb(); contacted(c); lg.propose_deal(c, 1, 1, 24000, T0)           # farmer proposed; buyer never accepts
        lg.sweep_expired(c, T0 + timedelta(days=8))
        self.assertEqual(c.execute("SELECT blame FROM deals").fetchone()[0], "buyer")
        c2 = mkdb(); contacted(c2); lg.propose_deal(c2, 1, 2, 24000, T0)        # buyer proposed; farmer never accepts
        lg.sweep_expired(c2, T0 + timedelta(days=8))
        self.assertEqual(c2.execute("SELECT blame FROM deals").fetchone()[0], "farmer")

    def test_sweep_is_idempotent_and_leaves_confirmed_deals_alone(self):
        c = mkdb(); contacted(c); lg.propose_deal(c, 1, 1, 24000, T0); lg.accept_deal(c, 1, 2)
        self.assertEqual(lg.sweep_expired(c, T0 + timedelta(days=30)), 0)
        c2 = mkdb(); contacted(c2)
        self.assertEqual(lg.sweep_expired(c2, T0 + timedelta(days=9)), 1)
        self.assertEqual(lg.sweep_expired(c2, T0 + timedelta(days=10)), 0)
        self.assertEqual(c2.execute("SELECT COUNT(*) FROM admin_actions WHERE action='expire_deal'").fetchone()[0], 1)   # audit row written once

    def test_blame_reaches_the_trust_score_only_for_the_charged_party(self):
        c = mkdb()
        # buyer 2 proposes Rs 20,000; farmer 1 never accepts -> farmer is charged, buyer is not
        contacted(c); lg.propose_deal(c, 1, 2, 20000, T0); lg.sweep_expired(c, T0 + timedelta(days=8))
        deals = lg.deals_for_score(c)
        self.assertEqual(deals[0]["status"], "Expired"); self.assertEqual(deals[0]["blamed"], [1]); self.assertEqual(deals[0]["value"], 20000.0)
        self.assertTrue(ts.is_scored(deals[0]))
        # an expired deal with no proposal has no value and is not scored
        c2 = mkdb(); contacted(c2); lg.sweep_expired(c2, T0 + timedelta(days=8))
        self.assertFalse(ts.is_scored(lg.deals_for_score(c2)[0]))


class Responsiveness(unittest.TestCase):
    def test_counts_only_requests_old_enough_to_judge(self):
        c = mkdb()
        c.execute("INSERT INTO contact_requests(listing_id, buyer_id, created_at, responded_at) VALUES (1,2,?,?)", (lg.iso(T0), lg.iso(T0 + timedelta(hours=3))))
        c.execute("INSERT INTO contact_requests(listing_id, buyer_id, created_at, responded_at) VALUES (1,3,?,?)", (lg.iso(T0), None))
        self.assertEqual(lg.responsiveness(c, 1, T0 + timedelta(hours=5)), (1, 1))      # second one is still pending, not counted
        self.assertEqual(lg.responsiveness(c, 1, T0 + timedelta(hours=30)), (1, 2))     # now it counts as unanswered

    def test_duplicate_request_is_rejected_by_the_database(self):
        c = mkdb(); c.execute("INSERT INTO contact_requests(listing_id, buyer_id, created_at) VALUES (1,2,?)", (lg.iso(T0),))
        with self.assertRaises(Exception): c.execute("INSERT INTO contact_requests(listing_id, buyer_id, created_at) VALUES (1,2,?)", (lg.iso(T0),))


class SafetyAndPrivacy(unittest.TestCase):
    def test_rate_limit_blocks_the_sixth_attempt_and_recovers(self):
        c = mkdb()
        for i in range(5):
            self.assertFalse(lg.too_many_attempts(c, "login:9000000001", T0)); lg.record_attempt(c, "login:9000000001", T0)
        self.assertTrue(lg.too_many_attempts(c, "login:9000000001", T0 + timedelta(seconds=10)))
        self.assertFalse(lg.too_many_attempts(c, "login:9000000001", T0 + timedelta(seconds=400)))
        self.assertFalse(lg.too_many_attempts(c, "login:other", T0))

    def test_notice_becomes_unresolved_after_48_hours(self):
        c = mkdb()
        tok, exp = lg.new_notice_token(T0)
        c.execute("INSERT INTO quality_notices(farmer_id, dealer_name_free, manufacturer, product, invoice_no, batch_no, evidence_path, evidence_sha256, token, token_expires_at, created_at) "
                  "VALUES (1,'Shop X','Maker','Pesticide','INV1','B7','a.jpg','abc',?,?,?)", (tok, exp, lg.iso(T0)))
        self.assertEqual(lg.sweep_notices(c, T0 + timedelta(hours=47)), 0)
        self.assertEqual(lg.sweep_notices(c, T0 + timedelta(hours=48)), 1)
        n = c.execute("SELECT * FROM quality_notices").fetchone()
        self.assertEqual(n["status"], "unresolved")
        self.assertTrue(lg.token_valid(n, T0 + timedelta(days=6))); self.assertFalse(lg.token_valid(n, T0 + timedelta(days=8)))
        self.assertFalse(lg.token_valid(None))

    def test_delete_account_wipes_personal_fields_but_keeps_the_deal(self):
        c = mkdb(); contacted(c)
        lg.delete_account(c, 2, T0)
        u = c.execute("SELECT * FROM users WHERE id=2").fetchone()
        self.assertEqual((u["name"], u["phone"], u["deleted_at"] is not None), ("Deleted user", None, True))
        self.assertEqual(c.execute("SELECT COUNT(*) FROM deals").fetchone()[0], 1)
        with self.assertRaises(lg.DealError): lg.delete_account(c, 2)            # already deleted
        with self.assertRaises(lg.DealError): lg.delete_account(c, 9)            # admin accounts are not deletable here

    def test_audit_row_is_written(self):
        c = mkdb(); lg.audit(c, "admin:9", "resolve_dispute", "dispute", 4, "against buyer", T0)
        self.assertEqual(c.execute("SELECT actor, action FROM admin_actions").fetchone()[:], ("admin:9", "resolve_dispute"))


class Uploads(unittest.TestCase):
    def _jpeg_with_gps(self):
        from PIL import Image
        im = Image.new("RGB", (40, 30), (10, 120, 30))
        exif = Image.Exif(); exif[0x8825] = {1: "N", 2: (28.0, 25.0, 0.0)}; exif[0x010F] = "PhoneMaker"
        b = io.BytesIO(); im.save(b, format="JPEG", exif=exif); return b.getvalue()

    def test_exif_is_stripped_hash_matches_and_name_is_random(self):
        from PIL import Image
        import hashlib
        raw = self._jpeg_with_gps()
        self.assertGreater(len(Image.open(io.BytesIO(raw)).getexif()), 0)       # the input really has EXIF
        with tempfile.TemporaryDirectory() as d:
            name, sha = lg.save_image(raw, d)
            with open(os.path.join(d, name), "rb") as f:
                stored = f.read()
            self.assertEqual(sha, hashlib.sha256(stored).hexdigest())
            self.assertEqual(len(Image.open(io.BytesIO(stored)).getexif()), 0)   # EXIF/GPS gone
            self.assertTrue(name.endswith(".jpg") and len(name) == 36)
            self.assertNotEqual(lg.save_image(raw, d)[0], name)

    def test_rejects_non_images_oversize_and_other_formats(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(lg.UploadError): lg.save_image(b"%PDF-1.4 not an image", d)
            with self.assertRaises(lg.UploadError): lg.save_image(self._jpeg_with_gps(), d, max_bytes=100)
            g = io.BytesIO(); Image.new("RGB", (5, 5)).save(g, format="GIF")
            with self.assertRaises(lg.UploadError): lg.save_image(g.getvalue(), d)


class Csrf(unittest.TestCase):
    def test_post_needs_the_session_token(self):
        from flask import Flask, render_template_string
        from security import csrf_token, check_csrf
        app = Flask(__name__); app.secret_key = "test"; app.config["TESTING"] = True
        app.before_request(check_csrf); app.jinja_env.globals["csrf_token"] = csrf_token
        @app.get("/form")
        def form(): return render_template_string("{{ csrf_token() }}")
        @app.post("/act")
        def act(): return "ok"
        cl = app.test_client()
        self.assertEqual(cl.post("/act").status_code, 400)                       # no token
        tok = cl.get("/form").get_data(as_text=True)
        self.assertEqual(cl.post("/act", data={"_csrf": "wrong"}).status_code, 400)
        self.assertEqual(cl.post("/act", data={"_csrf": tok}).status_code, 200)


class Hindi(unittest.TestCase):
    def test_every_english_key_has_a_hindi_string_and_formatting_works(self):
        self.assertEqual(set(STR["en"]), set(STR["hi"]))
        self.assertIn("5", t("vouch", "hi", n=5)); self.assertEqual(t("missing_key", "hi"), "missing_key")


class RouteSmoke(unittest.TestCase):
    """Basic GET-request smoke tests for all public pages (uses its own temp DB)."""
    @classmethod
    def setUpClass(cls):
        import app as flask_app
        import seed
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls._tmp_db = os.path.join(cls._tmpdir.name, "smoke.db")
        cls._orig_db = flask_app.DB_PATH
        cls._orig_seed = seed.DB_PATH
        flask_app.DB_PATH = cls._tmp_db
        seed.DB_PATH = cls._tmp_db
        try:
            seed.main()
        finally:
            seed.DB_PATH = cls._orig_seed

    @classmethod
    def tearDownClass(cls):
        import app as flask_app
        flask_app.DB_PATH = cls._orig_db
        cls._tmpdir.cleanup()

    def setUp(self):
        import app as flask_app
        flask_app.app.config["TESTING"] = True
        flask_app.app.config["WTF_CSRF_ENABLED"] = False
        self.app = flask_app.app
        self.client = self.app.test_client()

    def test_public_pages_return_200(self):
        for url in ["/", "/prices", "/listings", "/dealers", "/login", "/register", "/privacy"]:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, f"GET {url} returned {r.status_code}")

    def test_hindi_toggle_translates_home_page(self):
        r = self.client.get("/lang/hi", follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("मंडी भाव", html)
        self.assertIn("सौदा कैसे होता है", html)

    def test_error_page_admin_trust_and_dealers_phone(self):
        r404 = self.client.get("/nonexistent-page-xyz")
        self.assertEqual(r404.status_code, 404)
        self.assertIn("404 Page Not Found", r404.get_data(as_text=True))

        adm_trust = self.client.get("/trust/999").get_data(as_text=True)
        self.assertIn("Administrative Oversight Account", adm_trust)
        self.assertNotIn("Score Breakdown Components", adm_trust)

        t1 = self.client.get("/trust/1").get_data(as_text=True)
        self.assertNotIn("`log10", t1)

        dlr = self.client.get("/dealers").get_data(as_text=True)
        self.assertNotIn("&bull;&bull;&bull;&bull;&bull;", dlr)

    def test_no_msp_crops_expired_lots_and_reopen_deal(self):
        import re
        import app as flask_app
        import seed
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = os.path.join(tmpdir, "fixes.db")
            orig_db, orig_seed = flask_app.DB_PATH, seed.DB_PATH
            flask_app.DB_PATH = tmp_db
            seed.DB_PATH = tmp_db
            seed.main()
            seed.DB_PATH = orig_seed
            try:
                cl = self.app.test_client()
                # 1. Potato & Onion must show No MSP (never a fabricated 110% benchmark)
                for crop in ("Potato", "Onion"):
                    html = cl.get(f"/prices?commodity={crop}").get_data(as_text=True)
                    self.assertIn("No MSP for this crop", html)
                    self.assertNotIn("Below MSP (Hold)", html)
                # Tomato keeps its perishable sell-now note
                tom_html = cl.get("/prices?commodity=Tomato").get_data(as_text=True)
                self.assertIn("Fresh crop note:", tom_html)

                # 2. Expired listing (2020) is hidden from /listings and blocked on /contact
                conn = lg.connect(tmp_db)
                conn.execute(
                    "INSERT INTO listings (id, farmer_id, crop, quantity_quintal, asking_price_per_quintal, expiry_date, status) "
                    "VALUES (901, 1, 'Wheat', 10, 2400, '2020-01-01', 'open')"
                )
                with cl.session_transaction() as sess:
                    sess["uid"] = 101
                    sess["role"] = "buyer"
                    sess["name"] = "Suresh Traders"
                list_html = cl.get("/listings").get_data(as_text=True)
                self.assertNotIn("/listing/901/contact", list_html)
                m = re.search(r'name="_csrf" value="([^"]+)"', list_html)
                csrf_tok = m.group(1) if m else ""
                r_exp = cl.post("/listing/901/contact", data={"_csrf": csrf_tok}, follow_redirects=True)
                self.assertIn("This produce listing has expired.", r_exp.get_data(as_text=True))

                # 3. Expired deal on an open, non-expired listing can be reopened
                conn.execute(
                    "INSERT INTO deals (id, listing_id, farmer_id, buyer_id, status, proposed_value, contacted_at, expired_at, blame, flagged, flag_reason) "
                    "VALUES (902, 17, 1, 101, 'Expired', 60000, '2026-01-01T10:00:00', '2026-01-08T10:00:00', 'both', 1, 'expired')"
                )
                r_reopen = cl.post("/listing/17/contact", data={"_csrf": csrf_tok}, follow_redirects=True)
                self.assertIn("reopened", r_reopen.get_data(as_text=True).lower())
                row = conn.execute("SELECT status, blame, flagged FROM deals WHERE id=902").fetchone()
                self.assertEqual((row["status"], row["blame"], row["flagged"]), ("Contacted", None, 0))
                conn.close()
            finally:
                flask_app.DB_PATH = orig_db

    def test_dealer_token_reply_and_farmer_listing_guard(self):
        import app as flask_app
        import seed
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = os.path.join(tmpdir, "t.db")
            orig_db, orig_seed = flask_app.DB_PATH, seed.DB_PATH
            flask_app.DB_PATH = tmp_db
            seed.DB_PATH = tmp_db
            seed.main()
            seed.DB_PATH = orig_seed
            try:
                cl = self.app.test_client()
                # Farmer logs in (CSRF disabled in RouteSmoke setUp, but let's pass valid session via login)
                with cl.session_transaction() as sess:
                    sess["uid"] = 1
                    sess["role"] = "farmer"
                    sess["name"] = "Ramesh Kumar (Farmer)"
                list_html = cl.get("/listings").get_data(as_text=True)
                self.assertIn("Your Listing", list_html)

                # Dealer opens valid 48h token link and submits response
                dl = self.app.test_client()
                n_html = dl.get("/notice/1?token=demo-token-sharma-agro-123").get_data(as_text=True)
                self.assertIn("Dealer Response Form (48-Hour Window)", n_html)
                # Extract CSRF token
                import re
                m = re.search(r'name="_csrf" value="([^"]+)"', n_html)
                csrf_tok = m.group(1) if m else ""
                rep = dl.post(
                    "/notice/1/reply",
                    data={"_csrf": csrf_tok, "token": "demo-token-sharma-agro-123", "dealer_response": "Replacement batch issued."},
                    follow_redirects=True,
                )
                self.assertEqual(rep.status_code, 200)
                self.assertIn("Replacement batch issued.", rep.get_data(as_text=True))
            finally:
                flask_app.DB_PATH = orig_db

    def test_relationship_memory_and_admin_moderation_flows(self):
        import re
        import app as flask_app
        import seed
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = os.path.join(tmpdir, "t2.db")
            orig_db, orig_seed = flask_app.DB_PATH, seed.DB_PATH
            flask_app.DB_PATH = tmp_db
            seed.DB_PATH = tmp_db
            seed.main()
            seed.DB_PATH = orig_seed
            try:
                # 1. Buyer 101 sees prior deal history with Farmer 1 on /listings and /trust/1, and no history with Farmer 201
                bc = self.app.test_client()
                with bc.session_transaction() as sess:
                    sess["uid"] = 101
                    sess["role"] = "buyer"
                    sess["name"] = "Suresh Traders (Buyer)"
                blist = bc.get("/listings").get_data(as_text=True)
                self.assertIn("2 past deals with you", blist)
                self.assertIn("Open Deal #13", blist)

                trust1 = bc.get("/trust/1").get_data(as_text=True)
                self.assertIn("Your Deal History with Ramesh Kumar", trust1)
                self.assertIn("Score Formula:", trust1)

                trust202 = bc.get("/trust/202").get_data(as_text=True)
                self.assertIn("Your Deal History with Brijesh Singh", trust202)

                # 2. Prices marketplace bridge
                phtml = bc.get("/prices?commodity=Wheat").get_data(as_text=True)
                self.assertIn("Latest Wheat rate", phtml)

                # 3. Admin KPI + Clear Flag & Record Dispute
                ac = self.app.test_client()
                with ac.session_transaction() as sess:
                    sess["uid"] = 999
                    sess["role"] = "admin"
                    sess["name"] = "System Administrator"
                adm = ac.get("/admin").get_data(as_text=True)
                self.assertIn("Open Crop Lots", adm)
                self.assertIn("Flagged Deals to Review", adm)
                m = re.search(r'name="_csrf" value="([^"]+)"', adm)
                csrf_tok = m.group(1) if m else ""
                clr = ac.post("/admin/deal/4/clear", data={"_csrf": csrf_tok}, follow_redirects=True)
                self.assertEqual(clr.status_code, 200)
                self.assertIn("Flag on Deal #4 has been cleared.", clr.get_data(as_text=True))

                adm2 = ac.get("/admin").get_data(as_text=True)
                m2 = re.search(r'name="_csrf" value="([^"]+)"', adm2)
                csrf2 = m2.group(1) if m2 else ""
                disp_r = ac.post("/admin/deal/14/dispute", data={"_csrf": csrf2, "against": "buyer", "reason": "Confirmed outlier"}, follow_redirects=True)
                self.assertEqual(disp_r.status_code, 200)
                self.assertIn("Dispute recorded for Deal #14", disp_r.get_data(as_text=True))

                # 4. Deal Timeline Detail page (/deal/<id>)
                fc = self.app.test_client()
                with fc.session_transaction() as sess:
                    sess["uid"] = 1
                    sess["role"] = "farmer"
                    sess["name"] = "Ramesh Kumar"
                dd = fc.get("/deal/1")
                self.assertEqual(dd.status_code, 200)
                dd_html = dd.get_data(as_text=True)
                self.assertIn("Deal Timeline", dd_html)
                self.assertIn("Deal confirmed &amp; contacts unlocked", dd_html)
                # Buyer 101 cannot inspect Deal #2 (farmer 1 & buyer 102)
                dd_unauth = bc.get("/deal/2", follow_redirects=True)
                self.assertIn("You do not have permission to view this deal.", dd_unauth.get_data(as_text=True))
            finally:
                flask_app.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()

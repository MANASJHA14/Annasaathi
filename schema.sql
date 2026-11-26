-- AnnaSaathi schema (SQLite). Create with:  sqlite3 annasaathi.db < schema.sql   (or conn.executescript(open('schema.sql').read()))
-- Conventions: money = INTEGER rupees; all timestamps = UTC ISO-8601 text ('2026-10-17T09:30:00'); display in IST in templates.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  role TEXT NOT NULL CHECK (role IN ('farmer','buyer','admin')),
  name TEXT NOT NULL,
  phone TEXT UNIQUE,                                   -- normalised: digits only, +91 stripped; NULL after account deletion
  password_hash TEXT NOT NULL,
  fpo_name TEXT,                                       -- optional, SELF-DECLARED label (not verified)
  lang TEXT NOT NULL DEFAULT 'en' CHECK (lang IN ('en','hi')),
  consent_at TEXT,                                     -- when the privacy notice was accepted
  deleted_at TEXT,                                     -- set by delete_account(); personal fields are wiped, deal rows stay (anonymised)
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
);

CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY,
  farmer_id INTEGER NOT NULL REFERENCES users(id),
  crop TEXT NOT NULL,                                  -- must match a commodity name in mandi_prices
  quantity_quintal REAL NOT NULL CHECK (quantity_quintal > 0),
  asking_price_per_quintal INTEGER NOT NULL CHECK (asking_price_per_quintal > 0),
  photo_path TEXT,                                     -- one photo, re-encoded, EXIF stripped
  expiry_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed','expired')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
);

CREATE TABLE IF NOT EXISTS contact_requests (
  id INTEGER PRIMARY KEY,
  listing_id INTEGER NOT NULL REFERENCES listings(id),
  buyer_id INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  responded_at TEXT,                                   -- used for the 24-hour response factor R
  UNIQUE (listing_id, buyer_id)                        -- one request per buyer per listing (also stops double-click duplicates)
);

CREATE TABLE IF NOT EXISTS deals (
  id INTEGER PRIMARY KEY,
  listing_id INTEGER NOT NULL REFERENCES listings(id),
  farmer_id INTEGER NOT NULL REFERENCES users(id),
  buyer_id INTEGER NOT NULL REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'Contacted' CHECK (status IN ('Contacted','Proposed','Confirmed','Expired')),
  proposed_value INTEGER,                              -- Propose/Accept model: one side proposes a value in rupees, the other accepts
  proposed_by INTEGER REFERENCES users(id),
  proposed_at TEXT,
  agreed_value INTEGER,                                -- set only when the other side accepts (status Confirmed)
  contacted_at TEXT NOT NULL,
  confirmed_at TEXT,
  expired_at TEXT,
  blame TEXT CHECK (blame IN ('farmer','buyer','both') OR blame IS NULL),   -- who did not act within the deal window
  payment_status TEXT NOT NULL DEFAULT 'Not Yet Paid' CHECK (payment_status IN ('Paid','Not Yet Paid')),
  flagged INTEGER NOT NULL DEFAULT 0,
  flag_reason TEXT,                                    -- 'expired' / 'price_outlier' / 'isolated_vouchers' / 'voucher_cluster'
  UNIQUE (listing_id, buyer_id)
);
CREATE INDEX IF NOT EXISTS idx_deals_farmer ON deals(farmer_id);
CREATE INDEX IF NOT EXISTS idx_deals_buyer ON deals(buyer_id);

CREATE TABLE IF NOT EXISTS disputes (
  id INTEGER PRIMARY KEY,
  deal_id INTEGER NOT NULL REFERENCES deals(id),
  raised_by INTEGER NOT NULL REFERENCES users(id),
  reason TEXT NOT NULL,
  evidence_path TEXT,                                  -- evidence is required before Admin reviews
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved')),
  resolved_against INTEGER REFERENCES users(id),       -- counts toward the dispute penalty D of that user
  resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS quality_notices (
  id INTEGER PRIMARY KEY,
  farmer_id INTEGER NOT NULL REFERENCES users(id),
  dealer_id INTEGER,                                   -- id in dealers table; NULL when the dealer is not in the directory
  dealer_name_free TEXT,                               -- free-text fallback: "not in directory - unverified"
  manufacturer TEXT NOT NULL,                          -- mandatory: the notice must name the manufacturer, not only the dealer
  product TEXT NOT NULL,
  invoice_no TEXT NOT NULL,
  batch_no TEXT NOT NULL,
  evidence_path TEXT NOT NULL,                         -- no proof, no notice
  evidence_sha256 TEXT NOT NULL,                       -- hash of the stored file at upload (tamper evidence, not a blockchain)
  token TEXT NOT NULL UNIQUE,                          -- secrets.token_urlsafe(32); private dealer reply link
  token_expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  dealer_response TEXT,
  response_source TEXT CHECK (response_source IN ('dealer_link','admin_phone') OR response_source IS NULL),
  responded_at TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','responded','unresolved','closed'))
);

CREATE TABLE IF NOT EXISTS admin_actions (             -- audit log: every Admin / system action that changes a record
  id INTEGER PRIMARY KEY,
  actor TEXT NOT NULL,                                 -- 'admin:<user id>' or 'system'
  action TEXT NOT NULL,
  target_type TEXT, target_id INTEGER, note TEXT,
  at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
);

CREATE TABLE IF NOT EXISTS attempts (                  -- tiny rate limiter (login, notices): one row per attempt
  id INTEGER PRIMARY KEY, key TEXT NOT NULL, at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_key ON attempts(key, at);

-- Static data, loaded from CSV by seed.py (one loader per dataset)
CREATE TABLE IF NOT EXISTS mandi_prices (
  market TEXT NOT NULL, commodity TEXT NOT NULL, date TEXT NOT NULL, modal_price REAL NOT NULL,
  PRIMARY KEY (market, commodity, date)
);
CREATE TABLE IF NOT EXISTS msp (
  commodity TEXT NOT NULL, season TEXT NOT NULL, msp INTEGER NOT NULL, effective_from TEXT NOT NULL, source TEXT, status TEXT,
  PRIMARY KEY (commodity, season)
);
CREATE TABLE IF NOT EXISTS shelf_life (commodity TEXT PRIMARY KEY, shelf_life_days INTEGER NOT NULL, source TEXT);
CREATE TABLE IF NOT EXISTS dealers (                   -- hand-compiled SAMPLE of publicly available business contacts; dealers are not users
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, district TEXT, address TEXT, phone TEXT, source TEXT, last_updated TEXT
);
CREATE TABLE IF NOT EXISTS outlook (                   -- written by eval_price.py --export-outlook; shown only where reliable = 1
  market TEXT, commodity TEXT, asof TEXT, model TEXT, expected_change_pct REAL, test_mae_pct REAL, naive_mae_pct REAL, reliable INTEGER,
  PRIMARY KEY (market, commodity)
);

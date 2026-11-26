# AnnaSaathi — भरोसेमंद सौदा, सही दाम

> **A Moderated Trust Layer for Informal Farmgate Trade**  
> https://github.com/manavsetia008/Annasaathi

---

## 👥 Team — FASALFORCE

| Member | Role |
|--------|------|
| **Manav Setia** (Leader) | Backend, algorithms, trust scoring, Flask routes |
| **Manas Jha** | Frontend — HTML templates, CSS, UI/UX |
| **Lakshya Khatri** | Database — schema design, SQL queries, seed data |

---

## 🌾 What is AnnaSaathi?

Indian smallholder farmers sell crops and buy inputs (seeds, fertiliser, pesticide) under **informal verbal agreements** — no receipts, no enforcement, no trust record. The dealer always knows the market rate; the farmer rarely does.

AnnaSaathi is a lightweight web platform that adds a **thin digital trust layer** on top of this existing informal system without trying to replace it. It gives farmers:

- A **public trust score** for every input dealer — before you deal
- **Today's mandi price + MSP** — so you know if the offer is fair
- A **sell-now vs hold advice** based on 7-day price trends
- A way to **log and confirm deals** so your own reputation builds over time
- An **evidence-gated grievance system** to report bad inputs without spam

---

## ✅ Features

### 1. AgriTrust Score (v2)
Weighted, Bayesian reputation score (0–100) for every dealer and farmer on the platform.
- Each deal is weighted by agreed value: `w = log₁₀(agreed_value + 1)`
- Voucher credibility scales with how many unique people they've dealt with
- Bayesian prior prevents cold-start manipulation (new user ≠ 100 score)
- Accounts for responsiveness (replied within 24h) and dispute history
- Formula: `Score = 70 × Reliability + 30 × Responsiveness − Dispute penalty`

### 2. Mandi Price Viewer + MSP Check
- Browse today's wholesale modal price for any crop at any mandi (AGMARKNET data)
- Flags automatically if mandi price < government MSP
- Season-aware: marks crop as in-season or off-season

### 3. Sell-Now vs Hold Advice
- Compares 7-day vs 28-day average mandi price trend
- Labels: **Rising / Falling / Flat** with plain-language advice
- Shelf-life override: perishables always get "Sell now" regardless of trend

### 4. Crop Marketplace & Deal Lifecycle
- Farmers post crop lots; buyers browse and propose a price
- Private negotiation → acceptance → 7-day confirmation window
- Missed window auto-expires and counts against trust score
- Both parties must act — no unilateral manipulation

### 5. Input Dealer Directory
- Browse local dealers by district and crop type
- Trust score visible before you visit
- Admin-only registration (no fake dealer accounts)

### 6. Evidence-Gated Grievance Reporting
- Report bad data or defective inputs — must upload photo proof
- Admin-reviewed before any effect on data
- Prevents trolling while protecting genuine reporters

### 7. Bilingual UI (Hindi + English)
- Full i18n system built in (`i18n.py`)
- Key pages available in Hindi
- Language toggle for rural accessibility

### 8. Privacy-First Auth
- Phone number masked until mutual deal acceptance
- Privacy consent screen shown before registration
- No Aadhaar, no biometric data collected
- Full account deletion available (DPDP Act 2023 compliant)

---

## 🛠 Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.10+, Flask |
| Database | SQLite 3 |
| Frontend | HTML5, Jinja2, CSS3, vanilla JS |
| Security | Werkzeug hashing, CSRF tokens, parameterized queries |
| i18n | Custom key-map (`i18n.py`) — Hindi + English |
| Testing | Python `unittest` — 21 tests, all passing |

---

## 🚀 Setup & Run

```bash
# 1. Clone the repo
git clone https://github.com/manavsetia008/Annasaathi
cd Annasaathi

# 2. Create virtual environment
python -m venv venv

# Windows
.\venv\Scripts\activate
# Linux / macOS
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Seed the database (creates annasaathi.db with demo data)
python seed.py

# 5. Run the app
python app.py
```

Open **http://127.0.0.1:5000** in your browser.

---

## 🔑 Demo Accounts

Seeded automatically by `seed.py`:

| Role | Mobile | Password | Details |
|------|--------|----------|---------|
| **Farmer** | `9876543210` | `farmer123` | Ramesh Kumar — has deal history and listings |
| **Buyer** | `9876543211` | `buyer123` | Suresh Traders — verified buyer |
| **Admin** | `9999999999` | `admin123` | Full moderation + audit access |

---

## 🧪 Running Tests

```bash
python -m unittest discover tests
# Expected: Ran 21 tests in ~1s — OK
```

Tests cover: trust score edge cases, price fetch, trend rule, deal state transitions, security, i18n, and report validation.

---

## 📂 Project Structure

```
annasaathi/
├── app.py              # All Flask routes
├── logic.py            # Business logic (prices, trend, MSP)
├── trust_score.py      # AgriTrust Score v2 algorithm
├── security.py         # Auth & password hashing
├── i18n.py             # Bilingual string map
├── seed.py             # Demo data seeder
├── schema.sql          # Full DB schema
├── create_admin.py     # One-time admin account setup
├── requirements.txt
├── data/
│   ├── mandi_prices.csv    # AGMARKNET wholesale price data
│   ├── msp.csv             # Government MSP by crop & season
│   ├── shelf_life.csv      # Crop perishability in days
│   └── dealers.csv         # Seed dealer directory
├── templates/          # Jinja2 HTML templates
├── static/             # CSS + JS
├── tests/              # Unit tests
└── uploads/            # Evidence photo storage (gitignored)
```

---

## 📌 Note on Data

The original plan was to fetch live mandi prices directly through the AGMARKNET / data.gov.in API so rates would update automatically. We used a static CSV snapshot instead to keep the focus on building out the core features — trust scoring, deal lifecycle, and price advisory logic — without the added complexity of live API integration.

# AnnaSaathi (भरोसेमंद सौदा, सही दाम)

> A Moderated Trust Layer for Informal Farmgate Trade  


> *Built as a B.Tech 3rd Semester Mini Project.*

---

## 👥 Team — FASALFORCE

| Member | Role |
|---|---|
| **Manav Setia** (Leader) | Backend, algorithms & Flask routes |
| **Manas Jha** | Frontend, HTML templates & styling |
| **Lakshya Khatri** | Database, schema design & seed data |

---

## 🌾 About the Project

In India, small farmers often sell their crops and buy inputs through **informal verbal deals** without any receipts, price transparency, or trust records. Dealers know the market rates, but farmers usually don't.

**AnnaSaathi** is a simple web platform that adds a digital trust layer on top of these everyday deals:
- **Trust Scores:** Public reliability score for dealers and farmers based on past completed deals.
- **Mandi Rates & MSP:** View daily wholesale prices and government MSP benchmarks before negotiating.
- **Sell vs Hold Advice:** Simple trend-based recommendations (Rising / Falling / Flat) based on recent market movement.
- **Deal Tracking:** Record proposed and confirmed deals with mutual confirmation.
- **Grievance System:** Report defective inputs or wrong prices with photo proof.

---

## ✅ Features

### 1. AgriTrust Score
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
| Testing | Python `unittest` — 22 tests, all passing |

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
# Expected: Ran 22 tests in ~1s — OK
```

Tests cover: trust score edge cases, price fetch, trend rule, deal state transitions, security, i18n, and report validation.

---

## 📂 Project Structure

```
Annasaathi/
├── app.py              # Main Flask application & routing
├── logic.py            # Core business rules (pricing, trend heuristics, sweeps)
├── trust_score.py      # AgriTrust Score computation algorithm
├── security.py         # Session management, authentication, CSRF guards
├── i18n.py             # Server-side bilingual translation mapping
├── seed.py             # Database initialization & sample data loader
├── schema.sql          # Relational SQLite database schema
├── create_admin.py     # Administrative account provisioner
├── requirements.txt    # Project runtime dependencies
├── data/
│   ├── mandi_prices.csv    # Modal price records (AGMARKNET data)
│   ├── msp.csv             # Central MSP baseline values by crop
│   ├── shelf_life.csv      # Crop shelf-life & perishability limits
│   └── dealers.csv         # Directory of verified local input dealers
├── templates/          # Jinja2 HTML views (Hindi & English supported)
├── static/             # Static assets (unified CSS stylesheet)
├── tests/              # Automated unit tests (unittest)
└── uploads/            # Evidence image storage (secured with .gitkeep)
```

---

## 📌 Data Note

- Mandi rates and MSP data are sourced from AGMARKNET datasets.
- Static CSV snapshots are used so the project runs smoothly offline without needing live API keys.

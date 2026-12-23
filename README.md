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
- **Sell Now vs Wait Advice:** Compares latest mandi rates with 95% of MSP, plus a perishable shelf-life override (≤7 days).
- **Deal Tracking & Timeline:** Card-based negotiations with mutual confirmation, masked phone unlock, and a step-by-step deal timeline (`/deal/<id>`).
- **Grievance System:** Report defective inputs with invoice, batch number, and EXIF-stripped photo proof (SHA-256 digest).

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
- Browse wholesale modal prices across regional mandis (real AGMARKNET snapshot via `data.gov.in`, `2026-12-23`)
- Displays latest modal rate alongside official government MSP benchmarks (or "No MSP" for crops without one, like Potato and Onion)
- Filterable by market name and commodity with sortable date and price columns

### 3. Sell Now vs Wait Advice
- Compares latest mandi modal price against 95% of government MSP (where notified)
- Labels: **Good to Sell** / **Below MSP (Hold)** / **No MSP for this crop** with plain-language guidance
- Shelf-life override: perishable crops (≤7 days shelf life, like Tomato) always advise "Sell now"

### 4. Crop Marketplace & Deal Lifecycle
- Farmers post crop lots; buyers browse and propose a price (expired lots are hidden and blocked from new deals)
- Card-based **Active Negotiations** and **Past Deals** in `My Deals`
- Click any deal to open its full **Deal Timeline** (`/deal/<id>`) showing listing, negotiation, confirmation, expiry blame, and disputes
- Missed 7-day window auto-expires and counts against trust score; buyers can reopen an expired deal if the lot is still open; listing closes on confirmation
- Personal deal history shown on trader profiles (`Your Deal History with ...`)

### 5. Input Dealer Directory
- Browse regional dealers by district and address
- Live AgriTrust score reflecting open and resolved quality notices
- Curated sample directory (no unverified dealer signups)

### 6. Evidence-Gated Grievance Reporting
- Report defective inputs with invoice, batch number, and optional photo proof (EXIF/GPS stripped + SHA-256 digest)
- Generates an expiring 48-hour dealer response link and printable Agricultural Officer notice
- Unanswered notices escalate automatically to unresolved after 48 hours

### 7. Bilingual UI (Hindi + English)
- Full i18n system built in (`i18n.py`)
- Key pages available in Hindi
- Language toggle for rural accessibility

### 8. Privacy-First Auth
- Phone number masked until mutual deal acceptance
- Privacy consent screen shown before registration
- No Aadhaar, no biometric data collected
- Full account deletion available (DPDP Act 2023 compliant)

### 9. Tabbed Admin Moderation Workbench
- Clickable KPI strip (`Open Crop Lots`, `Flagged Deals`, `Pending Notices`, `Confirmed Trades`)
- Focused tabs for **Flagged Deals** (cards with `Clear Flag` / `Log Dispute`), **Quality Notices** (`Needs Review` vs `Responded & Closed`), and clickable **Audit Log**
- Built-in **Demo Clock Simulator** (`+24h` / `+48h`) to demonstrate 7-day expiry and 48-hour notice escalation live

---

## 📸 Screenshots

### Home Page (English & हिंदी)
![AnnaSaathi Home Page](static/screenshots/home.png)
![AnnaSaathi Home Page in Hindi](static/screenshots/home_hindi.png)

### Mandi Rates & MSP Advisory
![Mandi Rates and MSP Advisory](static/screenshots/prices.png)

### Crop Marketplace (with Trust Scores & Prior Deal History)
![Crop Marketplace](static/screenshots/listings.png)

### My Deals (Active Negotiations & Past Deals)
![My Deals](static/screenshots/my_deals.png)

### Deal Timeline & Flexible 1–7 Day Deadline
![Deal Timeline](static/screenshots/deal_timeline.png)

### Input Dealers Directory
![Input Dealers Directory](static/screenshots/dealers.png)

### Quality Notice (48-Hour Window & SHA-256 Digest)
![Quality Notice](static/screenshots/notice.png)

### Admin Moderation Workbench
![Admin Moderation Queue](static/screenshots/admin.png)

---

## 🛠 Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.10+, Flask 3.x |
| Database | SQLite 3 (12 relational tables) |
| Frontend | HTML5, Jinja2, modular Vanilla CSS3 (`style.css`, `components.css`), vanilla JS |
| Image & Evidence | Pillow (EXIF/GPS stripping), `hashlib` (SHA-256 digest), `secrets` (48h reply tokens) |
| Security | Werkzeug hashing, CSRF tokens, rate limiting, parameterized SQL queries |
| i18n | Custom key-map (`i18n.py`) — Hindi + English |
| Testing | Python `unittest` — 30 tests, all passing |

---

## 🚀 Setup & Run

### First-Time Setup
```bash
# 1. Clone the repo
git clone https://github.com/manavsetia008/Annasaathi
cd Annasaathi

# 2. Create and activate virtual environment
python -m venv venv
.\venv\Scripts\activate      # Windows
# source venv/bin/activate   # Linux / macOS

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create & seed the database (creates annasaathi.db with demo data)
python seed.py

# 5. Start the app
python app.py
```

### Running Again Later
Once `venv` and `annasaathi.db` are already set up, you only need:
```bash
.\venv\Scripts\activate      # Windows (or: source venv/bin/activate)
python app.py
```

Open **http://127.0.0.1:5000** in your browser. *(Re-run `python seed.py` only if you want to reset demo data.)*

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
# Expected: Ran 30 tests in ~7s — OK
```

Tests run on isolated temporary SQLite databases (no prior `seed.py` needed) and cover: trust score edge cases, No-MSP and perishable advice, expired lot filtering, deal reopening and state transitions, security, i18n, and upload validation.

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
│   ├── mandi_prices.csv    # Real AGMARKNET mandi modal prices (1,838 rows, 2026-12-23)
│   ├── msp.csv             # Central MSP baseline values by crop
│   ├── shelf_life.csv      # Crop shelf-life & perishability limits
│   └── dealers.csv         # Directory of verified local input dealers
├── templates/          # Jinja2 HTML views (incl. deal_detail.html, admin.html, Hindi & English)
├── static/             # style.css, components.css, and screenshots/
├── tests/              # Automated unit tests (unittest)
└── uploads/            # Evidence image storage (secured with .gitkeep)
```

---

## 📌 Data Note

- `mandi_prices.csv` contains **1,838 real AGMARKNET mandi price records** across 25 states/UTs for 5 crops (`Wheat`, `Paddy (Common)`, `Potato`, `Onion`, `Tomato`), downloaded from `data.gov.in` (*Current Daily Price of Various Commodities from Various Markets*, resource `9ef84268-d588-465a-a308-a864a43d0070`, snapshot dated `2026-12-23`).
- `msp.csv` contains official MSP values from DESAGRI statements (with 2026–27 / 2027–28 entries marked for verification).
- Static CSV snapshots are used so the project runs smoothly offline without needing live API keys.

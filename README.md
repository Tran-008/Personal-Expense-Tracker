<div align="center">

<img src="./assets/banner.svg" alt="Personal Expense Tracker — Zero-JS Python Flask PWA" width="100%" />

<br/><br/>

[![Python](https://img.shields.io/badge/Python-3.9+-0f172a?style=for-the-badge&logo=python&logoColor=3776AB)](https://python.org)
[![Flask](https://img.shields.io/badge/Flask-3.0+-0f172a?style=for-the-badge&logo=flask&logoColor=FFFFFF)](https://flask.palletsprojects.com/)
[![Zero JS](https://img.shields.io/badge/JavaScript-0_KB-0f172a?style=for-the-badge&color=34D399)](#how-it-works)
[![Upstash Redis](https://img.shields.io/badge/Upstash-Redis-0f172a?style=for-the-badge&logo=redis&logoColor=DC382D)](https://upstash.com/)
[![Supabase](https://img.shields.io/badge/Supabase-Auth_%26_RLS-0f172a?style=for-the-badge&logo=supabase&logoColor=3ECF8E)](https://supabase.com/)
[![Vercel](https://img.shields.io/badge/Vercel-Serverless-0f172a?style=for-the-badge&logo=vercel&logoColor=FFFFFF)](https://vercel.com/)

**A mobile-first personal expense tracker with monthly budgets, spend forecasting, and multi-device sync — written entirely in Python (`Flask` + `Jinja2`) with zero JavaScript and no build step.**

</div>

---

## 📱 Screenshots

| Home | Add Expense | Sign In |
| :---: | :---: | :---: |
| <img src="docs/screenshot-home.png" alt="Home screen" width="240"/> | <img src="docs/screenshot-add.png" alt="Add expense screen" width="240"/> | <img src="docs/screenshot-signin.png" alt="Sign in screen" width="240"/> |

<div align="center">
  <img src="docs/screenshot-desktop.png" alt="Desktop layout" width="90%" />
</div>

---

## ✨ Features

- **Core Expense Ledger:** Record, edit, search, and filter daily expenses by month, category, and text — with an instant **6-second Undo toast** powered purely by CSS animations.
- **Smart Monthly Budgets & Forecasting:** Tracks remaining budget, daily safe spend, spending pace forecast (*"at this pace you'll spend ₹X by month end"*), carry-forward budgets, and 80% / over-limit category warnings.
- **Insights & 12-Month Chart:** Monthly totals, daily averages, month-over-month delta, highest-spend category highlight, and 12-month history.
- **Optional Modules (under *More*):** Automated **recurring expenses** (rent, subscriptions, EMIs) and **income & savings** tracking.
- **Zero-JS Mobile-First UI:** Floating pill tab bar on mobile, adaptive desktop sidebar, light/dark mode, Indian rupee formatting (`₹12,34,567.50`), CSS view transitions, and PWA *Add to Home Screen* manifest.
- **Data Portability & Security:** CSV export (formula-injection safe), full JSON backup/import, strict CSP with zero JS, and optional **Supabase Auth + Row-Level Security** using `HttpOnly` cookies and connection pooling (`http_pool.py`).

---

## 🏗️ How It Works

```text
Browser ──► Flask routes (app.py) ──► logic.py (budgets & recurring) ──► storage.py ──► JSON / Upstash Redis / Supabase RLS
   ▲                │
   └── HTML page ◄──┘   Server-rendered Jinja2 templates (templates/) + cached style.css
```

| Storage Mode | Backend | Persistence |
| :--- | :--- | :--- |
| **Local Computer** | Atomic JSON files in `data/` | Permanent |
| **Vercel + Upstash** | Upstash Redis REST API (`UPSTASH_REDIS_REST_*` / `KV_REST_API_*`) | Permanent |
| **Vercel + Supabase** | Supabase Auth (`HttpOnly` cookies) + Postgres RLS (`supabase/setup.sql`) | Multi-device permanent |

---

## 🚀 Quick Start (Run Locally)

Requires **Python 3.9+**:

```bash
git clone https://github.com/Tran-008/Personal-Expense-Tracker.git
cd Personal-Expense-Tracker

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python app.py
```

Open `http://127.0.0.1:5000`. Data is stored locally in `data/`.

---

## ⚙️ Configuration & Guides

<details>
<summary><b>🔑 Environment Variables</b></summary>

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `APP_UTC_OFFSET_MINUTES` | `330` | Timezone offset in minutes (`330` = IST `+05:30`) |
| `PORT` | `5000` | Server port for `python app.py` |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | unset | Enables multi-device accounts and Supabase RLS storage |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | unset | Persistent Upstash Redis backend (`KV_REST_API_*` also supported) |
| `ANDROID_APK_URL` | unset | Displays a *Download Android app* button under *More* |
| `ANDROID_PACKAGE`, `ANDROID_SHA256` | unset | Serves `/.well-known/assetlinks.json` for Android TWA |

</details>

<details>
<summary><b>📂 Project Structure & Routes</b></summary>

```text
Personal-Expense-Tracker/
├── app.py               # Flask routes, cookies, CSP headers & request validation
├── logic.py             # Pure Python budget, forecast, recurring & CSV logic
├── storage.py           # Local JSON, Upstash Redis & Supabase storage backends
├── auth.py              # Supabase Auth REST integration
├── http_pool.py         # Persistent HTTP connection pool for low-latency DB calls
├── supabase/setup.sql   # Postgres schema & strict RLS policies
├── templates/           # Jinja2 pages (home, expenses, add, budget, insights, more, auth)
├── assets/              # PWA icons (180, 192, 512, maskable)
└── tools/make_icons.py  # Icon generator helper
```

</details>

<details>
<summary><b>☁️ Supabase & Android TWA Setup</b></summary>

1. Create a project on [supabase.com](https://supabase.com) and run [`supabase/setup.sql`](supabase/setup.sql) in the SQL Editor.
2. Add `SUPABASE_URL` and `SUPABASE_ANON_KEY` to Vercel Environment Variables (never `service_role`).
3. Configure Auth **Site URL** and email templates (`/auth/confirm?token_hash={{ .TokenHash }}&type=email|recovery`).
4. For Android full-screen TWA packaging, wrap your deployed HTTPS URL with PWABuilder or Bubblewrap and set `ANDROID_PACKAGE` + `ANDROID_SHA256`.

</details>

---

<div align="center">

Built by **[Tran-008](https://github.com/Tran-008)**

</div>

# 💸 Expense Tracker

A mobile-first personal expense tracker with monthly budgets. Run it on your own
computer or host it on Vercel, then add it to your phone's home screen so it opens like an
app. It is written **entirely in Python** (Flask plus the standard library), with **no
JavaScript** and no build step.

| Home | Add | Sign in |
|------|-----|---------|
| ![Home](docs/screenshot-home.png) | ![Add expense](docs/screenshot-add.png) | ![Sign in](docs/screenshot-signin.png) |

![Desktop](docs/screenshot-desktop.png)

## Features

**Core**
- **Record daily expenses** with an amount, category, date and optional note
- **Edit and delete** any expense, with a quick **Undo** popup after deleting
- **Categories:** 8 built-in ones, or type a new one. The most-used ones are shown first
- **Search and filter** by month, category and text
- **Save and retrieve:** data is stored automatically and is there next time you open it

**Budgets**
- **Monthly budget** with money left, progress bar, and how much you can spend per day
- **Spending forecast:** "at this pace you'll spend ₹X by month end"
- **Category limits** (optional), with warnings at 80% and when over
- A budget **carries forward** to later months until you change it

**Insights**
- Total, per-day average and change compared with last month
- Category breakdown with the **highest spending category** marked
- Biggest expenses and a 12-month chart

**Optional features** (off by default, switch on under *More*)
- **Recurring expenses:** rent, subscriptions and EMIs are added automatically each month
- **Income and savings:** log income and see how much you saved each month

**Everything else**
- Mobile-first layout with a bottom tab bar (turns into a sidebar on big screens)
- Soft, fully rounded design: floating pill tab bar, round buttons and fields, category emoji icons
- Light and dark mode, Indian rupee formatting (₹12,34,567.50)
- **Add to home screen** support (web app manifest and icons)
- Export to CSV, full JSON backup, and import
- **Accounts (optional, with Supabase):** create an account, sign in, sign out, reset your password. Every user's data is separate and follows them to any device
- **Android app option:** a Download APK button, plus everything needed to build the APK from this site
- Fast on phones, including iPhone Safari (see *Speed*)

## Accounts with Supabase (optional)

Without any settings the app is anonymous: each browser gets a private ID. If you connect
**Supabase**, everybody must **create an account and sign in**, and each user gets their own
private data that follows them across devices.

**How it works.** Sign-in is handled by Supabase Auth (email and password), called from the
server. The session lives in two `HttpOnly` cookies, so passwords and tokens never touch
JavaScript. Each user's data is one row in a `expense_data` table. The app uses the user's
own token for every database call, and **Row Level Security** in the database allows a user
to read and write only the row that belongs to them. The app never holds a powerful
"service" key, only the public anon key. Short-lived tokens are renewed quietly in the
background.

### Set it up (about 10 minutes)

1. Create a project at [supabase.com](https://supabase.com).
2. **SQL Editor → New query**: paste the contents of [`supabase/setup.sql`](supabase/setup.sql) and run it.
3. **Project Settings → API** (or **API Keys**): copy the **Project URL** and the **anon / publishable** key.
4. In Vercel, **Settings → Environment Variables**, add:

   | Name | Value |
   |------|-------|
   | `SUPABASE_URL` | your Project URL, like `https://abcd1234.supabase.co` |
   | `SUPABASE_ANON_KEY` | the anon (publishable) key. **Never** use the `service_role` key |

5. Redeploy.
6. In Supabase go to **Authentication → URL Configuration** and set **Site URL** to your
   Vercel address (for example `https://your-app.vercel.app`).
7. **Authentication → Emails → Templates**, edit these two so the links come back to the app
   (the app reads the link on the server, so no JavaScript is needed):
   - **Confirm signup:** `<a href="{{ .SiteURL }}/auth/confirm?token_hash={{ .TokenHash }}&type=email">Confirm your email</a>`
   - **Reset password:** `<a href="{{ .SiteURL }}/auth/confirm?token_hash={{ .TokenHash }}&type=recovery">Reset your password</a>`

   *Simpler option:* under **Authentication → Sign In / Providers → Email**, turn off
   **Confirm email**. People are then signed in right after creating an account, and only
   the reset-password template is needed.

When Supabase is connected it takes over from Upstash and the local files. Existing anonymous
data is not moved automatically: use **Backup JSON** before, and **Import** after signing in.

**Good to know.** Supabase's built-in email sender is limited to a few emails per hour, so for
real users set up your own SMTP provider under *Authentication → SMTP*. Two devices editing
at the same moment: the last save wins. Deleting an account is done in the Supabase dashboard.

## Quick start (run locally)

You need Python 3.9 or newer.

```bash
git clone https://github.com/<your-username>/<your-repo>.git
cd <your-repo>

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python app.py
```

Open <http://127.0.0.1:5000>. Your data is saved in the `data/` folder.
Set the `PORT` environment variable to use another port.

## The screens

| Screen | What it is for |
|--------|----------------|
| **Home** | Budget card (left / over), spending per day, alerts, top category, recent expenses |
| **Expenses** | Full list grouped by day. Search and filters are tucked behind one button. Tap a row to edit or delete |
| **+ Add** | Big amount box, tap a category chip, pick the date. Add expense or income |
| **Budget** | Set the monthly budget and optional category limits for any month |
| **Insights** | Where the money went, comparison with last month, 12-month chart |
| **More** (top-right icon) | Turn optional features on or off, export, backup, import, install help |

## How it works

The app is a classic server-rendered web app. Every tap is a normal request to the server,
and the server answers with a finished HTML page.

```
Browser ──► Flask routes (app.py) ──► logic.py (calculations) ──► storage.py ──► file / Redis
   ▲                │
   └── HTML page ◄──┘   rendered from templates/ (Jinja2)
```

- **No JavaScript.** Filters are plain `GET` forms. Category chips are styled radio
  buttons. The "Search & filter" panel is an HTML `<details>` element. The undo popup
  and its countdown are CSS animations.
- **Undo.** Deleting an expense moves it into a one-item "trash" with a timestamp. For
  the next 6 seconds the page shows a popup with an Undo button, which puts it back.
  The popup fades away by itself.
- **Budgets.** A budget saved for a month applies to that month and every later month,
  until a newer one is saved. So you set it once, and change it only when it changes.
- **Recurring expenses.** Whenever you open the app, it checks every active rule and adds
  the expenses that have become due. It catches up on months you missed (up to 3 years),
  and each month is added only once, even if you delete the auto-added expense.
  A day above 28 is not allowed, so every month has the date.
- **Validation.** Everything is checked on the server: real dates, amounts above 0 and
  below 1 billion, text length limits. If something is wrong the form is shown again with
  an error and what you typed is kept.
- **Visitors.** Without Supabase, the first visit sets a random ID in a cookie (`uid`) and your
  data is stored under that ID. Clearing cookies loses access, so back up now and then. With
  Supabase, accounts replace this (see *Accounts*).
- **Time zone.** Servers run in UTC, so "today" uses a fixed offset (India, +05:30, by
  default). Change it with `APP_UTC_OFFSET_MINUTES`.

### Storage

| Where it runs | Backend | Permanent? |
|---------------|---------|------------|
| Your computer | one JSON file per visitor in `data/` | Yes |
| Vercel with Upstash Redis connected | Upstash Redis over its REST API | Yes |
| Vercel with nothing connected | temporary files in `/tmp` | **No**, may be wiped |

Redis is used when `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` (or Vercel's
`KV_REST_API_URL` and `KV_REST_API_TOKEN`) are set. When nothing is connected on Vercel,
a yellow warning is shown at the top of the page. Files are written to a temporary file
first and then swapped in, so a crash cannot leave a half-written file.

### Data format

Backup files and stored data use the same JSON:

```json
{
  "expenses":  [{ "id": 1, "date": "2026-12-01", "amount": 250.0,
                  "category": "Food", "description": "Lunch" }],
  "categories": ["Food", "Transport", "Shopping", "Bills", "Entertainment", "Health", "Education", "Other"],
  "budgets":   { "2026-12": { "total": 30000, "categories": { "Food": 6000 } } },
  "settings":  { "income": false, "recurring": false },
  "income":    [{ "id": 1, "date": "2026-12-01", "amount": 52000, "source": "Salary" }],
  "recurring": [{ "id": 1, "name": "House rent", "amount": 9000, "category": "Bills",
                  "day": 1, "start": "2026-12", "active": true, "last": "2026-12" }]
}
```

Older backups that contain only `expenses` still import fine. Importing skips invalid
rows and rows that already exist, so importing the same file twice adds nothing.

## Routes

| Method | Path | What it does |
|--------|------|--------------|
| GET | `/`, `/expenses`, `/insights`, `/budget` | Main screens. Accept `?m=YYYY-MM` |
| GET / POST | `/add` | Add an expense (`?type=income` for income, when switched on) |
| GET / POST | `/edit/<id>` | Edit an expense |
| POST | `/delete/<id>`, `/undo` | Delete, and undo the last delete |
| POST | `/budget` | Save the budget for a month |
| GET | `/more` | Settings, data and install help |
| POST | `/settings/<income\|recurring>/<on\|off>` | Switch an optional feature on or off |
| GET / POST | `/income`, `/recurring` | Optional screens (redirect to More while off) |
| GET | `/export.csv`, `/export.json` | Download expenses as CSV, or a full backup |
| POST | `/import` | Upload a JSON backup (up to 1 MB) |
| GET / POST | `/login`, `/signup`, `/forgot`, `/auth/confirm`, `/reset` | Accounts (only when Supabase is connected) |
| POST | `/logout` | Sign out |
| GET | `/manifest.webmanifest`, `/icon-*.png`, `/.well-known/assetlinks.json` | Files for "Add to home screen" and the Android app |

## Project structure

```
.
├── app.py              # Flask app: routes and request handling
├── logic.py            # Calculations, validation, budgets, recurring rules (no Flask)
├── storage.py          # File, Upstash Redis and Supabase storage backends
├── auth.py             # Supabase sign-in, sign-up, password reset (REST)
├── http_pool.py        # HTTP client that reuses connections (speed)
├── supabase/setup.sql  # Database table and security rules for Supabase
├── templates/          # Jinja2 pages (home, expenses, add, budget, insights, more, ...)
│   ├── base.html       # Page frame: tab bar, toast
│   ├── _ui.html        # Icons, month switcher, expense rows
│   └── style.css       # Styles (mobile first), included inline into each page
├── assets/             # App icons used for "Add to home screen"
├── tools/make_icons.py # Redraws the icons (needs Pillow, optional)
├── docs/               # Screenshots for this README
└── requirements.txt    # Just Flask
```

## Deploy to Vercel

Vercel detects `app.py` as a Flask app automatically, so no config file is needed.

**Option A: command line**
```bash
npm i -g vercel
vercel            # preview deployment
vercel --prod     # production deployment
```

**Option B: GitHub.** Push the project to GitHub, then in Vercel choose
**Add New → Project** and import it.

### Make your data permanent

Vercel's disk is temporary, so connect a database or your expenses can disappear.

1. In your Vercel project, open the **Storage** (or **Marketplace**) tab.
2. Add **Upstash Redis** and pick the free plan and a region near you.
3. Connect it to your project for all environments.
4. **Redeploy.** New settings only apply to new deployments.

Vercel sets `KV_REST_API_URL` and `KV_REST_API_TOKEN` and the app picks them up. The
yellow warning disappears once it works.

## Android app (APK)

The app already installs from the browser (see below). For a real Android app that opens
full screen with no browser bar, you can wrap this website as a **Trusted Web Activity**. It
loads your live site, so the app is tiny and always up to date. **An APK file is not
included here:** it has to be built and signed with your own key, and this project does not
contain a build.

1. Deploy the site (it must be on HTTPS).
2. Go to [pwabuilder.com](https://www.pwabuilder.com), enter your site's address, and choose
   **Package for stores → Android**. (Or use the command-line tool
   [Bubblewrap](https://github.com/GoogleChromeLabs/bubblewrap).) Download the package.
3. It gives you a signed `.apk` plus the signing key's **SHA-256 fingerprint** and the
   **package name** (for example `app.vercel.yourapp`).
4. In Vercel add `ANDROID_PACKAGE` (the package name) and `ANDROID_SHA256` (the fingerprint;
   separate several with commas). The site then publishes `/.well-known/assetlinks.json`,
   which is what lets the app hide the browser bar.
5. Put the `.apk` somewhere people can download it, for example a GitHub Release, and add its
   address as `ANDROID_APK_URL` in Vercel.
6. Redeploy. A **Download Android app (APK)** button now appears under **More**.

Keep your signing key safe: you need the same key for every future update. If PWABuilder
reports that a service worker is missing, say so and a tiny one can be added (this project
has none because it is JavaScript-free).

## Speed

- **Connection reuse.** The server keeps its connection to the database open between
  requests instead of opening a new secure connection every time. That is the biggest saving
  for the account version.
- **Cached stylesheet.** The CSS is a separate file that browsers keep for a year, so every
  page after the first is only about 1.4 KB of compressed HTML (Vercel compresses responses
  automatically).
- **Back button is instant.** Pages are sent with `private, no-cache` instead of `no-store`,
  so Safari and Chrome can restore a page straight from memory when you go back.
- **Smooth navigation.** Page changes use CSS view transitions where supported (Chrome and
  Safari 18.2+), and the tab bar stays still.
- **iPhone details.** No web fonts or images to load, safe-area spacing, no 300 ms tap delay,
  and inputs sized to avoid Safari's zoom-on-focus.
- **The one setting that matters most:** make the Vercel function run **near your Supabase
  database**. Pick the same region for both (for example both in Mumbai/`bom1`) under
  **Vercel → Settings → Functions → Function Region**. Each page makes one or two database
  calls, so distance adds up.

## Add to your home screen

- **Android (Chrome):** menu (⋮) → *Add to Home screen* or *Install app*
- **iPhone (Safari):** Share button → *Add to Home Screen*

It then opens full screen with its own icon. The app needs an internet connection to
work, because it has no offline mode.

## Configuration

| Environment variable | Default | Meaning |
|----------------------|---------|---------|
| `APP_UTC_OFFSET_MINUTES` | `330` | Your time zone offset in minutes (330 = India) |
| `PORT` | `5000` | Port for `python app.py` |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | not set | Turns on accounts and Supabase storage |
| `ANDROID_APK_URL` | not set | Shows a *Download Android app* button under More (must start with https:// or http://) |
| `ANDROID_PACKAGE`, `ANDROID_SHA256` | not set | Published at `/.well-known/assetlinks.json` for the Android app |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | not set | Redis connection (alternative names: `KV_REST_API_URL`, `KV_REST_API_TOKEN`) |

## Security notes

- All user text is escaped by Jinja2, so a note like `<script>` is shown as text.
- A strict Content-Security-Policy is sent, and the pages use no JavaScript at all.
- Visitor IDs are checked against a strict pattern, so a forged cookie cannot reach other
  files on the server. Sign-in tokens are checked by Supabase on every database call, so a
  forged token reads and writes nothing.
- Emailed links open a confirmation page first and act only when you tap the button, so mail
  scanners cannot use them up. Sign-up and password reset give the same answer whether or not an
  email has an account.
- CSV export prefixes cells starting with `=`, `+`, `-` or `@` so spreadsheets don't run them.
- Uploads are limited to 1 MB. Storage limits: 5000 expenses, 2000 income entries, 50
  recurring rules per visitor.
- The cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` over HTTPS.

## Limitations

- Without Supabase, identity is cookie-based: data does not follow you between browsers or
  devices unless you use backup and import.
- With accounts, the whole expense book is one row, so two devices saving at the same moment
  means the last save wins.
- All amounts are in rupees. There is no multi-currency support.
- No offline mode. Recurring expenses are added when the app is opened, not by a
  background job.
- Money is stored as decimal numbers rounded to 2 places.

## Ideas for later

Rename or delete categories, budget rollover of unspent money, charts by date range,
sign-in with Google, multi-currency support, an offline mode.

## License

Add a `LICENSE` file (for example MIT) before publishing.

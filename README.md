# Expense Tracker (Python + Flask)

Record daily expenses, categorise them, see totals, monthly spending and your
highest-spending category. Pure Python (Flask + standard library). No JavaScript.

## Run on your computer

```bash
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. Data is saved in the `data/` folder.

## Deploy to Vercel

Vercel detects `app.py` (a Flask app) automatically. No config file is needed.

**Option A: command line**
```bash
npm i -g vercel
vercel          # first deploy (preview)
vercel --prod   # production
```

**Option B: GitHub**
Push this folder to a GitHub repo, then in Vercel choose *Add New → Project → Import*.

### Make data permanent (important)

Vercel's disk is temporary, so without a database your expenses can disappear.
To keep them:

1. In your Vercel project open **Storage / Marketplace** and add **Upstash Redis** (free plan available).
2. Connect it to the project. Vercel sets `KV_REST_API_URL` and `KV_REST_API_TOKEN` for you.
3. Redeploy. The app uses them automatically. The yellow warning at the top disappears.

Each visitor gets a private, random ID stored in a cookie, so people never see each
other's expenses. Clearing cookies means losing access, so use **Backup JSON** now and then.
**Import** restores a backup and also accepts the `expenses.json` from the desktop versions.

### Settings (environment variables, optional)

| Name | Default | Meaning |
|------|---------|---------|
| `APP_UTC_OFFSET_MINUTES` | `330` | Your time zone offset, so "today" is correct (330 = India) |

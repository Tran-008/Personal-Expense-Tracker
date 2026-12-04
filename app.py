"""
Personal Expense Tracker - web version (Python + Flask, no JavaScript)

Features
  - Record daily expenses (date, amount, category, description); edit & delete
  - Categorise spending (built-in + your own categories)
  - Total, monthly and average-per-month expenses
  - Highest spending category, with charts
  - Search and filter by month / category
  - Save and retrieve records; export CSV / JSON; import JSON backups
    (works with the expenses.json from the desktop versions)

Run locally:  python app.py   ->  http://127.0.0.1:5000
Deploy:       see README.md (Vercel detects this file automatically)
"""

import csv
import io
import json
import math
import os
import secrets
from datetime import datetime, timedelta, timezone

from flask import Flask, Response, g, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from storage import UID_RE, make_store

DEFAULT_CATEGORIES = ["Food", "Transport", "Shopping", "Bills",
                      "Entertainment", "Health", "Education", "Other"]
MAX_EXPENSES = 5000
COOKIE = "uid"
DATE_FMT = "%Y-%m-%d"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1_000_000  # 1 MB upload limit
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
store = make_store()

# Servers run in UTC; use your own time zone so "today" is right for you.
# Default is India (UTC+05:30). Change with APP_UTC_OFFSET_MINUTES.
TZ = timezone(timedelta(minutes=int(os.environ.get("APP_UTC_OFFSET_MINUTES", "330"))))

MESSAGES = {
    "added": "Expense added.",
    "updated": "Expense updated.",
    "deleted": "Expense deleted.",
    "bad_file": "That file could not be read. Upload an expenses.json backup.",
}
ERRORS = {
    "bad_date": "Enter a valid date.",
    "bad_amount": "Enter an amount greater than 0.",
    "bad_category": "Choose or type a category.",
    "too_many": f"Limit reached: at most {MAX_EXPENSES} expenses are stored.",
    "save_failed": "Could not save your data. Please try again.",
}


# ---------------------------------------------------------------- helpers
def today():
    return datetime.now(TZ).date()


def inr(value):
    """Format as Indian rupees with lakh/crore grouping: 1234567.5 -> ₹12,34,567.50"""
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    if len(whole) > 3:
        head, tail, parts = whole[:-3], whole[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return f"{sign}₹{whole}.{frac}"


app.jinja_env.filters["inr"] = inr


def hue(name):
    """Stable colour for a category name."""
    return sum(ord(c) for c in name) * 37 % 360


def month_label(m):
    return datetime.strptime(m + "-01", DATE_FMT).strftime("%b %Y")


def valid_record(e):
    try:
        datetime.strptime(e["date"], DATE_FMT)
        return (isinstance(e["id"], int) and isinstance(e["amount"], (int, float))
                and isinstance(e["category"], str) and e["category"]
                and isinstance(e.get("description", ""), str))
    except (KeyError, TypeError, ValueError):
        return False


@app.before_request
def identify_visitor():
    uid = request.cookies.get(COOKIE, "")
    g.new_uid = not UID_RE.match(uid)
    g.uid = secrets.token_urlsafe(18) if g.new_uid else uid


@app.after_request
def finish(resp):
    if g.get("new_uid"):
        resp.set_cookie(COOKIE, g.uid, max_age=60 * 60 * 24 * 730, httponly=True,
                        samesite="Lax", secure=request.is_secure)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'")
    resp.headers["Cache-Control"] = "no-store"
    return resp


def load():
    data = store.load(g.uid)
    expenses = [e for e in data.get("expenses", []) if isinstance(e, dict) and valid_record(e)]
    cats = list(DEFAULT_CATEGORIES)
    for c in data.get("categories", []):
        if isinstance(c, str) and c not in cats:
            cats.append(c)
    return expenses, cats


def save(expenses, cats):
    store.save(g.uid, {"expenses": expenses, "categories": cats})


def parse_expense(fields, cats):
    """Validate user input. Returns (record_without_id, error_code)."""
    d = str(fields.get("date", "")).strip()
    try:
        datetime.strptime(d, DATE_FMT)
    except ValueError:
        return None, "bad_date"
    try:
        amount = float(str(fields.get("amount", "")).strip().replace(",", ""))
    except ValueError:
        return None, "bad_amount"
    if not math.isfinite(amount) or amount <= 0 or amount > 1e9:
        return None, "bad_amount"
    cat = " ".join(str(fields.get("category", "")).split())[:30]
    if not cat:
        return None, "bad_category"
    for existing in cats:  # reuse the existing spelling ("food" -> "Food")
        if existing.lower() == cat.lower():
            cat = existing
            break
    else:
        cat = cat[0].upper() + cat[1:]
    desc = str(fields.get("description", "")).strip()[:200]
    return {"date": d, "amount": round(amount, 2), "category": cat, "description": desc}, None


# ------------------------------------------------------------------ pages
def render_home(form=None, error=None, edit_id=None, status=200):
    expenses, cats = load()

    month = request.args.get("month", "")
    cat_f = request.args.get("category", "")
    q = request.args.get("q", "").strip()[:60]
    if edit_id is None:
        edit_id = request.args.get("edit", type=int)

    items = [e for e in expenses
             if (not month or e["date"].startswith(month))
             and (not cat_f or e["category"] == cat_f)
             and (not q or q.lower() in (e.get("description", "") + " " + e["category"]).lower())]
    items.sort(key=lambda e: (e["date"], e["id"]), reverse=True)

    # --- calculations: totals, monthly, highest category
    grand = round(sum(e["amount"] for e in expenses), 2)
    monthly_all = {}
    for e in expenses:
        monthly_all[e["date"][:7]] = monthly_all.get(e["date"][:7], 0) + e["amount"]
    monthly = sorted((m, round(v, 2)) for m, v in monthly_all.items())
    latest = monthly[-1] if monthly else None
    avg = round(sum(v for _, v in monthly) / len(monthly), 2) if monthly else 0

    by_cat = {}
    for e in items:
        by_cat[e["category"]] = by_cat.get(e["category"], 0) + e["amount"]
    cat_rows = sorted(((c, round(v, 2)) for c, v in by_cat.items()), key=lambda x: -x[1])
    shown_total = round(sum(e["amount"] for e in items), 2)
    biggest = cat_rows[0][1] if cat_rows else 1
    chart_cats = [{"name": c, "total": v, "hue": hue(c),
                   "pct": round(v / shown_total * 100) if shown_total else 0,
                   "width": max(2, round(v / biggest * 100))} for c, v in cat_rows]

    last12 = monthly[-12:]
    top_month = max((v for _, v in last12), default=1)
    chart_months = [{"label": month_label(m), "short": month_label(m)[:3], "total": v,
                     "height": max(3, round(v / top_month * 100)), "key": m}
                    for m, v in last12]

    editing = next((e for e in expenses if e["id"] == edit_id), None) if edit_id else None
    if form is None:
        form = editing or {"date": today().strftime(DATE_FMT), "amount": "",
                           "category": "", "description": ""}

    n = request.args.get("n", type=int, default=0)
    msg = MESSAGES.get(request.args.get("msg", ""))
    if request.args.get("msg") == "imported":
        msg = f"Import finished: {n} new expense(s) added."

    html = render_template(
        "index.html",
        items=items, total_count=len(expenses), shown_total=shown_total,
        grand=grand, latest=latest, latest_label=month_label(latest[0]) if latest else "",
        avg=avg, top=chart_cats[0] if chart_cats else None,
        chart_cats=chart_cats, chart_months=chart_months,
        months=[(m, month_label(m)) for m, _ in reversed(monthly)],
        used_cats=sorted({e["category"] for e in expenses}), cats=cats,
        month=month, cat_f=cat_f, q=q, filtered=bool(month or cat_f or q),
        form=form, editing=editing, msg=msg,
        error=ERRORS.get(error), hue=hue, persistent=store.persistent)
    return html, status


@app.get("/")
def home():
    return render_home()


@app.post("/add")
def add():
    expenses, cats = load()
    rec, err = parse_expense(request.form, cats)
    if not err and len(expenses) >= MAX_EXPENSES:
        err = "too_many"
    if err:
        return render_home(form=request.form, error=err, status=400)
    rec["id"] = max((e["id"] for e in expenses), default=0) + 1
    expenses.append(rec)
    if rec["category"] not in cats:
        cats.append(rec["category"])
    try:
        save(expenses, cats)
    except OSError:
        return render_home(form=request.form, error="save_failed", status=500)
    return redirect(url_for("home", msg="added"))


@app.post("/edit/<int:eid>")
def edit(eid):
    expenses, cats = load()
    target = next((e for e in expenses if e["id"] == eid), None)
    if target is None:
        return redirect(url_for("home"))
    rec, err = parse_expense(request.form, cats)
    if err:
        return render_home(form=request.form, error=err, edit_id=eid, status=400)
    target.update(rec)
    if rec["category"] not in cats:
        cats.append(rec["category"])
    try:
        save(expenses, cats)
    except OSError:
        return render_home(form=request.form, error="save_failed", edit_id=eid, status=500)
    return redirect(url_for("home", msg="updated"))


@app.post("/delete/<int:eid>")
def delete(eid):
    expenses, cats = load()
    kept = [e for e in expenses if e["id"] != eid]
    if len(kept) != len(expenses):
        try:
            save(kept, cats)
        except OSError:
            return render_home(error="save_failed", status=500)
    return redirect(url_for("home", msg="deleted"))


@app.get("/export.csv")
def export_csv():
    expenses, _ = load()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "date", "category", "amount", "description"])

    def safe(text):  # stop spreadsheet apps running "=formulas" from a cell
        return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text

    for e in sorted(expenses, key=lambda e: (e["date"], e["id"])):
        w.writerow([e["id"], e["date"], safe(e["category"]), f"{e['amount']:.2f}",
                    safe(e.get("description", ""))])
    return Response(out.getvalue(), mimetype="text/csv", headers={
        "Content-Disposition": "attachment; filename=expenses.csv"})


@app.get("/export.json")
def export_json():
    expenses, cats = load()
    return Response(json.dumps({"expenses": expenses, "categories": cats}, indent=2),
                    mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=expenses.json"})


@app.post("/import")
def import_json():
    upload = request.files.get("file")
    if not upload:
        return redirect(url_for("home", msg="bad_file"))
    try:
        data = json.loads(upload.read().decode("utf-8-sig"))
        raw = data.get("expenses") if isinstance(data, dict) else data
        if not isinstance(raw, list):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        return redirect(url_for("home", msg="bad_file"))

    expenses, cats = load()
    seen = {(e["date"], e["amount"], e["category"], e.get("description", "")) for e in expenses}
    next_id = max((e["id"] for e in expenses), default=0) + 1
    added = 0
    for r in raw:
        if not isinstance(r, dict) or len(expenses) >= MAX_EXPENSES:
            continue
        rec, err = parse_expense(r, cats)
        if err:
            continue
        key = (rec["date"], rec["amount"], rec["category"], rec["description"])
        if key in seen:  # importing the same backup twice adds nothing
            continue
        seen.add(key)
        rec["id"] = next_id
        next_id += 1
        expenses.append(rec)
        if rec["category"] not in cats:
            cats.append(rec["category"])
        added += 1
    try:
        save(expenses, cats)
    except OSError:
        return render_home(error="save_failed", status=500)
    return redirect(url_for("home", msg="imported", n=added))


@app.errorhandler(413)
def too_large(_e):
    return redirect(url_for("home", msg="bad_file"))


if __name__ == "__main__":
    app.run(debug=False, port=int(os.environ.get("PORT", "5000")))

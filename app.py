"""
Expense Tracker - web app (Python + Flask, no JavaScript)

Screens:  Home, Expenses, Add, Budget, Insights, More (+ optional Income and
Recurring screens that you switch on under More).

Run locally:  python app.py   ->  http://127.0.0.1:5000
Deploy:       see README.md (Vercel detects this file automatically)
"""

import csv
import io
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

from flask import (Flask, Response, abort, g, jsonify, redirect, render_template,
                   request, send_from_directory, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

import logic as L
from storage import UID_RE, make_store

MAX_EXPENSES, MAX_INCOME, MAX_RULES = 5000, 2000, 50
UNDO_SECONDS = 6
COOKIE = "uid"
HERE = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1_000_000  # 1 MB upload limit
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
store = make_store()

# Servers run in UTC; use your own time zone so "today" is right for you.
# Default is India (UTC+05:30). Change with APP_UTC_OFFSET_MINUTES.
TZ = timezone(timedelta(minutes=int(os.environ.get("APP_UTC_OFFSET_MINUTES", "330"))))

MESSAGES = {
    "added": "Expense added",
    "updated": "Changes saved",
    "restored": "Expense restored",
    "budget": "Budget saved",
    "income_added": "Income added",
    "income_deleted": "Income removed",
    "rule_added": "Recurring expense added",
    "rule_deleted": "Recurring expense removed",
    "rule_paused": "Recurring expense paused",
    "rule_resumed": "Recurring expense resumed",
    "on": "Turned on",
    "off": "Turned off",
    "bad_file": "That file could not be read. Upload a backup .json file.",
}
ERRORS = {
    "bad_date": "Enter a valid date.",
    "bad_amount": "Enter an amount greater than 0.",
    "bad_category": "Choose a category or type a new one.",
    "bad_name": "Give it a name.",
    "bad_day": "Pick a day between 1 and 28.",
    "too_many": "Storage limit reached. Delete some old entries first.",
    "save_failed": "Could not save your data. Please try again.",
}


# ---------------------------------------------------------------- basics
def today():
    return datetime.now(TZ).date()


def cur_month():
    return today().strftime("%Y-%m")


def month_arg(key="m"):
    m = request.args.get(key, "")
    return m if L.valid_month(m) else cur_month()


app.jinja_env.filters["inr"] = L.inr
app.jinja_env.filters["inr0"] = L.inr0
app.jinja_env.globals.update(hue=L.hue, month_label=L.month_label)


@app.before_request
def identify_visitor():
    uid = request.cookies.get(COOKIE, "")
    g.new_uid = not UID_RE.match(uid)
    g.uid = secrets.token_urlsafe(18) if g.new_uid else uid
    g.data = None


@app.after_request
def finish(resp):
    if g.get("new_uid"):
        resp.set_cookie(COOKIE, g.uid, max_age=60 * 60 * 24 * 730, httponly=True,
                        samesite="Lax", secure=request.is_secure)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; "
        "manifest-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# ------------------------------------------------------------------ data
def as_list(x):
    return x if isinstance(x, list) else []


def load():
    raw = store.load(g.uid)
    cats = list(L.DEFAULT_CATEGORIES)
    for c in as_list(raw.get("categories")):
        if isinstance(c, str) and c.strip() and c not in cats:
            cats.append(c[:30])
    s = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    trash = raw.get("trash")
    if not (isinstance(trash, dict) and isinstance(trash.get("expense"), dict)
            and L.valid_record(trash["expense"]) and isinstance(trash.get("at"), (int, float))):
        trash = None
    return {
        "expenses": [e for e in as_list(raw.get("expenses")) if isinstance(e, dict) and L.valid_record(e)],
        "categories": cats,
        "budgets": L.clean_budgets(raw.get("budgets")),
        "settings": {"income": bool(s.get("income")), "recurring": bool(s.get("recurring"))},
        "income": [e for e in as_list(raw.get("income")) if isinstance(e, dict) and L.valid_income(e)],
        "recurring": [r for r in as_list(raw.get("recurring")) if isinstance(r, dict) and L.valid_rule(r)],
        "trash": trash,
    }


def D():
    """This visitor's data (loaded once per request). Due recurring expenses are added here."""
    if g.data is None:
        g.data = load()
        if g.data["settings"]["recurring"] and L.apply_recurring(g.data, today()):
            save()
    return g.data


def save():
    store.save(g.uid, g.data)


def try_save():
    try:
        save()
        return True
    except OSError:
        return False


def find(items, item_id):
    return next((x for x in items if x["id"] == item_id), None)


def next_id(items):
    return max((x["id"] for x in items), default=0) + 1


@app.context_processor
def common():
    d = D()
    undo = None
    t = d["trash"]
    if t:
        elapsed = time.time() - t["at"]
        if 0 <= elapsed < UNDO_SECONDS:
            undo = {"expense": t["expense"], "elapsed": round(elapsed, 2), "seconds": UNDO_SECONDS}
    return {
        "settings": d["settings"], "undo": undo, "persistent": store.persistent,
        "msg": MESSAGES.get(request.args.get("msg", "")), "today_iso": today().isoformat(),
        "cur_month": cur_month(),
    }


def page(template, tab, status=200, **ctx):
    """Render a screen. Month pages get previous/next month links."""
    m = ctx.get("m")
    if m:
        args = request.args.to_dict()
        ctx["prev_url"] = url_for(request.endpoint, **{**args, "m": L.month_shift(m, -1)})
        ctx["next_url"] = url_for(request.endpoint, **{**args, "m": L.month_shift(m, 1)})
    return render_template(template, tab=tab, **ctx), status


def category_order(d):
    """Most-used categories first, so the common choice is one tap away."""
    counts = {}
    for e in d["expenses"]:
        counts[e["category"]] = counts.get(e["category"], 0) + 1
    return sorted(d["categories"], key=lambda c: (-counts.get(c, 0), d["categories"].index(c)))


# ------------------------------------------------------------ main pages
@app.get("/")
def home():
    d, m = D(), month_arg()
    s = L.summarize(d, m, today())
    recent = L.group_by_day(s["items"], today())
    shown, groups = 0, []
    for grp in recent:  # keep the home list short: about 6 rows
        if shown >= 6:
            break
        grp = dict(grp, items=grp["items"][:6 - shown])
        shown += len(grp["items"])
        groups.append(grp)
    alerts = [r for r in s["cat_rows"] if r["status"] in ("warn", "over")][:3]
    return page("home.html", "home", m=m, s=s, groups=groups, alerts=alerts,
                has_more=s["count"] > shown)


@app.get("/expenses")
def expenses():
    d, m = D(), month_arg()
    q = request.args.get("q", "").strip()[:60]
    cat = request.args.get("category", "")
    everywhere = request.args.get("all") == "1"
    items = [e for e in d["expenses"]
             if (everywhere or e["date"].startswith(m))
             and (not cat or e["category"] == cat)
             and (not q or q.lower() in (e.get("description", "") + " " + e["category"]).lower())]
    return page("expenses.html", "expenses", m=m, groups=L.group_by_day(items, today()),
                total=round(sum(e["amount"] for e in items), 2), count=len(items),
                q=q, cat_f=cat, everywhere=everywhere, filtered=bool(q or cat or everywhere),
                used_cats=sorted({e["category"] for e in d["expenses"]}))


@app.get("/insights")
def insights():
    d, m = D(), month_arg()
    s = L.summarize(d, m, today())
    prev = L.summarize(d, L.month_shift(m, -1), today())
    change = None
    if prev["spent"] > 0:
        change = round((s["spent"] - prev["spent"]) / prev["spent"] * 100)
    totals = L.monthly_totals(d["expenses"])
    months = [L.month_shift(m, -i) for i in range(11, -1, -1)]
    peak = max((totals.get(x, 0) for x in months), default=0) or 1
    trend = [{"key": x, "short": L.month_label(x, short=True), "total": totals.get(x, 0),
              "height": max(3, round(totals.get(x, 0) / peak * 100)) if totals.get(x) else 3,
              "selected": x == m} for x in months]
    biggest = sorted(s["items"], key=lambda e: -e["amount"])[:3]
    savings = []
    if d["settings"]["income"]:
        savings = [L.summarize(d, x, today()) for x in months[-6:]]
        savings = [r for r in savings if r["income"] or r["spent"]]
    return page("insights.html", "insights", m=m, s=s, prev=prev, change=change,
                trend=trend, biggest=biggest, savings=savings)


@app.get("/more")
def more():
    return page("more.html", "more")


# --------------------------------------------------------- add / edit
def blank_form():
    return {"date": today().isoformat(), "amount": "", "category": "",
            "description": "", "new_category": ""}


@app.get("/add")
def add_form():
    d = D()
    kind = "income" if request.args.get("type") == "income" and d["settings"]["income"] else "expense"
    form = blank_form()
    if kind == "income":
        form["source"] = ""
    return page("add.html", "add", kind=kind, form=form, editing=None,
                cats=category_order(d), error=None)


@app.post("/add")
def add():
    d = D()
    rec, err = L.parse_expense(request.form, d["categories"])
    if not err and len(d["expenses"]) >= MAX_EXPENSES:
        err = "too_many"
    if err:
        return page("add.html", "add", status=400, kind="expense", form=request.form,
                    editing=None, cats=category_order(d), error=ERRORS[err])
    rec["id"] = next_id(d["expenses"])
    d["expenses"].append(rec)
    if rec["category"] not in d["categories"]:
        d["categories"].append(rec["category"])
    if d["settings"]["recurring"] and request.form.get("repeat") and len(d["recurring"]) < MAX_RULES:
        d["recurring"].append({
            "id": next_id(d["recurring"]), "name": rec["description"] or rec["category"],
            "amount": rec["amount"], "category": rec["category"],
            "day": min(int(rec["date"][8:10]), 28), "start": rec["date"][:7],
            "active": True, "last": rec["date"][:7]})
    if not try_save():
        return page("add.html", "add", status=500, kind="expense", form=request.form,
                    editing=None, cats=category_order(d), error=ERRORS["save_failed"])
    return redirect(url_for("home", msg="added"))


@app.get("/edit/<int:eid>")
def edit_form(eid):
    d = D()
    rec = find(d["expenses"], eid)
    if rec is None:
        return redirect(url_for("expenses"))
    return page("add.html", "expenses", kind="expense", form=rec, editing=rec,
                cats=category_order(d), error=None)


@app.post("/edit/<int:eid>")
def edit(eid):
    d = D()
    target = find(d["expenses"], eid)
    if target is None:
        return redirect(url_for("expenses"))
    rec, err = L.parse_expense(request.form, d["categories"])
    if err:
        return page("add.html", "expenses", status=400, kind="expense", form=request.form,
                    editing=target, cats=category_order(d), error=ERRORS[err])
    target.update(rec)
    if rec["category"] not in d["categories"]:
        d["categories"].append(rec["category"])
    if not try_save():
        return page("add.html", "expenses", status=500, kind="expense", form=request.form,
                    editing=target, cats=category_order(d), error=ERRORS["save_failed"])
    return redirect(url_for("expenses", m=rec["date"][:7], msg="updated"))


@app.post("/delete/<int:eid>")
def delete(eid):
    d = D()
    rec = find(d["expenses"], eid)
    if rec is not None:
        d["expenses"] = [e for e in d["expenses"] if e["id"] != eid]
        d["trash"] = {"expense": rec, "at": time.time()}  # kept briefly so Undo works
        if not try_save():
            return redirect(url_for("expenses", msg="bad_file"))
    back = request.form.get("next")
    target = "home" if back == "home" else "expenses"
    return redirect(url_for(target, m=rec["date"][:7] if rec else None))


@app.post("/undo")
def undo():
    d = D()
    t = d["trash"]
    if t:
        rec = dict(t["expense"])
        if find(d["expenses"], rec["id"]):
            rec["id"] = next_id(d["expenses"])
        d["expenses"].append(rec)
        d["trash"] = None
        try_save()
        return redirect(url_for("expenses", m=rec["date"][:7], msg="restored"))
    return redirect(url_for("expenses"))


# ---------------------------------------------------------------- budget
@app.get("/budget")
def budget():
    d, m = D(), month_arg()
    s = L.summarize(d, m, today())
    spent_by = dict(s["cats"])
    rows = [{"name": c, "limit": s["cat_budgets"].get(c, 0), "spent": round(spent_by.get(c, 0), 2),
             "status": L.status_for(spent_by.get(c, 0), s["cat_budgets"].get(c, 0)),
             "pct": round(spent_by.get(c, 0) / s["cat_budgets"][c] * 100) if s["cat_budgets"].get(c) else 0}
            for c in category_order(d)]
    own = m in d["budgets"]
    return page("budget.html", "budget", m=m, s=s, rows=rows, own=own)


@app.post("/budget")
def save_budget():
    d = D()
    m = request.form.get("m", "")
    if not L.valid_month(m):
        m = cur_month()
    total = L.num(_float(request.form.get("total", "")))
    cats = {}
    for name, amt in zip(request.form.getlist("cname"), request.form.getlist("camt")):
        v = L.num(_float(amt))
        if name in d["categories"] and v > 0:
            cats[name] = round(v, 2)
    d["budgets"][m] = {"total": round(total, 2), "categories": cats}
    try_save()
    return redirect(url_for("budget", m=m, msg="budget"))


def _float(raw):
    try:
        return float(str(raw).strip().replace(",", ""))
    except ValueError:
        return 0.0


# ------------------------------------------------- settings / optional
@app.post("/settings/<feature>/<state>")
def toggle(feature, state):
    if feature not in ("income", "recurring") or state not in ("on", "off"):
        abort(404)
    d = D()
    d["settings"][feature] = state == "on"
    try_save()
    return redirect(url_for("more", msg=state))


@app.get("/income")
def income():
    d = D()
    if not d["settings"]["income"]:
        return redirect(url_for("more"))
    m = month_arg()
    items = sorted((e for e in d["income"] if e["date"].startswith(m)),
                   key=lambda e: (e["date"], e["id"]), reverse=True)
    s = L.summarize(d, m, today())
    return page("income.html", "more", m=m, s=s, items=items)


@app.post("/income")
def add_income():
    d = D()
    if not d["settings"]["income"]:
        return redirect(url_for("more"))
    rec, err = L.parse_income(request.form)
    if not err and len(d["income"]) >= MAX_INCOME:
        err = "too_many"
    if err:
        return page("add.html", "add", status=400, kind="income", form=request.form,
                    editing=None, cats=category_order(d), error=ERRORS[err])
    rec["id"] = next_id(d["income"])
    d["income"].append(rec)
    try_save()
    return redirect(url_for("income", m=rec["date"][:7], msg="income_added"))


@app.post("/income/delete/<int:iid>")
def delete_income(iid):
    d = D()
    rec = find(d["income"], iid)
    d["income"] = [e for e in d["income"] if e["id"] != iid]
    try_save()
    return redirect(url_for("income", m=rec["date"][:7] if rec else None, msg="income_deleted"))


@app.get("/recurring")
def recurring():
    d = D()
    if not d["settings"]["recurring"]:
        return redirect(url_for("more"))
    return page("recurring.html", "more", rules=d["recurring"], cats=category_order(d),
                form={"name": "", "amount": "", "category": "", "new_category": "", "day": "1",
                      "start": cur_month()}, error=None)


@app.post("/recurring")
def add_rule():
    d = D()
    if not d["settings"]["recurring"]:
        return redirect(url_for("more"))
    rec, err = L.parse_rule(request.form, d["categories"], cur_month())
    if not err and len(d["recurring"]) >= MAX_RULES:
        err = "too_many"
    if err:
        return page("recurring.html", "more", status=400, rules=d["recurring"],
                    cats=category_order(d), form=request.form, error=ERRORS[err])
    rec["id"] = next_id(d["recurring"])
    d["recurring"].append(rec)
    if rec["category"] not in d["categories"]:
        d["categories"].append(rec["category"])
    L.apply_recurring(d, today())  # add this month's one straight away if it is already due
    try_save()
    return redirect(url_for("recurring", msg="rule_added"))


@app.post("/recurring/<int:rid>/toggle")
def toggle_rule(rid):
    d = D()
    r = find(d["recurring"], rid)
    if r:
        r["active"] = not r["active"]
        try_save()
    return redirect(url_for("recurring", msg="rule_paused" if r and not r["active"] else "rule_resumed"))


@app.post("/recurring/<int:rid>/delete")
def delete_rule(rid):
    d = D()
    d["recurring"] = [r for r in d["recurring"] if r["id"] != rid]
    try_save()
    return redirect(url_for("recurring", msg="rule_deleted"))


# ---------------------------------------------------- export / import
@app.get("/export.csv")
def export_csv():
    d = D()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "date", "category", "amount", "description"])

    def safe(text):  # stop spreadsheet apps running "=formulas" from a cell
        return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text

    for e in sorted(d["expenses"], key=lambda e: (e["date"], e["id"])):
        w.writerow([e["id"], e["date"], safe(e["category"]), f"{e['amount']:.2f}",
                    safe(e.get("description", ""))])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=expenses.csv"})


@app.get("/export.json")
def export_json():
    d = D()
    keep = {k: d[k] for k in ("expenses", "categories", "budgets", "settings", "income", "recurring")}
    return Response(json.dumps(keep, indent=2), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=expenses.json"})


@app.post("/import")
def import_json():
    upload = request.files.get("file")
    if not upload:
        return redirect(url_for("more", msg="bad_file"))
    try:
        data = json.loads(upload.read().decode("utf-8-sig"))
        raw = data.get("expenses") if isinstance(data, dict) else data
        if not isinstance(raw, list):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        return redirect(url_for("more", msg="bad_file"))
    extra = data if isinstance(data, dict) else {}

    d = D()
    seen = {(e["date"], e["amount"], e["category"], e.get("description", "")) for e in d["expenses"]}
    nid = next_id(d["expenses"])
    added = 0
    for r in raw:
        if not isinstance(r, dict) or len(d["expenses"]) >= MAX_EXPENSES:
            continue
        rec, err = L.parse_expense(r, d["categories"])
        key = (rec["date"], rec["amount"], rec["category"], rec["description"]) if rec else None
        if err or key in seen:  # importing the same backup twice adds nothing
            continue
        seen.add(key)
        rec["id"] = nid
        nid += 1
        d["expenses"].append(rec)
        if rec["category"] not in d["categories"]:
            d["categories"].append(rec["category"])
        added += 1

    # the rest of a full backup: budgets, income, recurring rules, switches
    for m, b in L.clean_budgets(extra.get("budgets")).items():
        d["budgets"].setdefault(m, b)
    inc_seen = {(e["date"], e["amount"], e.get("source", "")) for e in d["income"]}
    for r in as_list(extra.get("income")):
        if isinstance(r, dict) and len(d["income"]) < MAX_INCOME:
            rec, err = L.parse_income(r)
            if not err and (rec["date"], rec["amount"], rec["source"]) not in inc_seen:
                inc_seen.add((rec["date"], rec["amount"], rec["source"]))
                rec["id"] = next_id(d["income"])
                d["income"].append(rec)
    rule_seen = {(r["name"], r["amount"], r["category"], r["day"]) for r in d["recurring"]}
    for r in as_list(extra.get("recurring")):
        if isinstance(r, dict) and len(d["recurring"]) < MAX_RULES:
            rec, err = L.parse_rule(r, d["categories"], cur_month())
            if not err and (rec["name"], rec["amount"], rec["category"], rec["day"]) not in rule_seen:
                rec["id"] = next_id(d["recurring"])
                rec["last"] = r.get("last") if L.valid_month(r.get("last")) else None
                rec["active"] = bool(r.get("active", True))
                d["recurring"].append(rec)
    st = extra.get("settings")
    if isinstance(st, dict):
        for k in ("income", "recurring"):
            d["settings"][k] = d["settings"][k] or bool(st.get(k))
    if not try_save():
        return redirect(url_for("more", msg="bad_file"))
    return redirect(url_for("more", imported=added))


# ------------------------------------------- "Add to home screen" files
@app.get("/manifest.webmanifest")
def manifest():
    resp = jsonify({
        "name": "Expense Tracker", "short_name": "Expenses",
        "description": "Track daily spending and stay within your monthly budget.",
        "start_url": "/", "scope": "/", "display": "standalone",
        "orientation": "portrait", "background_color": "#4f46e5", "theme_color": "#4f46e5",
        "icons": [
            {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"}]})
    resp.headers["Content-Type"] = "application/manifest+json"
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


@app.get("/icon-<name>.png")
def icon(name):
    if name not in ("180", "192", "512", "maskable-512"):
        abort(404)
    return send_from_directory(os.path.join(HERE, "assets"), f"icon-{name}.png",
                               mimetype="image/png", max_age=86400)


@app.get("/apple-touch-icon.png")
def apple_icon():
    return send_from_directory(os.path.join(HERE, "assets"), "icon-180.png",
                               mimetype="image/png", max_age=86400)


@app.errorhandler(413)
def too_large(_e):
    return redirect(url_for("more", msg="bad_file"))


@app.errorhandler(404)
def not_found(_e):
    return redirect(url_for("home"))


if __name__ == "__main__":
    app.run(debug=False, port=int(os.environ.get("PORT", "5000")))

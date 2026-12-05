"""
Pure logic for the Expense Tracker: validation, budgets, recurring expenses and
monthly summaries. No Flask in here, so it is easy to test.
"""

import calendar
import math
import re
from datetime import date, datetime

DATE_FMT = "%Y-%m-%d"
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DEFAULT_CATEGORIES = ["Food", "Transport", "Shopping", "Bills",
                      "Entertainment", "Health", "Education", "Other"]
WARN_AT = 0.8  # budget bars turn amber at 80% used


# ------------------------------------------------------------ formatting
def inr(value):
    """1234567.5 -> ₹12,34,567.50 (Indian lakh/crore grouping)."""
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


def inr0(value):
    """Same as inr() but without paise: ₹12,35,000."""
    return inr(round(value)).rsplit(".", 1)[0]


def hue(name):
    """A stable colour for a category name."""
    return sum(ord(c) for c in name) * 37 % 360


# ---------------------------------------------------------------- months
def valid_month(s):
    return isinstance(s, str) and bool(MONTH_RE.match(s))


def month_shift(m, delta):
    idx = int(m[:4]) * 12 + int(m[5:7]) - 1 + delta
    y, mo = divmod(idx, 12)
    if not 2000 <= y <= 2100:
        return m
    return f"{y:04d}-{mo + 1:02d}"


def month_label(m, short=False):
    return datetime.strptime(m + "-01", DATE_FMT).strftime("%b" if short else "%B %Y")


def days_in_month(m):
    return calendar.monthrange(int(m[:4]), int(m[5:7]))[1]


def day_label(iso, today):
    d = datetime.strptime(iso, DATE_FMT).date()
    if d == today:
        return "Today"
    if (today - d).days == 1:
        return "Yesterday"
    return d.strftime("%a, %d %b")


# ------------------------------------------------------------ validation
def num(x):
    """A safe non-negative number or 0."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return 0.0
    return float(x) if math.isfinite(x) and x > 0 else 0.0


def parse_amount(raw):
    try:
        v = float(str(raw).strip().replace(",", ""))
    except ValueError:
        return None
    if not math.isfinite(v) or v <= 0 or v > 1e9:
        return None
    return round(v, 2)


def parse_date(raw):
    s = str(raw).strip()
    try:
        datetime.strptime(s, DATE_FMT)
    except ValueError:
        return None
    return s


def norm_category(raw, cats):
    """Tidy a category name; reuse an existing spelling ('food' -> 'Food')."""
    cat = " ".join(str(raw or "").split())[:30]
    if not cat:
        return ""
    for existing in cats:
        if existing.lower() == cat.lower():
            return existing
    return cat[0].upper() + cat[1:]


def parse_expense(fields, cats):
    """Returns (record, error_code). The record has no id yet."""
    d = parse_date(fields.get("date", ""))
    if not d:
        return None, "bad_date"
    amount = parse_amount(fields.get("amount", ""))
    if amount is None:
        return None, "bad_amount"
    cat = norm_category(fields.get("new_category") or fields.get("category"), cats)
    if not cat:
        return None, "bad_category"
    desc = str(fields.get("description", "")).strip()[:200]
    return {"date": d, "amount": amount, "category": cat, "description": desc}, None


def parse_income(fields):
    d = parse_date(fields.get("date", ""))
    if not d:
        return None, "bad_date"
    amount = parse_amount(fields.get("amount", ""))
    if amount is None:
        return None, "bad_amount"
    source = " ".join(str(fields.get("source", "")).split())[:40] or "Income"
    return {"date": d, "amount": amount, "source": source}, None


def parse_rule(fields, cats, default_month):
    name = " ".join(str(fields.get("name", "")).split())[:40]
    if not name:
        return None, "bad_name"
    amount = parse_amount(fields.get("amount", ""))
    if amount is None:
        return None, "bad_amount"
    cat = norm_category(fields.get("new_category") or fields.get("category"), cats)
    if not cat:
        return None, "bad_category"
    try:
        day = int(str(fields.get("day", "1")).strip())
    except ValueError:
        return None, "bad_day"
    if not 1 <= day <= 28:
        return None, "bad_day"
    start = str(fields.get("start", "")).strip() or default_month
    if not valid_month(start):
        return None, "bad_date"
    return {"name": name, "amount": amount, "category": cat, "day": day,
            "start": start, "active": True, "last": None}, None


def valid_record(e):
    try:
        datetime.strptime(e["date"], DATE_FMT)
        return (isinstance(e["id"], int) and not isinstance(e["id"], bool)
                and num(e["amount"]) > 0
                and isinstance(e["category"], str) and bool(e["category"])
                and isinstance(e.get("description", ""), str))
    except (KeyError, TypeError, ValueError):
        return False


def valid_income(e):
    try:
        datetime.strptime(e["date"], DATE_FMT)
        return (isinstance(e["id"], int) and not isinstance(e["id"], bool)
                and num(e["amount"]) > 0 and isinstance(e.get("source", ""), str))
    except (KeyError, TypeError, ValueError):
        return False


def valid_rule(r):
    try:
        return (isinstance(r["id"], int) and not isinstance(r["id"], bool)
                and isinstance(r["name"], str) and bool(r["name"])
                and num(r["amount"]) > 0 and isinstance(r["category"], str)
                and isinstance(r["day"], int) and 1 <= r["day"] <= 28
                and valid_month(r["start"]) and (r.get("last") is None or valid_month(r["last"])))
    except (KeyError, TypeError):
        return False


# --------------------------------------------------------------- budgets
def clean_budgets(raw):
    """{"2026-12": {"total": 30000, "categories": {"Food": 6000}}}"""
    out = {}
    if not isinstance(raw, dict):
        return out
    for m, b in raw.items():
        if not (valid_month(m) and isinstance(b, dict)):
            continue
        cats = b.get("categories")
        cats = cats if isinstance(cats, dict) else {}
        out[m] = {"total": num(b.get("total")),
                  "categories": {c: num(v) for c, v in cats.items()
                                 if isinstance(c, str) and num(v) > 0}}
    return out


def effective_budget(budgets, m):
    """A budget applies from the month it was set until a later one replaces it."""
    keys = [k for k in budgets if k <= m]
    if not keys:
        return {"total": 0.0, "categories": {}}
    return budgets[max(keys)]


def status_for(spent, limit):
    if not limit:
        return "none"
    ratio = spent / limit
    if ratio > 1:
        return "over"
    return "warn" if ratio >= WARN_AT else "ok"


# ------------------------------------------------------------- recurring
def apply_recurring(d, today):
    """Add the expenses that recurring rules have become due for. True if changed."""
    changed = False
    cur = today.strftime("%Y-%m")
    next_id = max((e["id"] for e in d["expenses"]), default=0) + 1
    for r in d["recurring"]:
        if not r["active"]:
            continue
        m = month_shift(r["last"], 1) if r.get("last") else r["start"]
        for _ in range(36):  # catch up at most 3 years
            if m > cur:
                break
            due = date(int(m[:4]), int(m[5:7]), r["day"])
            if due > today:
                break
            d["expenses"].append({"id": next_id, "date": due.strftime(DATE_FMT),
                                  "amount": r["amount"], "category": r["category"],
                                  "description": r["name"], "rid": r["id"]})
            next_id += 1
            r["last"] = m
            changed = True
            nxt = month_shift(m, 1)
            if nxt == m:
                break
            m = nxt
        if r["category"] not in d["categories"]:
            d["categories"].append(r["category"])
    return changed


# ------------------------------------------------------------- summaries
def summarize(d, m, today):
    """Everything the screens need to know about one month."""
    items = [e for e in d["expenses"] if e["date"].startswith(m)]
    spent = round(sum(e["amount"] for e in items), 2)
    by = {}
    for e in items:
        by[e["category"]] = by.get(e["category"], 0) + e["amount"]
    cats = sorted(((c, round(v, 2)) for c, v in by.items()), key=lambda x: -x[1])

    b = effective_budget(d["budgets"], m)
    total = b["total"]
    cur = today.strftime("%Y-%m")
    dim = days_in_month(m)
    s = {"month": m, "items": items, "spent": spent, "count": len(items), "cats": cats,
         "budget": total, "cat_budgets": b["categories"], "is_current": m == cur,
         "status": status_for(spent, total),
         "pct": round(spent / total * 100) if total else 0,
         "left": round(total - spent, 2) if total else None,
         "days_left": None, "safe_per_day": None, "projected": None, "per_day": None,
         "top": cats[0] if cats else None}

    if m == cur:
        day = today.day
        s["days_left"] = dim - day + 1
        s["per_day"] = round(spent / day, 2) if spent else 0
        if total:
            s["safe_per_day"] = round(max(total - spent, 0) / s["days_left"], 2)
            if day >= 3 and spent > 0:
                s["projected"] = round(spent / day * dim, 2)
    elif m < cur:
        s["per_day"] = round(spent / dim, 2) if spent else 0

    # per-category budget rows (only categories that have a limit)
    rows = []
    spent_by = dict(cats)
    for c, limit in b["categories"].items():
        sp = round(spent_by.get(c, 0), 2)
        rows.append({"name": c, "limit": limit, "spent": sp,
                     "pct": round(sp / limit * 100), "status": status_for(sp, limit)})
    rows.sort(key=lambda r: -r["pct"])
    s["cat_rows"] = rows

    income_on = d["settings"]["income"]
    s["income"] = s["saved"] = s["save_rate"] = None
    if income_on:
        s["income"] = round(sum(e["amount"] for e in d["income"] if e["date"].startswith(m)), 2)
        s["saved"] = round(s["income"] - spent, 2)
        s["save_rate"] = round(s["saved"] / s["income"] * 100) if s["income"] else None
    return s


def group_by_day(items, today):
    groups = {}
    for e in sorted(items, key=lambda e: (e["date"], e["id"]), reverse=True):
        groups.setdefault(e["date"], []).append(e)
    return [{"label": day_label(k, today), "total": round(sum(e["amount"] for e in v), 2),
             "items": v} for k, v in groups.items()]


def monthly_totals(expenses):
    out = {}
    for e in expenses:
        out[e["date"][:7]] = out.get(e["date"][:7], 0) + e["amount"]
    return {m: round(v, 2) for m, v in out.items()}

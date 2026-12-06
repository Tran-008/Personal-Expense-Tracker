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
CURRENCIES = {"₹": "Rupee ₹", "$": "Dollar $", "€": "Euro €", "£": "Pound £", "¥": "Yen ¥"}


def inr(value, symbol="₹", decimals=True):
    """1234567.5 -> ₹12,34,567.50. Rupees use lakh/crore grouping, other currencies 1,234,567.50."""
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    if symbol == "₹" and len(whole) > 3:
        head, tail, parts = whole[:-3], whole[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    elif symbol != "₹":
        whole = f"{int(whole):,}"
    return f"{sign}{symbol}{whole}" + (f".{frac}" if decimals else "")


def inr0(value, symbol="₹", decimals=True):
    """Same as inr() but without cents/paise: ₹12,35,000. (`decimals` is accepted for symmetry.)"""
    return inr(round(value), symbol, decimals=False)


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


def status_for(spent, limit, warn_at=WARN_AT):
    if not limit:
        return "none"
    ratio = spent / limit
    if ratio > 1:
        return "over"
    return "warn" if ratio >= warn_at else "ok"


# -------------------------------------------------------------- settings
ACCENTS = {  # name: base colour (light mode). Dark mode and gradients are derived from it.
    "indigo": "#4f46e5", "blue": "#2563eb", "teal": "#0f766e", "green": "#15803d",
    "orange": "#c2410c", "rose": "#e11d48", "purple": "#9333ea",
}
SETTING_DEFAULTS = {
    "income": False, "recurring": False,
    "name": "", "theme": "auto", "accent": "indigo", "currency": "₹", "decimals": True,
    "warn_pct": 80, "recent": 6,
    "show_safe": True, "show_streak": True, "show_bills": True, "show_top": True,
}
THEMES = ("auto", "light", "dark")
WARN_CHOICES = (60, 70, 80, 90)
RECENT_CHOICES = (3, 6, 10)
BOOL_SETTINGS = ("income", "recurring", "decimals", "show_safe", "show_streak", "show_bills", "show_top")


def clean_name(x):
    return " ".join(str(x or "").split())[:20]


def clean_settings(raw):
    """Turn whatever was stored (or uploaded) into a complete, valid settings dict."""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(SETTING_DEFAULTS)
    for k in BOOL_SETTINGS:
        if k in raw:
            out[k] = bool(raw[k])
    out["name"] = clean_name(raw.get("name"))
    if raw.get("theme") in THEMES:
        out["theme"] = raw["theme"]
    if raw.get("accent") in ACCENTS:
        out["accent"] = raw["accent"]
    if raw.get("currency") in CURRENCIES:
        out["currency"] = raw["currency"]
    for key, choices in (("warn_pct", WARN_CHOICES), ("recent", RECENT_CHOICES)):
        try:
            v = int(raw.get(key))
        except (TypeError, ValueError):
            continue
        if v in choices:
            out[key] = v
    return out


def _mix(a, b, t):
    """Blend hex colour a toward b by t (0..1)."""
    pa = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb))


def accent_css(name):
    """CSS that recolours the app. Empty for the default colour (the stylesheet already has it)."""
    if name == "indigo" or name not in ACCENTS:
        return ""
    base = ACCENTS[name]
    rgb = ", ".join(str(int(base[i:i + 2], 16)) for i in (1, 3, 5))
    light = (f"--accent:{base};--accent-2:{_mix(base, '#ffffff', .22)};--accent-soft:{_mix(base, '#ffffff', .9)};"
             f"--ring:rgba({rgb},.18);--glow:rgba({rgb},.55);--hero-a:{_mix(base, '#000000', .18)};"
             f"--hero-b:{_mix(base, '#ffffff', .22)};--hero-c:{_mix(base, '#ffffff', .42)};")
    dk = _mix(base, "#ffffff", .45)
    drgb = ", ".join(str(int(dk[i:i + 2], 16)) for i in (1, 3, 5))
    dark = (f"--accent:{dk};--accent-2:{_mix(base, '#ffffff', .2)};--accent-soft:{_mix('#161b2e', base, .22)};"
            f"--ring:rgba({drgb},.30);--glow:rgba({drgb},.45);")
    return (f":root{{{light}}}@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{{dark}}}}}"
            f":root[data-theme=dark]{{{dark}}}")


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


def next_due(rule, today):
    """The date a recurring rule will next add an expense (None if paused or unknown)."""
    if not rule.get("active"):
        return None
    m = month_shift(rule["last"], 1) if rule.get("last") else rule["start"]
    cur = today.strftime("%Y-%m")
    if m < cur:
        m = cur  # missed months are added by apply_recurring; only look at what's ahead
    for _ in range(2):
        due = date(int(m[:4]), int(m[5:7]), rule["day"])
        if due > today:
            return due
        m = month_shift(m, 1)
    return None


def upcoming_rules(d, today, days=7):
    """Active recurring payments that fall due in the next `days` days (soonest first)."""
    out = []
    for r in d["recurring"]:
        due = next_due(r, today)
        if due and (due - today).days <= days:
            out.append({"name": r["name"], "amount": r["amount"], "due": due,
                        "in_days": (due - today).days})
    return sorted(out, key=lambda x: (x["in_days"], x["name"]))


def no_spend_streak(expenses, today):
    """(current, best): days in a row without spending, counting up to today.
    Returns None until there is at least one expense to measure from."""
    days = sorted({e["date"] for e in expenses if e["date"] <= today.strftime(DATE_FMT)})
    if not days:
        return None
    parse = lambda x: datetime.strptime(x, DATE_FMT).date()
    last = parse(days[-1])
    current = (today - last).days
    best, prev = current, None
    for x in days[-400:]:
        dt = parse(x)
        if prev is not None:
            best = max(best, (dt - prev).days - 1)
        prev = dt
    return {"current": current, "best": best}


def can_afford(s, amount):
    """Plain answer to "can I spend this?" for the current month."""
    if not s.get("is_current") or not s.get("budget"):
        return None
    room = s["room"]  # budget left after bills still to come
    after = round(room - amount, 2)
    days = max(s["days_left"], 1)
    return {"amount": amount, "ok": after >= 0, "after": after,
            "per_day_after": round(max(after, 0) / days, 2), "days": days}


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
         "status": status_for(spent, total, d["settings"].get("warn_pct", 80) / 100),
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

    s["committed"] = s["room"] = s["safe_today"] = s["today_spent"] = None
    if m == cur and total:
        today_iso = today.strftime(DATE_FMT)
        s["today_spent"] = round(sum(e["amount"] for e in items if e["date"] == today_iso), 2)
        if d["settings"].get("recurring"):  # bills that will land later this month
            for r in d["recurring"]:
                due = next_due(r, today)
                if due and due.strftime("%Y-%m") == cur:
                    s["committed"] = round((s["committed"] or 0) + r["amount"], 2)
        s["room"] = round(total - spent - (s["committed"] or 0), 2)
        before_today = s["room"] + s["today_spent"]  # what was free when today began
        allowance = max(before_today, 0) / s["days_left"]
        s["safe_today"] = round(allowance - s["today_spent"], 2)  # may go negative
        s["allowance"] = round(allowance, 2)

    # per-category budget rows (only categories that have a limit)
    rows = []
    spent_by = dict(cats)
    for c, limit in b["categories"].items():
        sp = round(spent_by.get(c, 0), 2)
        rows.append({"name": c, "limit": limit, "spent": sp,
                     "pct": round(sp / limit * 100), "status": status_for(sp, limit, d["settings"].get("warn_pct", 80) / 100)})
    rows.sort(key=lambda r: -r["pct"])
    s["cat_rows"] = rows

    income_on = d["settings"]["income"]
    s["income"] = s["saved"] = s["save_rate"] = None
    if income_on:
        s["income"] = round(sum(e["amount"] for e in d["income"] if e["date"].startswith(m)), 2)
        s["saved"] = round(s["income"] - spent, 2)
        s["save_rate"] = round(s["saved"] / s["income"] * 100) if s["income"] else None
    return s


CHART_HUES = (245, 158, 28, 330, 200, 48, 285, 8)  # well-separated, so neighbouring slices never look alike


def chart_hues(cats):
    """A distinct colour per category, biggest first (used by the donut, legend and bars together)."""
    return {c: CHART_HUES[i % len(CHART_HUES)] for i, (c, _) in enumerate(cats)}


def pie_slices(cats, total, keep=6):
    """Donut-chart slices: the biggest categories, the rest merged into "Other categories".
    Each slice is a share (0-100) and its start offset, ready for an SVG ring of circumference 100."""
    if not total or not cats:
        return []
    shown, rest = cats[:keep], cats[keep:]
    hues = chart_hues(cats)
    rows = [{"name": c, "value": v, "hue": hues[c]} for c, v in shown]
    if rest:
        rows.append({"name": "Other categories", "value": round(sum(v for _, v in rest), 2), "hue": None})
    start = 0.0
    for r in rows:
        r["share"] = r["value"] / total * 100
        r["pct"] = round(r["share"])
        r["start"] = round(start, 3)
        r["len"] = round(max(r["share"] - (0.6 if len(rows) > 1 else 0), 0.01), 3)  # tiny gap between slices
        start += r["share"]
    return rows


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

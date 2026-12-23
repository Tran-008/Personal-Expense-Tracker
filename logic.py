"""
Pure logic for the Expenses: validation, budgets, recurring expenses and
monthly summaries. No Flask in here, so it is easy to test.
"""

import calendar
from collections import defaultdict
from itertools import chain
from operator import itemgetter, neg
import math
import re
from datetime import date, datetime, timedelta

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
    d = date.fromisoformat(iso)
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


def parse_expense(fields, cats, rates=None):
    """Returns (record, error_code). The record has no id yet.
    With `rates`, an expense typed in another currency is converted to your main currency
    and remembers what you typed."""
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
    rec = {"date": d, "amount": amount, "category": cat, "description": desc}
    ref = "".join(ch for ch in str(fields.get("ref", "")) if ch.isalnum())[:40]
    if ref:
        rec["ref"] = ref
    cur = fields.get("cur", "")
    if rates and cur in rates:
        rec["orig"] = {"cur": cur, "amount": amount, "rate": rates[cur]}
        rec["amount"] = round(amount * rates[cur], 2)
        if rec["amount"] <= 0:
            return None, "bad_amount"
    return rec, None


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


def good_date(s):
    """Fast strict YYYY-MM-DD check (strptime is ~15x slower and this runs once per saved expense)."""
    if not (isinstance(s, str) and len(s) == 10 and s[4] == "-" and s[7] == "-"):
        return False
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def valid_record(e):
    try:
        if not good_date(e["date"]):
            raise ValueError
        return (isinstance(e["id"], int) and not isinstance(e["id"], bool)
                and num(e["amount"]) > 0
                and isinstance(e["category"], str) and bool(e["category"])
                and isinstance(e.get("description", ""), str))
    except (KeyError, TypeError, ValueError):
        return False


def clean_orig(e):
    """Keep the "typed in another currency" note only if it is well formed."""
    o = e.get("orig")
    ok = (isinstance(o, dict) and o.get("cur") in CURRENCIES
          and all(isinstance(o.get(k), (int, float)) and not isinstance(o.get(k), bool) and o[k] > 0
                  and math.isfinite(o[k]) for k in ("amount", "rate")))
    if ok:
        e["orig"] = {"cur": o["cur"], "amount": float(o["amount"]), "rate": float(o["rate"])}
    else:
        e.pop("orig", None)
    return e


def valid_income(e):
    try:
        if not good_date(e["date"]):
            raise ValueError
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
    "rollover": False, "rates": {}, "ledger": False, "receipt_auto": False, "wallet": False,
}
THEMES = ("auto", "light", "dark")
WARN_CHOICES = (60, 70, 80, 90)
RECENT_CHOICES = (3, 6, 10)
BOOL_SETTINGS = ("income", "recurring", "decimals", "show_safe", "show_streak", "show_bills", "show_top", "rollover", "ledger", "receipt_auto", "wallet")


def clean_name(x):
    return " ".join(str(x or "").split())[:20]


def clean_rates(raw, main):
    """Manual exchange rates: {"$": 83.5} means 1 $ = 83.5 in your main currency."""
    out = {}
    if isinstance(raw, dict):
        for sym, v in raw.items():
            if sym in CURRENCIES and sym != main:
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(v) and 0 < v <= 1e7:
                    out[sym] = round(v, 6)
    return out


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
    out["rates"] = clean_rates(raw.get("rates"), out["currency"])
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


def carry_in(d, m, limit=12):
    """Unspent budget from earlier, finished months (only if "carry over" is on).
    Each month's leftover is added to the next month's budget; overspending is not carried."""
    months, x = [], month_shift(m, -1)
    for _ in range(limit):
        if effective_budget(d["budgets"], x)["total"] <= 0:
            break
        months.append(x)
        x = month_shift(x, -1)
    spent = monthly_totals(d["expenses"])
    carry = 0.0
    for mo in reversed(months):
        carry = max(0.0, effective_budget(d["budgets"], mo)["total"] + carry - spent.get(mo, 0))
    return round(carry, 2)


def range_summary(d, start, end):
    """Totals for any date range (start/end are date objects, inclusive)."""
    a, b = start.strftime(DATE_FMT), end.strftime(DATE_FMT)
    items = [e for e in d["expenses"] if a <= e["date"] <= b]
    spent = round(math.fsum(e["amount"] for e in items), 2)
    by = {}
    for e in items:
        by[e["category"]] = by.get(e["category"], 0) + e["amount"]
    cats = sorted(((c, round(v, 2)) for c, v in by.items()), key=lambda x: -x[1])
    days = (end - start).days + 1
    months, x = [], start.strftime("%Y-%m")
    while x <= end.strftime("%Y-%m") and len(months) < 60:
        months.append(x)
        x = month_shift(x, 1)
    totals = {mo: 0.0 for mo in months}
    for e in items:
        totals[e["date"][:7]] = totals.get(e["date"][:7], 0) + e["amount"]
    peak = max(totals.values(), default=0) or 1
    trend = [{"key": mo, "short": month_label(mo, short=True), "total": round(v, 2),
              "height": max(3, round(v / peak * 100)) if v else 3} for mo, v in totals.items()]
    return {"items": items, "spent": spent, "count": len(items), "cats": cats, "days": days,
            "per_day": round(spent / days, 2) if days else 0, "top": cats[0] if cats else None,
            "start": start, "end": end, "trend": trend}


# ------------------------------------------------------------ categories
def _bump(d, old, new):
    for e in d["expenses"]:
        if e["category"] == old:
            e["category"] = new
    for r in d["recurring"]:
        if r["category"] == old:
            r["category"] = new
    if d.get("trash") and d["trash"]["expense"]["category"] == old:
        d["trash"]["expense"]["category"] = new
    for b in d["budgets"].values():
        if old in b["categories"]:
            v = b["categories"].pop(old)
            if new:
                b["categories"][new] = round(b["categories"].get(new, 0) + v, 2)


def rename_category(d, old, new_raw):
    """Rename (or merge into an existing category). Returns an error code or None."""
    if old not in d["categories"]:
        return "bad_category"
    new = norm_category(new_raw, [c for c in d["categories"] if c != old])
    if not new:
        return "bad_category"
    if new == old:
        return None
    d["cats_v2"] = True
    if new in d["categories"]:  # merging into another category
        d["categories"].remove(old)
        _bump(d, old, new)
    else:
        d["categories"][d["categories"].index(old)] = new
        _bump(d, old, new)
    return None


def delete_category(d, name):
    """Delete a category; its expenses move to "Other" (or the first other category)."""
    if name not in d["categories"] or len(d["categories"]) < 2:
        return "last_category"
    target = "Other" if "Other" in d["categories"] and name != "Other" else next(c for c in d["categories"] if c != name)
    d["cats_v2"] = True
    d["categories"].remove(name)
    _bump(d, name, target)
    for b in d["budgets"].values():
        b["categories"].pop(name, None)
    return None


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
    cutoff = today.isoformat()
    days = sorted({e["date"] for e in expenses if e["date"] <= cutoff})
    if not days:
        return None
    ords = [date.fromisoformat(x).toordinal() for x in days[-400:]]  # C-speed parsing, whole-day arithmetic
    current = today.toordinal() - ords[-1]
    best = current
    for i in range(1, len(ords)):
        gap = ords[i] - ords[i - 1] - 1
        if gap > best:
            best = gap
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
    items = [e for e in d["expenses"] if e["date"][:7] == m]
    spent = round(math.fsum(e["amount"] for e in items), 2)
    by = {}
    for e in items:
        by[e["category"]] = by.get(e["category"], 0) + e["amount"]
    cats = sorted(((c, round(v, 2)) for c, v in by.items()), key=lambda x: -x[1])

    b = effective_budget(d["budgets"], m)
    total = base_total = b["total"]
    cur = today.strftime("%Y-%m")
    dim = days_in_month(m)
    carry = 0.0
    if total and d["settings"].get("rollover") and m <= cur:
        carry = carry_in(d, m)
        total = round(total + carry, 2)
    s = {"month": m, "items": items, "spent": spent, "count": len(items), "cats": cats,
         "budget": total, "budget_base": base_total, "carry": carry, "cat_budgets": b["categories"], "is_current": m == cur,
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
        s["today_spent"] = round(math.fsum(e["amount"] for e in items if e["date"] == today_iso), 2)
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
        s["start_share"] = round(total / dim, 2)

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
        s["income"] = round(math.fsum(e["amount"] for e in d["income"] if e["date"][:7] == m), 2)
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
        rows.append({"name": "Other categories", "value": round(math.fsum(v for _, v in rest), 2), "hue": None})
    start = 0.0
    for r in rows:
        r["share"] = r["value"] / total * 100
        r["pct"] = round(r["share"])
        r["start"] = round(start, 3)
        r["len"] = round(max(r["share"] - (0.6 if len(rows) > 1 else 0), 0.01), 3)  # tiny gap between slices
        start += r["share"]
    return rows


def group_by_day(items, today, limit=None):
    """Keep full day totals, even when Home displays only part of a day."""
    days = defaultdict(list)
    for item in items:
        days[item["date"]].append(item)
    groups = []
    for day in sorted(days, reverse=True):
        if limit == 0:
            break
        rows = days[day]
        total = round(math.fsum(map(itemgetter("amount"), rows)), 2)
        rows.sort(key=itemgetter("id"), reverse=True)
        if limit is not None:
            rows = rows[:limit]
            limit -= len(rows)
        groups.append({"label": day_label(day, today), "total": total, "items": rows})
    return groups


def monthly_totals(expenses):
    out = {}
    for e in expenses:
        out[e["date"][:7]] = out.get(e["date"][:7], 0) + e["amount"]
    return {m: round(v, 2) for m, v in out.items()}


# ------------------------------------------------------- lent / credit ledger
LEDGER_KINDS = ("lent", "borrowed")
MAX_LEDGER = 500


def parse_ledger(fields):
    """A person-to-person entry: 'lent' = they owe you, 'borrowed' = you owe them (credit)."""
    kind = fields.get("kind", "")
    if kind not in LEDGER_KINDS:
        return None, "bad_kind"
    person = " ".join(str(fields.get("person", "")).split())[:40]
    if not person:
        return None, "bad_name"
    amount = parse_amount(fields.get("amount", ""))
    if amount is None:
        return None, "bad_amount"
    d = parse_date(fields.get("date", ""))
    if not d:
        return None, "bad_date"
    note = " ".join(str(fields.get("note", "")).split())[:120]
    return {"person": person, "amount": amount, "kind": kind, "date": d, "note": note, "paid": 0.0}, None


def valid_ledger(e):
    try:
        return (isinstance(e["id"], int) and not isinstance(e["id"], bool)
                and e["kind"] in LEDGER_KINDS and isinstance(e["person"], str) and bool(e["person"])
                and num(e["amount"]) > 0 and good_date(e["date"])
                and isinstance(e.get("note", ""), str)
                and (e.get("paid", 0) == 0 or num(e["paid"]) > 0))
    except (KeyError, TypeError, ValueError):
        return False


def ledger_left(e):
    return round(max(0.0, e["amount"] - (e.get("paid") or 0)), 2)


def ledger_totals(items):
    lent = math.fsum(ledger_left(e) for e in items if e["kind"] == "lent")
    owed = math.fsum(ledger_left(e) for e in items if e["kind"] == "borrowed")
    return {"lent": round(lent, 2), "owed": round(owed, 2),
            "open": sum(1 for e in items if ledger_left(e) > 0)}


# --------------------------------------------------------- receipt parsing
_CAT_WORDS = (
    ("Food", ("swiggy", "zomato", "restaurant", "cafe", "coffee", "pizza", "burger", "bakery", "hotel",
              "biryani", "kitchen", "dhaba", "starbucks", "dominos", "mcdonald", "food", "tea", "juice", "sweets")),
    ("Groceries", ("bigbasket", "blinkit", "zepto", "dmart", "grocery", "mart", "supermarket", "kirana",
                   "vegetable", "fruits", "milk", "provision", "store")),
    ("Transport", ("uber", "ola", "rapido", "metro", "irctc", "redbus", "fuel", "petrol", "diesel", "fastag",
                   "parking", "cab", "taxi", "bus", "railway")),
    ("Bills", ("electricity", "recharge", "jio", "airtel", "vodafone", "broadband", "bescom", "gas", "water",
               "postpaid", "dth", "bill")),
    ("Shopping", ("amazon", "flipkart", "myntra", "ajio", "meesho", "nykaa", "mall", "fashion", "textile")),
    ("Entertainment", ("netflix", "spotify", "hotstar", "bookmyshow", "cinema", "movie", "pvr", "inox", "prime")),
    ("Health", ("pharmacy", "medical", "apollo", "hospital", "clinic", "medplus", "pharmeasy", "1mg", "lab")),
)
_AMT = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}


def _to_num(raw):
    try:
        v = float(raw.replace(",", ""))
    except ValueError:
        return None
    return v if 0 < v <= 1e9 else None


def _receipt_amount(text):
    # 1) a number right after a currency mark (₹ is often misread as ?, %, z, T, X, 2 by OCR)
    for pat in (r"(?:₹|rs\.?|inr|\u20b9)\s*" + _AMT,
                r"(?:amount|paid|sent|debited|total)\D{0,12}" + _AMT,
                r"[₹?]\s*" + _AMT):
        for m in re.finditer(pat, text, re.I):
            v = _to_num(m.group(1))
            if v:
                return v
    # 2) a lone number on its own line, as in the Google Pay big-amount screen
    for line in text.splitlines():
        m = re.fullmatch(r"\s*[^\w\s]?\s*" + _AMT + r"\s*", line)
        if m and _to_num(m.group(1)) and not re.fullmatch(r"\d{6,}", m.group(1)):
            return _to_num(m.group(1))
    return None


def _receipt_date(text, today):
    for m in re.finditer(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*,?\s+(\d{4})\b", text):
        mo = _MONTHS.get(m.group(2).lower())
        if mo:
            try:
                return date(int(m.group(3)), mo, int(m.group(1))).isoformat()
            except ValueError:
                pass
    for m in re.finditer(r"\b([A-Za-z]{3})[a-z]*\s+(\d{1,2}),?\s+(\d{4})\b", text):
        mo = _MONTHS.get(m.group(1).lower())
        if mo:
            try:
                return date(int(m.group(3)), mo, int(m.group(2))).isoformat()
            except ValueError:
                pass
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b", text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            pass
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if m and good_date(m.group(0)):
        return m.group(0)
    # "Today" / "Yesterday" or nothing readable
    if re.search(r"\byesterday\b", text, re.I):
        return (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    return today


def parse_receipt(text, cats, today):
    """Read a shared payment receipt (Google Pay, PhonePe, Paytm, bank SMS...).
    Returns a dict with amount, payee, date, category, ref, received; amount is None if unreadable."""
    text = str(text or "")[:4000]
    low = text.lower()
    out = {"amount": _receipt_amount(text), "payee": "", "date": _receipt_date(text, today),
           "category": "", "ref": "", "received": False}
    out["received"] = bool(re.search(r"\b(received from|paid you|credited|money received|you received)\b", low))
    m = re.search(r"(?:paid to|payment to|sent to|to:?|paying)\s+([A-Za-z][A-Za-z0-9 .&'_-]{1,38})", text, re.I)
    if m:
        out["payee"] = " ".join(re.split(r"\s{2,}|\n|[@₹]|\bUPI\b|\bon\b\s+\d", m.group(1))[0].split())[:40]
    if not out["payee"]:
        m = re.search(r"(?:received from|from:?)\s+([A-Za-z][A-Za-z0-9 .&'_-]{1,38})", text, re.I)
        if m:
            out["payee"] = " ".join(m.group(1).split())[:40]
    m = re.search(r"(?:upi\s*(?:transaction\s*)?(?:id|ref(?:erence)?)|transaction\s*id|utr|ref(?:erence)?\s*(?:no|id|number)?)\D{0,6}(\d{9,18}|[A-Z0-9]{10,22})",
                  text, re.I)
    if m:
        out["ref"] = "".join(ch for ch in m.group(1) if ch.isalnum())[:40]
    hay = (out["payee"] + " " + low).lower()
    for cat, words in _CAT_WORDS:
        if any(w in hay for w in words):
            for c in cats:
                if c.lower() == cat.lower():
                    out["category"] = c
                    break
            else:
                out["category"] = cat if cat in ("Food", "Groceries", "Transport", "Bills", "Shopping") else ""
            if out["category"]:
                break
    if not out["category"]:
        out["category"] = next((c for c in cats if c.lower() in ("other", "others", "misc")), "")
    return out


# --------------------------------------------------------------- bar graph
def short_amount(v):
    """Compact label for the top of a bar: 950, 1.2k, 15k, 1.5L (lakh), 2.3Cr."""
    v = float(v)
    if v >= 1e7:
        return f"{v / 1e7:.1f}".rstrip("0").rstrip(".") + "Cr"
    if v >= 1e5:
        return f"{v / 1e5:.1f}".rstrip("0").rstrip(".") + "L"
    if v >= 1e4:
        return f"{v / 1e3:.0f}k"
    if v >= 1e3:
        return f"{v / 1e3:.1f}".rstrip("0").rstrip(".") + "k"
    return f"{v:.0f}"


def bar_series(expenses, mode, month, today, back=0):
    """One bar graph, three zoom levels.
    w = seven days ending today (back pages the week), m = every day of `month`,
    y = twelve months ending `month`. Returns bars + total/average and paging info."""
    by_day, by_month = {}, {}
    for e in expenses:
        by_day[e["date"]] = by_day.get(e["date"], 0) + e["amount"]
    bars = []
    if mode == "w":
        end = today - timedelta(days=7 * back)
        for i in range(6, -1, -1):
            d = end - timedelta(days=i)
            bars.append({"label": d.strftime("%a")[:2], "sub": str(d.day), "key": d.isoformat(),
                         "value": by_day.get(d.isoformat(), 0), "now": d == today, "future": d > today})
        title = f"{bars[0]['key'][8:]} {month_label(bars[0]['key'][:7], True)} – {end.day} {month_label(end.isoformat()[:7], True)}"
    elif mode == "y":
        for e in expenses:
            by_month[e["date"][:7]] = by_month.get(e["date"][:7], 0) + e["amount"]
        cur = today.isoformat()[:7]
        for i in range(11, -1, -1):
            m = month_shift(month, -i)
            bars.append({"label": month_label(m, True)[0], "sub": month_label(m, True), "key": m,
                         "value": by_month.get(m, 0), "now": m == cur, "future": m > cur})
        title = f"{month_label(bars[0]['key'], True)} {bars[0]['key'][:4]} – {month_label(month, True)} {month[:4]}"
    else:
        n = days_in_month(month)
        for i in range(1, n + 1):
            k = f"{month}-{i:02d}"
            bars.append({"label": str(i) if i in (1, 5, 10, 15, 20, 25, n) else "", "sub": str(i), "key": k,
                         "value": by_day.get(k, 0), "now": k == today.isoformat(), "future": k > today.isoformat()})
        title = month_label(month)
    top = max((b["value"] for b in bars), default=0)
    for b in bars:
        b["value"] = round(b["value"], 2)
        b["h"] = 0 if not b["value"] else max(4, round(b["value"] / top * 100))
        b["short"] = short_amount(b["value"]) if b["value"] else ""
    shown = [b for b in bars if not b["future"]]
    total = round(math.fsum(b["value"] for b in shown), 2)
    avg = round(total / len(shown), 2) if shown else 0
    peak = max(shown, key=lambda b: b["value"], default=None)
    return {"bars": bars, "total": total, "avg": avg, "title": title,
            "peak": peak if peak and peak["value"] else None, "top": round(top, 2)}


# ------------------------------------------------- money pot (credit / debit statement)
def wallet_statement(credits, expenses, today, *, include_rows=True):
    """A lump of money with no monthly reset, like a bank statement.
    Money in = credits; money out = every expense from the first credit's date onward."""
    out = {"rows": [], "added": 0.0, "spent": 0.0, "balance": 0.0, "start": None, "daily": 0.0,
           "days_left": None, "empty_on": None}
    if not credits:
        return out
    start = min(c["date"] for c in credits)
    out["start"] = start
    days = max(1, (today - date.fromisoformat(start)).days + 1)
    window = min(days, 30)
    cutoff = (today - timedelta(days=window)).isoformat()

    # Home needs only totals. Avoid copying, sorting and formatting a statement there.
    spent, recent = [], []
    for e in expenses:
        day = e["date"]
        if day >= start:
            spent.append(e["amount"])
            if day > cutoff:
                recent.append(e["amount"])
    added = [c["amount"] for c in credits]
    out["added"] = round(math.fsum(added), 2)
    out["spent"] = round(math.fsum(spent), 2)
    out["balance"] = round(math.fsum(chain(added, map(neg, spent))), 2)
    recent = math.fsum(recent)

    if include_rows:
        rows = [{"kind": "in", "id": c["id"], "date": c["date"], "amount": c["amount"],
                 "label": c.get("source") or "Money added", "sub": ""} for c in credits]
        payments = [{"kind": "out", "id": e["id"], "date": e["date"], "amount": e["amount"],
                  "label": e.get("description") or e["category"], "sub": e["category"]}
                 for e in expenses if e["date"] >= start]
        # Stable date sort keeps credits before payments on the same day.
        rows.sort(key=itemgetter("id"))
        payments.sort(key=itemgetter("id"))
        rows.extend(payments)
        rows.sort(key=itemgetter("date"))
        # Compensated summation retains small payments alongside large deposits.
        balance = correction = 0.0
        for row in rows:
            value = row["amount"] if row["kind"] == "in" else -row["amount"]
            updated = balance + value
            if abs(balance) >= abs(value):
                correction += (balance - updated) + value
            else:
                correction += (value - updated) + balance
            balance = updated
            row["balance"] = round(balance + correction, 2)
        rows.reverse()
        out["rows"] = rows
    out["daily"] = round(recent / window, 2)
    if out["balance"] > 0 and out["daily"] > 0:
        out["days_left"] = int(out["balance"] / out["daily"])
        if out["days_left"] < 36500:
            out["empty_on"] = today + timedelta(days=out["days_left"])
        else:
            out["days_left"] = None
    return out

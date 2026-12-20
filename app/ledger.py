"""Totals for months and years: earned, spent, net, categories, balances, and total money."""
import calendar
import datetime as dt

import household
from classify import counted_amount
from config import BALANCE_TYPES, JOINT, TOTAL_TYPES
from store import category_names, imports_csv, month_of, start_date


def month_label(key):
    y, m = key.split("-")
    return f"{calendar.month_abbr[int(m)]} {y}"


def month_end(key):
    y, m = map(int, key.split("-"))
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def next_month(key):
    y, m = map(int, key.split("-"))
    return f"{y + (m == 12)}-{(m % 12) + 1:02d}"


def last_finished_month(data):
    """The most recent month that is over (October on Nov 11), never before the start month."""
    today = dt.date.today()
    key = f"{today.year - (today.month == 1)}-{(today.month - 2) % 12 + 1:02d}"
    return max(key, start_date(data).strftime("%Y-%m"))


def all_months(data, through=None):
    """Every month from the start through the last finished month. A month still in progress shows up
    only once it has something in it (a transaction, a balance, an adjustment, or a No activity mark)."""
    with_data = [month_of(t["date"]) for t in data["transactions"]]
    with_data += [k for k, m in data["months"].items()
                  if m.get("balances") or m.get("adjustments") or m.get("no_activity")]
    last = max([through or last_finished_month(data)] + with_data)
    key, out = start_date(data).strftime("%Y-%m"), []
    while key <= last:
        out.append(key)
        key = next_month(key)
    return out


def adjustments_total(data, key):
    return round(sum(a["amount"] for a in data["months"].get(key, {}).get("adjustments", [])), 2)


def summarize(transactions, adjustments, categories, earners):
    """Totals for a set of transactions. income has each earner (the people, then Joint, where manual
    adjustments count); by_category lists the given categories, plus any other one found."""
    s = {"income": {e: 0.0 for e in earners}, "spent": 0.0, "by_category": {c: 0.0 for c in categories}}
    s["income"][JOINT] = s["income"].get(JOINT, 0.0) + adjustments
    for t in transactions:
        c = counted_amount(t)
        if not c:
            continue
        kind, cat, amt = c
        if kind == "income":
            who = household.earner_of(cat)
            s["income"][who] = s["income"].get(who, 0.0) + amt
        else:
            s["by_category"][cat] = s["by_category"].get(cat, 0.0) + amt
            s["spent"] += amt
    s["earned"] = sum(s["income"].values())
    s["net"] = s["earned"] - s["spent"]
    s["rate"] = (s["net"] / s["earned"]) if s["earned"] > 0 else None
    for k in ("spent", "earned", "net"):
        s[k] = round(s[k], 2)
    s["income"] = {k: round(v, 2) for k, v in s["income"].items()}
    s["by_category"] = {k: round(v, 2) for k, v in s["by_category"].items()}
    return s


def month_transactions(data, key):
    return [t for t in data["transactions"] if month_of(t["date"]) == key]


def month_summary(data, key):
    return summarize(month_transactions(data, key), adjustments_total(data, key), category_names(data),
                     household.earners(data))


def year_summary(data, year):
    keys = [k for k in all_months(data) if k.startswith(str(year))]
    txns = [t for t in data["transactions"] if t["date"].startswith(str(year))]
    return summarize(txns, sum(adjustments_total(data, k) for k in keys), category_names(data),
                     household.earners(data))


def prev_month(key):
    y, m = map(int, key.split("-"))
    return f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"


def account_flow(data, account_id, key):
    """Money in minus money out for one account in one month, transfers included."""
    return round(sum(t["amount"] for t in data["transactions"]
                     if t["account_id"] == account_id and month_of(t["date"]) == key), 2)


def balances(data, key):
    """Each balance-box account's balance for a month: (amount or None, kind), where kind is
    "entered" (typed in), "estimated" (the month was filled: last month's balance, plus the month's
    imported money in and out for accounts that take CSVs), "carried" (a skipped month repeats the
    last balance), or None. Estimates are worked out fresh each time, so late CSVs update them."""
    start = start_date(data).strftime("%Y-%m")
    keys = []
    k = key
    while k >= start:
        keys.append(k)
        k = prev_month(k)
    keys.reverse()
    out = {}
    for a in data["accounts"]:
        if a["type"] not in TOTAL_TYPES:
            continue
        value, kind = None, None
        for k in keys:
            m = data["months"].get(k, {})
            entered = m.get("balances", {}).get(a["id"])
            if entered is not None:
                value, kind = entered, "entered"
            elif value is None:
                kind = None
            elif m.get("filled"):
                flow = account_flow(data, a["id"], k) if imports_csv(a) else 0
                value = round(value + flow, 2)
                kind = "estimated"
            else:
                kind = "carried"
        out[a["id"]] = (value, kind)
    return out


def group_balances(data, key, include_cash=False):
    """Savings (savings, CD, investment) for one month:
    {"<person>": (sum, any_carried), ..., "Joint": (...), "Combined": (...), "Total money": (...)}.
    Total money also counts checking and Venmo balances; None until any balance is entered."""
    b = balances(data, key)
    groups = {g: [0.0, False] for g in household.groups(data) + ["Combined"]}
    total = [None, False]
    for a in data["accounts"]:
        if a["id"] not in b:
            continue
        value, kind = b[a["id"]]
        if value is None:
            continue
        carried = kind in ("carried", "estimated")  # shown in yellow
        total = [(total[0] or 0.0) + value, total[1] or carried]
        if a["type"] not in BALANCE_TYPES and not include_cash:
            continue  # checking and Venmo count toward Total money, and toward the groups only with include_cash
        for g in (household.group_of(data, a), "Combined"):
            groups.setdefault(g, [0.0, False])
            groups[g][0] += value
            groups[g][1] = groups[g][1] or carried
    out = {g: (round(v, 2), c) for g, (v, c) in groups.items()}
    out["Total money"] = (None if total[0] is None else round(total[0], 2), total[1])
    return out


def account_status(data, key):
    """Checklist state for each open account in a month."""
    m = data["months"].get(key, {})
    with_txns = {t["account_id"] for t in month_transactions(data, key)}
    bal = balances(data, key)
    rows = []
    for a in data["accounts"]:
        if a["status"] != "Open":
            continue
        row = {"id": a["id"], "name": a["name"], "bank": a["bank"], "group": household.group_of(data, a),
               "owners": household.owner_label(data, a), "type": a["type"],
               "csv": imports_csv(a), "balance_box": a["type"] in TOTAL_TYPES}
        if row["csv"]:
            if a["id"] in with_txns:
                row["state"] = "imported"
            elif a["id"] in m.get("no_activity", []):
                row["state"] = "no_activity"
            else:
                row["state"] = "needed"
        if row["balance_box"]:
            entered = m.get("balances", {}).get(a["id"])
            value, kind = bal[a["id"]]
            row["balance"] = entered
            row["carried"] = None if entered is not None else value
            row["estimated"] = kind == "estimated"
        rows.append(row)
    return rows


def fill_ready(data, key):
    """Fill empty balances works once every CSV row is Imported or No activity."""
    return all(r["state"] != "needed" for r in account_status(data, key) if r["csv"])


def month_gaps(data, key):
    return sum(1 for r in account_status(data, key) if r["csv"] and r["state"] == "needed")

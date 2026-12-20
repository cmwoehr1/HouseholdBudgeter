"""The app's data file: people, accounts, rules, every imported transaction, balances, and adjustments."""
import copy
import datetime as dt
import hashlib
import json
import os
import uuid

import classify
import household
import parsers
from config import (BACKUP_FILE, CATEGORIES, CATEGORY_COLORS, CSV_TYPES, DATA_DIR, DATA_FILE, DEFAULT_RULES,
                    EXTRA_CATEGORY_COLORS, FALLBACK_CATEGORY, TOTAL_TYPES, TRANSFER)

_backed_up = False  # the backup is taken once per app session, before the first change


def default_data():
    return {
        "version": 1,
        "setup_done": False,   # the first-run setup screen shows until this is set
        "start_month": None,   # "2026-10": transactions before this month are ignored; chosen during setup
        "people": [],          # [{"id", "name", "employers": [...]}]; see household.py
        "accounts": [],        # each with "owners": [person ids]; two or more owners = a joint account
        "formats": [],         # custom bank CSV formats set up in the app; see parsers._custom
        "rules": copy.deepcopy(DEFAULT_RULES),
        "transactions": [],
        "months": {},          # "2026-09": {"no_activity": [...], "balances": {...}, "adjustments": [...]}
        "imported_files": [],  # files waiting to go to the Trash after the next successful save
        # Spending categories, in order. removed_from "2026-11" = hidden from that month on (earlier months keep it).
        "categories": [{"name": n, "color": c, "removed_from": None} for n, c in zip(CATEGORIES, CATEGORY_COLORS)],
    }


def load():
    if not DATA_FILE.exists():
        return default_data()
    with open(DATA_FILE, encoding="utf-8") as f:
        data = json.load(f)
    for k, v in default_data().items():
        data.setdefault(k, v)
    return data


def start_date(data):
    """The first day the app counts. Before setup picks a month, it's the start of last month."""
    if data.get("start_month"):
        return dt.date(int(data["start_month"][:4]), int(data["start_month"][5:7]), 1)
    today = dt.date.today()
    return dt.date(today.year - (today.month == 1), (today.month - 2) % 12 + 1, 1)


# ---------------------------------------------------------------------------- categories

def category_names(data):
    """Every category ever set up, removed ones included, in order."""
    return [c["name"] for c in data["categories"]]


def category_colors(data):
    return {c["name"]: c["color"] for c in data["categories"]}


def is_active(cat, month):
    return not cat.get("removed_from") or month < cat["removed_from"]


def active_categories(data, month=None):
    """The categories offered for a month (this month when none is given)."""
    month = month or dt.date.today().strftime("%Y-%m")
    return [c["name"] for c in data["categories"] if is_active(c, month)]


def add_category(data, name):
    name = " ".join(name.split())
    reserved = {TRANSFER.lower(), household.JOINT_INCOME.lower()}
    if not name or name.lower() in reserved or name.lower().startswith(("income", "refund", "reimbursement")):
        raise ValueError("Pick a different name for the category.")
    existing = next((c for c in data["categories"] if c["name"].lower() == name.lower()), None)
    if existing:
        if not existing.get("removed_from"):
            raise ValueError(f"There's already a category called {existing['name']}.")
        existing["removed_from"] = None  # adding a removed category back
        return existing
    used = {c["color"] for c in data["categories"]}
    color = next((c for c in EXTRA_CATEGORY_COLORS if c not in used), EXTRA_CATEGORY_COLORS[0])
    cat = {"name": name, "color": color, "removed_from": None}
    other = next((i for i, c in enumerate(data["categories"]) if c["name"] == FALLBACK_CATEGORY), len(data["categories"]))
    data["categories"].insert(other, cat)  # new ones go just above Other
    return cat


def remove_category(data, name, from_month=None):
    """Hides a category from from_month on (default: this month). Earlier months keep it. Its rules, and rows
    from that month on that are still waiting for review, move to Other. Returns how many rows moved."""
    if name == FALLBACK_CATEGORY:
        raise ValueError(f"{FALLBACK_CATEGORY} can't be removed; it's where anything uncategorized goes.")
    cat = next(c for c in data["categories"] if c["name"] == name)
    cat["removed_from"] = from_month or dt.date.today().strftime("%Y-%m")
    for r in data["rules"]:
        if r["category"] == name:
            r["category"] = FALLBACK_CATEGORY
    moved = 0
    for t in data["transactions"]:
        if t["category"] == name and t["review"] and month_of(t["date"]) >= cat["removed_from"]:
            t["category"] = FALLBACK_CATEGORY
            moved += 1
    return moved


def own_banks(data):
    return {a["bank"].upper() for a in data["accounts"] if a.get("bank")}


def recheck_unconfirmed(data):
    """Re-runs the transfer check on rows still waiting in Needs review, so a fix to the transfer rules
    also catches rows imported before it. Returns how many became transfers."""
    changed = 0
    banks = own_banks(data)
    for t in data["transactions"]:
        a = account(data, t["account_id"])
        if t["review"] not in ("new_merchant", "money_in") or not a:
            continue
        fresh = classify.classify(dict(t), a["type"], household.incomes(data), data["rules"], banks)
        if fresh["category"] == classify.TRANSFER:
            t.update(category=classify.TRANSFER, review="", auto=True)
            changed += 1
    return changed


def save(data):
    """Writes the data file. The first write of each session keeps the previous file as the one backup."""
    global _backed_up
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not _backed_up and DATA_FILE.exists():
        os.replace(DATA_FILE, BACKUP_FILE)
        _backed_up = True
    tmp = DATA_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, DATA_FILE)


def month_of(date_str):
    return date_str[:7]


def month_entry(data, key):
    m = data["months"].setdefault(key, {})
    m.setdefault("no_activity", [])
    m.setdefault("balances", {})
    m.setdefault("adjustments", [])
    return m


def account(data, account_id):
    return next((a for a in data["accounts"] if a["id"] == account_id), None)


def imports_csv(a):
    return a["type"] in CSV_TYPES or (a["type"] == "Savings" and a.get("import_csv"))


# ---------------------------------------------------------------------------- importing

def _candidates(data, pf):
    """Accounts a file could belong to, when the app can't tell on its own."""
    open_csv = [a for a in data["accounts"] if a["status"] == "Open" and imports_csv(a)]
    if pf.fmt in ("capital_one", "apple"):
        return [a for a in open_csv if a["type"] == "Credit card"]
    if pf.fmt == "venmo":
        return [a for a in open_csv if a["type"] == "Payment app"]
    if pf.fmt in ("nwfcu", "capital_one_bank"):
        return [a for a in open_csv if a["type"] != "Credit card"]
    if pf.fmt == "custom":
        return open_csv
    usaa = [a for a in open_csv if a["bank"].upper() == "USAA"]
    return usaa or open_csv


def _resolve(data, pf, account_id):
    """Returns {row index: (account, card)} or None when the app needs to ask which account."""
    if account_id:
        # The chosen account is remembered for next time. pf.learned lists what was added, so deleting this
        # import can forget it again; an id moves off any other account so a file can't match two accounts.
        a = account(data, account_id)
        pf.learned = []
        if pf.by_card:
            known = {c["last4"] for c in a["cards"]}
            for card in pf.ids:
                if card not in known:
                    a["cards"].append({"last4": card, "nickname": ""})
                    pf.learned.append([a["id"], "card", card])
        elif pf.fmt in ("nwfcu", "venmo", "capital_one_bank"):
            for i in pf.ids:
                for other in data["accounts"]:
                    if other is not a and i in other.get("csv_ids", []):
                        other["csv_ids"].remove(i)
                if i not in a.setdefault("csv_ids", []):
                    a["csv_ids"].append(i)
                    pf.learned.append([a["id"], "csv_id", i])
        return {i: (a, r.get("card", "")) for i, r in enumerate(pf.rows)}

    if pf.by_card:
        # Capital One's file is always a card's; a custom format's card column can belong to any account.
        by_card = {c["last4"]: a for a in data["accounts"] if pf.fmt == "custom" or a["type"] == "Credit card"
                   for c in a["cards"]}
        if not pf.ids or any(card not in by_card for card in pf.ids):
            return None
        return {i: (by_card[r["card"]], r["card"]) for i, r in enumerate(pf.rows)}
    if pf.fmt in ("nwfcu", "venmo", "capital_one_bank"):
        by_id = {i: a for a in data["accounts"] for i in a.get("csv_ids", [])}
        if not pf.ids or any(i not in by_id for i in pf.ids):
            return None
        if pf.fmt == "venmo":
            a = by_id[pf.ids[0]]
            return {i: (a, "") for i in range(len(pf.rows))}
        return {i: (by_id[r["csv_id"]], "") for i, r in enumerate(pf.rows)}
    if pf.fmt == "apple":
        apple = [a for a in _candidates(data, pf) if a["bank"].lower() == "apple"]
        if len(apple) == 1:
            return {i: (apple[0], "") for i in range(len(pf.rows))}
    return None  # USAA files, and custom formats without a card column, never say which account they are


def _option(data, a):
    return {"id": a["id"], "label": f"{a['name']} ({household.owner_label(data, a)})"}


def _dedupe_key(t):
    if t.get("ext_id"):
        return (t["account_id"], t["ext_id"])
    return (t["account_id"], t["card"], t["date"], t["amount"], t["description"].upper())


def import_csv(data, name, text, account_id=None, path=None, group=None, only_month=None):
    """Adds a CSV's transactions. Returns a result dict for the screen.
    only_month ("2026-10"): the file is for that month, so rows dated in any other month are left out."""
    try:
        pf = parsers.parse(text, data["formats"])
    except parsers.UnknownFormat as e:
        return {"status": "unknown_format", "file": name, "headers": e.headers, "samples": e.samples}
    except (ValueError, KeyError, IndexError) as e:
        return {"status": "error", "file": name, "message": str(e) if isinstance(e, ValueError)
                else "The columns in this file weren't what the app expected."}
    if only_month and pf.rows and not any(r["date"].strftime("%Y-%m") == only_month for r in pf.rows):
        label = dt.date(int(only_month[:4]), int(only_month[5:]), 1).strftime("%B %Y")
        return {"status": "error", "file": name,
                "message": f"Nothing in this file is from {label}, the month on screen. Switch to the file's month and drop it again."}
    mapping = _resolve(data, pf, account_id)
    if mapping is None:
        options = _candidates(data, pf)
        if group:
            # Dropped on a column: only that person's ("Alex") or that bank's ("bank:USAA") accounts are possible.
            if group.startswith("bank:"):
                options = [a for a in options if a["bank"] == group[5:]]
            else:
                options = [a for a in options if household.group_of(data, a) == group]
            if len(options) == 1:
                return import_csv(data, name, text, account_id=options[0]["id"], path=path, only_month=only_month)
        if not options:
            return {"status": "error", "file": name,
                    "message": f"None of the open {group.removeprefix('bank:') + ' ' if group else ''}accounts can take a {pf.label} file."}
        fmt = next((f for f in data["formats"] if f["id"] == pf.format_id), {})
        return {"status": "needs_account", "file": name, "format": pf.label, "group": group,
                "remembers": pf.by_card or pf.fmt in ("nwfcu", "venmo", "capital_one_bank", "apple"),
                "preselect": fmt.get("last_account"), "options": [_option(data, a) for a in options]}

    if pf.format_id and account_id:
        # Next time this format's file is offered to the same account first.
        next((f for f in data["formats"] if f["id"] == pf.format_id), {})["last_account"] = account_id
    start = start_date(data)
    existing = {}
    for t in data["transactions"]:
        k = _dedupe_key(t)
        existing[k] = existing.get(k, 0) + 1
    seen_in_file = {}
    banks = own_banks(data)
    added = dups = old = other = 0
    now = dt.datetime.now().isoformat(timespec="seconds")
    import_id = uuid.uuid4().hex[:10]
    touched = set()
    for i, r in enumerate(pf.rows):
        a, card = mapping[i]
        if r["date"] < start:
            old += 1
            continue
        if only_month and r["date"].strftime("%Y-%m") != only_month:
            other += 1
            continue
        amount = r["amount"]
        if pf.sign_depends_on_account and a["type"] == "Credit card":
            amount = -amount  # USAA cards list purchases as positive numbers
        t = {
            "id": uuid.uuid4().hex[:12], "account_id": a["id"], "card": card,
            "date": r["date"].isoformat(), "description": r["description"], "amount": round(amount, 2),
            "merchant": (r["merchant"] if pf.fmt == "venmo" else classify.merchant_key(r["merchant"] or r["description"])),
            "bank_category": r.get("bank_category", ""), "match_text": r.get("match_text", ""),
            "ext_id": r.get("ext_id", ""), "source": pf.fmt, "file": name, "imported_at": now, "import_id": import_id,
            "venmo_type": r.get("venmo_type", ""), "is_payment_category": r.get("is_payment_category", False),
        }
        k = _dedupe_key(t)
        seen_in_file[k] = seen_in_file.get(k, 0) + 1
        if seen_in_file[k] <= existing.get(k, 0):
            dups += 1  # already imported from an earlier or overlapping CSV
            continue
        classify.classify(t, a["type"], household.incomes(data), data["rules"], banks)
        if t["category"] != TRANSFER and not household.is_income(t["category"]) and t["category"] not in active_categories(data, month_of(t["date"])):
            t["category"] = FALLBACK_CATEGORY  # the guess was a category removed for that month
        data["transactions"].append(t)
        touched.add((a["id"], month_of(t["date"])))
        added += 1

    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    data["imported_files"].append({"name": name, "path": path, "sha256": digest, "imported_at": now})
    data.setdefault("imports", []).append({"id": import_id, "file": name, "imported_at": now,
                                           "learned": getattr(pf, "learned", [])})
    accounts = sorted({a["name"] for a, _ in mapping.values()})
    closed = sorted({a["name"] for a, _ in mapping.values() if a["status"] == "Closed"})
    return {"status": "imported", "file": name, "accounts": accounts, "closed": closed, "added": added, "duplicates": dups,
            "ignored_old": old, "other_month": other, "start_label": f"{start:%b %-d, %Y}", "skipped_pending": pf.skipped_pending,
            "months": sorted({m for _, m in touched})}


# ---------------------------------------------------------------------------- statement PDFs

def import_statement(data, name, text, mapping=None):
    """Fills month-end balances from a bank statement's account summary. Without `mapping` it always asks
    which of your accounts each statement account is, with the last answers filled in, so a wrong answer
    can be fixed by dropping the statement again. `mapping` = {last4: account id or "skip"}.
    A statement balance is the bank's own number, so it replaces whatever the box held."""
    try:
        st = parsers.parse_statement(text)
    except ValueError as e:
        return {"status": "error", "file": name, "message": str(e)}
    key = st["period_end"].strftime("%Y-%m")
    if st["period_end"] < start_date(data):
        return {"status": "error", "file": name,
                "message": f"This statement ends before the app's start ({start_date(data):%b %-d, %Y}), so it was left alone."}
    skip = data.setdefault("statement_skip", [])
    boxes = [a for a in data["accounts"] if a["status"] == "Open" and a["type"] in TOTAL_TYPES]
    if mapping is None:
        by_last4 = {i: a for a in boxes for i in a.get("csv_ids", [])}
        same_bank = [a for a in boxes if a["bank"] == st["bank"]] or boxes
        return {"status": "needs_mapping", "file": name, "bank": st["bank"], "month": key,
                "lines": [{"last4": x["last4"], "label": f"{x['name']} ...{x['last4']}", "balance": x["balance"],
                           "current": by_last4[x["last4"]]["id"] if x["last4"] in by_last4 else
                           ("skip" if x["last4"] in skip else "")} for x in st["accounts"]],
                "options": [_option(data, a) for a in same_bank]}
    balances = month_entry(data, key)["balances"]
    filled, skipped = [], []
    for x in st["accounts"]:
        last4, choice = x["last4"], mapping.get(x["last4"], "skip")
        # Forget any earlier answer for this account number, then remember this one.
        for a in data["accounts"]:
            if last4 in a.get("csv_ids", []):
                if a["id"] != choice and a["id"] in balances and balances[a["id"]] == round(x["balance"], 2):
                    del balances[a["id"]]  # undo a balance this statement filled under the earlier answer
                a["csv_ids"].remove(last4)
        if last4 in skip:
            skip.remove(last4)
        a = account(data, choice)
        if a:
            a.setdefault("csv_ids", []).append(last4)
            balances[a["id"]] = round(x["balance"], 2)
            filled.append({"account": a["name"], "balance": x["balance"]})
        else:
            skip.append(last4)
            skipped.append(f"{x['name']} ...{last4}")
    return {"status": "statement", "file": name, "month": key, "filled": filled, "skipped": skipped}


# ---------------------------------------------------------------------------- imported files

def _import_key(t):
    # Imports made before the log existed are told apart by file name and import time.
    return t.get("import_id") or f"{t['file']}|{t['imported_at']}"


def list_imports(data, key_month=None):
    """Each import that added transactions, newest first; only those touching key_month when given."""
    batches = {}
    for t in data["transactions"]:
        b = batches.setdefault(_import_key(t), {"key": _import_key(t), "file": t["file"], "imported_at": t["imported_at"],
                                                "accounts": {}, "count": 0, "months": set()})
        a = account(data, t["account_id"])
        name = a["name"] if a else "Deleted account"
        b["accounts"][name] = b["accounts"].get(name, 0) + 1
        b["count"] += 1
        b["months"].add(month_of(t["date"]))
    out = [dict(b, months=sorted(b["months"])) for b in batches.values()
           if key_month is None or key_month in b["months"]]
    return sorted(out, key=lambda b: b["imported_at"], reverse=True)


def delete_import(data, key):
    """Removes every transaction one import added, and forgets the account it taught the app, if any."""
    before = len(data["transactions"])
    data["transactions"] = [t for t in data["transactions"] if _import_key(t) != key]
    entry = next((i for i in data.get("imports", []) if i["id"] == key), None)
    if entry:
        for account_id, kind, value in entry["learned"]:
            a = account(data, account_id)
            if not a:
                continue
            if kind == "card":
                a["cards"] = [c for c in a["cards"] if c["last4"] != value]
            elif value in a.get("csv_ids", []):
                a["csv_ids"].remove(value)
        data["imports"].remove(entry)
    return before - len(data["transactions"])

"""The local web server behind the app's screens. Only reachable from this Mac."""
import datetime as dt
import hashlib
import json
import subprocess
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import classify
import household
import ledger
import parsers
import spreadsheet
import store
from config import ACCOUNT_TYPES, ARCHIVE_DIR, IMPORT_DIR, NUMBERS_FILE, PORT, TRANSFER

STATIC = Path(__file__).resolve().parent / "static"
LOCK = threading.Lock()
DATA = None
last_heartbeat = time.time()


def _today_month():
    """The month the screens open on: the last finished one, since the current month isn't complete yet."""
    return ledger.last_finished_month(DATA)


# ---------------------------------------------------------------------------- views

def state(month):
    d = DATA
    months = ledger.all_months(d)
    month = month if month in months else _today_month()
    rows = ledger.account_status(d, month)
    csv_rows = [r for r in rows if r["csv"]]
    bal_rows = [r for r in rows if r["balance_box"]]
    review_counts = {}
    for t in d["transactions"]:
        if t["review"]:
            k = store.month_of(t["date"])
            review_counts[k] = review_counts.get(k, 0) + 1
    waiting = sorted(p.name for p in IMPORT_DIR.glob("*.csv")) if IMPORT_DIR.exists() else []
    return {
        "month": month, "month_label": _long_label(month),
        "months": [{"key": k, "label": ledger.month_label(k), "gaps": ledger.month_gaps(d, k)} for k in months],
        "setup_done": d["setup_done"], "accounts": rows, "groups": household.groups(d),
        "csv_done": sum(1 for r in csv_rows if r["state"] != "needed"), "csv_total": len(csv_rows),
        "balances_done": sum(1 for r in bal_rows if r["balance"] is not None), "balances_total": len(bal_rows),
        "balances_estimated": sum(1 for r in bal_rows if r["balance"] is None and r["estimated"]),
        "filled": bool(d["months"].get(month, {}).get("filled")), "fill_ready": ledger.fill_ready(d, month),
        "adjustments": d["months"].get(month, {}).get("adjustments", []),
        "review_counts": review_counts, "summary": ledger.month_summary(d, month),
        "import_waiting": waiting, "imports": store.list_imports(d, month), "files_to_trash": len(d["imported_files"]),
        "numbers_file": str(NUMBERS_FILE), "has_numbers": NUMBERS_FILE.exists(),
    }


def _long_label(key):
    y, m = map(int, key.split("-"))
    return dt.date(y, m, 1).strftime("%B %Y")


def category_options(month=None):
    """The menus' choices: the categories in use for that month (this month when none is given)."""
    return {"categories": store.active_categories(DATA, month), "income": household.income_labels(DATA),
            "transfer": TRANSFER}


def transactions(month):
    d = DATA
    out = []
    for t in sorted(ledger.month_transactions(d, month), key=lambda t: (t["date"], t["description"])):
        a = store.account(d, t["account_id"])
        out.append({
            "id": t["id"], "date": t["date"], "description": t["description"], "merchant": t["merchant"],
            "amount": t["amount"], "category": t["category"], "auto": t["auto"], "review": t["review"],
            "locked": t.get("locked", False), "account": spreadsheet.card_label(d, t),
            "account_type": a["type"] if a else "", "bank_category": t.get("bank_category", ""),
        })
    return {"month": month, "month_label": _long_label(month), "transactions": out,
            "summary": ledger.month_summary(d, month), "options": category_options(month),
            "review_elsewhere": {k: v for k, v in state(month)["review_counts"].items() if k != month},
            "files_to_trash": len(d["imported_files"])}


# ---------------------------------------------------------------------------- actions

def find_original(name, text):
    """Where a CSV dropped on the page lives on disk, so it can go to the Trash after saving."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    home = Path.home()
    for folder in (IMPORT_DIR, home / "Downloads", home / "Desktop"):
        p = folder / name
        try:
            if p.is_file() and hashlib.sha256(p.read_text(encoding="utf-8-sig").encode("utf-8")).digest() == digest:
                return str(p)
        except (OSError, UnicodeDecodeError):
            pass
    return None


def do_import(p):
    text = p["text"].lstrip("﻿")
    path = p.get("path") or find_original(p["name"], text)
    r = store.import_csv(DATA, p["name"], text, account_id=p.get("account_id"), path=path, group=p.get("group"),
                         only_month=p.get("month"))
    if r["status"] == "imported":
        store.save(DATA)
    return r


PDFTEXT = Path(__file__).resolve().parent / "tools" / "pdftext"


def pdf_text(pdf_bytes):
    """The text of a PDF, read with the app's small macOS PDFKit tool (built the first time it's needed)."""
    import tempfile
    if not PDFTEXT.exists():
        res = subprocess.run(["swiftc", "-O", str(PDFTEXT) + ".swift", "-o", str(PDFTEXT)], capture_output=True,
                             text=True, timeout=300)
        if res.returncode != 0:
            raise ValueError("Reading statement PDFs needs Apple's command line tools. Install them by running "
                             "xcode-select --install in Terminal, then drop the PDF again.")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(pdf_bytes)
        f.flush()
        res = subprocess.run([str(PDFTEXT), f.name], capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise ValueError(res.stderr.strip() or "Couldn't read that PDF.")
    return res.stdout


def import_statement(p):
    import base64
    r = store.import_statement(DATA, p["name"], pdf_text(base64.b64decode(p["data"])), mapping=p.get("mapping"))
    if r["status"] == "statement":
        store.save(DATA)
    return r


def import_folder(_p):
    results = []
    for f in sorted(IMPORT_DIR.glob("*.csv")):
        if any(x.get("path") == str(f) for x in DATA["imported_files"]):
            continue  # already imported, waiting for the next save to move it to the Trash
        text = f.read_text(encoding="utf-8-sig")
        r = store.import_csv(DATA, f.name, text, path=str(f), only_month=_p.get("month"))
        if r["status"] in ("needs_account", "unknown_format"):
            r["path"] = str(f)
        results.append(r)
    store.save(DATA)
    return {"results": results}


def import_with_path(p):
    f = Path(p["path"])
    r = store.import_csv(DATA, f.name, f.read_text(encoding="utf-8-sig"), account_id=p["account_id"], path=str(f),
                         only_month=p.get("month"))
    store.save(DATA)
    return r


def delete_import(p):
    removed = store.delete_import(DATA, p["key"])
    store.save(DATA)
    return {"ok": True, "removed": removed}


def set_no_activity(p):
    m = store.month_entry(DATA, p["month"])
    if p["value"] and p["account_id"] not in m["no_activity"]:
        m["no_activity"].append(p["account_id"])
    if not p["value"] and p["account_id"] in m["no_activity"]:
        m["no_activity"].remove(p["account_id"])
    store.save(DATA)
    return {"ok": True}


def set_balance(p):
    m = store.month_entry(DATA, p["month"])
    if p.get("amount") is None:
        m["balances"].pop(p["account_id"], None)
    else:
        m["balances"][p["account_id"]] = round(float(p["amount"]), 2)
    store.save(DATA)
    return {"ok": True}


def fill_balances(p):
    """Marks the month as filled: every blank balance box becomes an estimate (see ledger.balances)."""
    if not ledger.fill_ready(DATA, p["month"]):
        raise ValueError("Import or mark No activity for every CSV account this month first.")
    store.month_entry(DATA, p["month"])["filled"] = True
    store.save(DATA)
    rows = [r for r in ledger.account_status(DATA, p["month"]) if r["balance_box"]]
    filled = sum(1 for r in rows if r["balance"] is None and r["estimated"])
    blank = sum(1 for r in rows if r["balance"] is None and r["carried"] is None)
    return {"ok": True, "filled": filled, "blank": blank}


def adjustment(p):
    m = store.month_entry(DATA, p["month"])
    if p["action"] == "add":
        m["adjustments"].append({"description": p["description"].strip() or "Manual adjustment",
                                 "amount": round(float(p["amount"]), 2)})
    else:
        del m["adjustments"][int(p["index"])]
    store.save(DATA)
    return {"ok": True}


def _txn(id_):
    return next(t for t in DATA["transactions"] if t["id"] == id_)


def _upsert_rule(t, category):
    kind = "person" if t.get("source") == "venmo" else "merchant"
    pattern = t["merchant"]
    for r in DATA["rules"]:
        if r["pattern"].upper() == pattern.upper() and r.get("kind") == kind:
            r["category"] = category
            return
    DATA["rules"].append({"pattern": pattern, "kind": kind, "category": category})


def set_category(p):
    """Changing a category for one row, or for a group of matching rows (`ids`).
    With always=True the merchant's rule is saved and its other Auto rows follow."""
    ids = p.get("ids") or [p["id"]]
    t = _txn(ids[0])
    for id_ in ids:
        o = _txn(id_)
        o["category"] = p["category"]
        o["auto"] = False
    changed = len(ids)
    if p.get("always"):
        _upsert_rule(t, p["category"])
        for o in DATA["transactions"]:
            if o["id"] not in ids and o["auto"] and not o.get("locked") and o["merchant"] == t["merchant"] \
                    and o["account_id"] and (o["amount"] < 0) == (t["amount"] < 0):
                o["category"] = p["category"]
                changed += 1
    store.save(DATA)
    return {"ok": True, "changed": changed}


def confirm(p):
    """Confirms Needs review rows. A new merchant's choice is saved to Category rules and applied to
    the other unconfirmed rows from the same merchant. A company group sends `rule` ({pattern, category}):
    each row keeps the category it has (so one can be an exception), and a single rule is saved for the
    company, which also files its other unconfirmed rows."""
    if p.get("rule"):
        return confirm_company(p)
    confirmed = 0
    for id_ in p["ids"]:
        t = _txn(id_)
        if not t["review"]:
            continue
        if t["review"] == "new_merchant":
            _upsert_rule(t, t["category"])
            venmo = t.get("source") == "venmo"
            for o in DATA["transactions"]:
                if o is not t and o["review"] == "new_merchant" and o["merchant"] == t["merchant"] \
                        and (o.get("source") == "venmo") == venmo and o["id"] not in p["ids"]:
                    o["category"], o["review"], o["auto"] = t["category"], "", True
                    confirmed += 1
        t["review"] = ""
        confirmed += 1
    store.save(DATA)
    return {"ok": True, "confirmed": confirmed}


def confirm_company(p):
    pattern, category = p["rule"]["pattern"].strip().upper(), p["rule"]["category"]
    first = _txn(p["ids"][0])
    kind = "person" if first.get("source") == "venmo" else "merchant"
    confirmed = 0
    for id_ in p["ids"]:
        t = _txn(id_)
        if t["review"]:
            t["review"] = ""
            confirmed += 1
    rule = next((r for r in DATA["rules"] if r["pattern"].upper() == pattern and r.get("kind") == kind), None)
    if rule:
        rule["category"] = category
    else:
        DATA["rules"].append({"pattern": pattern, "kind": kind, "category": category})
    for o in DATA["transactions"]:
        if o["review"] == "new_merchant" and o["id"] not in p["ids"] and (o.get("source") == "venmo") == (kind == "person") \
                and (o["merchant"].upper() == pattern if kind == "person" else o["merchant"].upper().startswith(pattern)):
            o["category"], o["review"], o["auto"] = category, "", True
            confirmed += 1
    store.save(DATA)
    return {"ok": True, "confirmed": confirmed}


def save_numbers(_p):
    msgs = []
    spreadsheet.build_workbook(DATA)
    spreadsheet.convert_to_numbers()
    msgs.append(f"Saved {NUMBERS_FILE.name}.")
    zipped, missing, archive = archive_imported()
    if zipped:
        msgs.append(f"Zipped {zipped} imported CSV{'s' if zipped != 1 else ''} into Imported Files/{archive.name} "
                    "and moved the originals to the Trash.")
    for name in missing:
        msgs.append(f"Couldn't find {name} on disk, so it wasn't zipped.")
    DATA["imported_files"] = []
    store.save(DATA)
    return {"ok": True, "messages": msgs}


def archive_imported():
    """Zips the CSVs imported since the last save into Imported Files/, then moves the originals to the Trash.
    Only files that still match what was imported are touched, and the originals go only after the zip is
    written and checked. Returns (count, missing names, zip path)."""
    import zipfile
    found, missing = {}, []
    for f in DATA["imported_files"]:
        path = Path(f["path"]) if f.get("path") else None
        if not path or not path.is_file():
            missing.append(f["name"])
            continue
        if str(path) in found:
            continue
        try:
            same = hashlib.sha256(path.read_text(encoding="utf-8-sig").lstrip("\ufeff").encode("utf-8")).hexdigest() \
                == f["sha256"]
        except (OSError, UnicodeDecodeError):
            same = False
        if same:
            found[str(path)] = path
        else:
            missing.append(f["name"])
    if not found:
        return 0, list(dict.fromkeys(missing)), None
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    archive = ARCHIVE_DIR / f"Imported {dt.datetime.now():%Y-%m-%d %H-%M-%S}.zip"
    names = set()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in found.values():
            name, n = path.name, 2
            while name in names:  # two files with the same name from different folders
                name, n = f"{path.stem} ({n}){path.suffix}", n + 1
            names.add(name)
            z.write(path, name)
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None or len(z.namelist()) != len(found):
            raise RuntimeError("The zip of imported files didn't check out, so the originals were left in place.")
    for path in found.values():
        script = f'tell application "Finder" to delete POSIX file {spreadsheet._as(path)}'
        subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=60)
    return len(found), list(dict.fromkeys(missing)), archive


# ---------------------------------------------------------------------------- settings

def spreadsheet_view():
    """The same tabs the Numbers file gets, built from the app's data as it is right now."""
    sheets = spreadsheet.build_model(DATA)
    for sh in sheets:
        sh["charts"] = [{**c, **spreadsheet.chart_series(sh, c)} for c in sh["charts"]]
    return {"sheets": sheets, "has_numbers": NUMBERS_FILE.exists()}


def settings(_=None):
    d = DATA
    counts = {}
    for t in d["transactions"]:
        counts[t["account_id"]] = counts.get(t["account_id"], 0) + 1
    used = {}
    for t in d["transactions"]:
        used[t["category"]] = used.get(t["category"], 0) + 1
    cats = [dict(c, used=used.get(c["name"], 0),
                 removed_label=ledger.month_label(c["removed_from"]) if c.get("removed_from") else None)
            for c in d["categories"]]
    accounts = [dict(a, group=household.group_of(d, a), owner_label=household.owner_label(d, a)) for a in d["accounts"]]
    return {"accounts": accounts, "people": d["people"], "rules": d["rules"], "categories": cats,
            "txn_counts": counts, "types": ACCOUNT_TYPES, "groups": household.groups(d), "options": category_options(),
            "formats": d["formats"], "built_in": parsers.BUILT_IN, "start_month": store.start_date(d).strftime("%Y-%m"),
            "setup_done": d["setup_done"], "month_choices": month_choices()}


def month_choices():
    """Months a household can start tracking from: the last two years through this month."""
    today = dt.date.today()
    key = f"{today.year}-{today.month:02d}"
    out = []
    for _ in range(25):
        out.append({"key": key, "label": _long_label(key)})
        key = ledger.prev_month(key)
    return out


def category_change(p):
    """Add a category, remove one from this month on, or restore a removed one."""
    if p["action"] == "add":
        store.add_category(DATA, p["name"])
    elif p["action"] == "remove":
        store.remove_category(DATA, p["name"])
    elif p["action"] == "restore":
        next(c for c in DATA["categories"] if c["name"] == p["name"])["removed_from"] = None
    store.save(DATA)
    return settings()


def save_account(p):
    a = p["account"]
    a["cards"] = [{"last4": c["last4"].strip()[-4:], "nickname": c.get("nickname", "").strip()}
                  for c in a.get("cards", []) if c.get("last4", "").strip()]
    a["owners"] = [i for i in a.get("owners", []) if household.person(DATA, i)]
    if not a["owners"]:
        raise ValueError("Pick who owns the account: one person, or two or more for a joint account.")
    existing = store.account(DATA, a.get("id"))
    if existing:
        existing.update({k: a[k] for k in ("bank", "name", "owners", "type", "cards", "status", "import_csv")})
    else:
        a["id"] = uuid.uuid4().hex[:10]
        a.setdefault("csv_ids", [])
        a.setdefault("status", "Open")
        DATA["accounts"].append(a)
    store.save(DATA)
    return settings()


def reorder_accounts(p):
    """Puts one section's accounts (a group or a bank, dragged in Settings) in the given order, keeping
    them in the same overall positions so other sections don't move."""
    accts = DATA["accounts"]
    slots = sorted(n for n, a in enumerate(accts) if a["id"] in p["ids"])
    moved = [store.account(DATA, i) for i in p["ids"]]
    if len(slots) == len(moved) and all(moved):
        for slot, a in zip(slots, moved):
            accts[slot] = a
        store.save(DATA)
    return settings()


def delete_account(p):
    DATA["accounts"] = [a for a in DATA["accounts"] if a["id"] != p["id"]]
    DATA["transactions"] = [t for t in DATA["transactions"] if t["account_id"] != p["id"]]
    for m in DATA["months"].values():
        m.get("balances", {}).pop(p["id"], None)
        if p["id"] in m.get("no_activity", []):
            m["no_activity"].remove(p["id"])
    store.save(DATA)
    return settings()


def save_person(p):
    """Add, edit (name and employers), or remove a person."""
    if p["action"] == "add":
        household.add_person(DATA, p["name"], p.get("employers", []))
    elif p["action"] == "edit":
        household.update_person(DATA, p["id"], p["name"], p.get("employers", []))
    elif p["action"] == "delete":
        household.remove_person(DATA, p["id"])
    # Re-check deposits that aren't confirmed yet, in case a new employer name now matches them.
    incomes = household.incomes(DATA)
    for t in DATA["transactions"]:
        if t["review"] == "money_in":
            person = classify.employer_person(t, incomes)
            if person:
                t.update(category=household.income_label(person), review="", locked=True, auto=True)
    store.save(DATA)
    return settings()


def setup(p):
    """The first-run screen: pick the start month, then finish (the home screen takes over)."""
    if p["action"] == "start_month":
        DATA["start_month"] = p["month"]
    elif p["action"] == "finish":
        if not DATA["people"]:
            raise ValueError("Add at least one person first.")
        DATA["start_month"] = DATA["start_month"] or store.start_date(DATA).strftime("%Y-%m")
        DATA["setup_done"] = True
    store.save(DATA)
    return settings()


FORMAT_FIELDS = ("date", "description", "amount", "debit", "credit", "category", "card")


def save_format(p):
    """Saves a custom bank format (which column holds what), or deletes one."""
    if p.get("delete"):
        DATA["formats"] = [f for f in DATA["formats"] if f["id"] != p["id"]]
        store.save(DATA)
        return settings()
    f = p["format"]
    name = " ".join(f.get("name", "").split())
    if not name:
        raise ValueError("Give the format a name, like the bank's.")
    if not f.get("date") or not f.get("description"):
        raise ValueError("Pick the date and description columns.")
    if not f.get("amount") and not (f.get("debit") or f.get("credit")):
        raise ValueError("Pick the amount column, or the money out and money in columns.")
    fmt = {"id": f.get("id") or uuid.uuid4().hex[:8], "name": name, "headers": [h.strip() for h in f["headers"]],
           "money_out": "positive" if f.get("money_out") == "positive" else "negative"}
    fmt.update({k: f.get(k) or "" for k in FORMAT_FIELDS})
    if fmt["amount"]:
        fmt["debit"] = fmt["credit"] = ""
    DATA["formats"] = [x for x in DATA["formats"] if x["id"] != fmt["id"]] + [fmt]
    store.save(DATA)
    return {"ok": True, "format": fmt}


def save_rule(p):
    if p.get("delete"):
        del DATA["rules"][int(p["index"])]
    else:
        r = {"pattern": p["pattern"].strip().upper(), "kind": p.get("kind", "merchant"), "category": p["category"]}
        if p.get("index") is None:
            DATA["rules"].append(r)
        else:
            DATA["rules"][int(p["index"])] = r
    store.save(DATA)
    return settings()


def heartbeat(_=None):
    global last_heartbeat
    last_heartbeat = time.time()
    return {"ok": True}


GET = {"/api/state": lambda q: state(q.get("month", [_today_month()])[0]),
       "/api/transactions": lambda q: transactions(q.get("month", [_today_month()])[0]),
       "/api/settings": settings, "/api/spreadsheet": lambda q: spreadsheet_view(), "/api/ping": lambda q: {"app": "household-budgeter"}}
POST = {"/api/import": do_import, "/api/import_delete": delete_import, "/api/import_statement": import_statement, "/api/import_folder": import_folder, "/api/import_path": import_with_path,
        "/api/no_activity": set_no_activity, "/api/balance": set_balance, "/api/fill_balances": fill_balances, "/api/adjustment": adjustment,
        "/api/category": set_category, "/api/confirm": confirm, "/api/save": save_numbers,
        "/api/account": save_account, "/api/account_delete": delete_account, "/api/account_order": reorder_accounts, "/api/person": save_person,
        "/api/setup": setup, "/api/format": save_format,
        "/api/rule": save_rule, "/api/category_change": category_change, "/api/heartbeat": heartbeat}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in GET:
            return self._run(GET[u.path], parse_qs(u.query))
        name = "index.html" if u.path in ("/", "/index.html") else u.path.lstrip("/")
        f = (STATIC / name).resolve()
        if STATIC.resolve() in f.parents and f.is_file():
            ctype = {"html": "text/html", "js": "text/javascript", "css": "text/css"}.get(f.suffix[1:], "text/plain")
            return self._send(200, f.read_bytes(), ctype + "; charset=utf-8")
        self._send(404, {"error": "Not found"})

    def do_POST(self):
        u = urlparse(self.path)
        # Only accept requests from the app's own page.
        origin = self.headers.get("Origin", "")
        if origin and origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return self._send(403, {"error": "Forbidden"})
        if u.path not in POST:
            return self._send(404, {"error": "Not found"})
        n = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(n) or b"{}")
        self._run(POST[u.path], payload)

    def _run(self, fn, arg):
        try:
            with LOCK:
                result = fn(arg)
            heartbeat()
            self._send(200, result)
        except Exception as e:  # show the problem on screen rather than failing silently
            traceback.print_exc()
            self._send(500, {"error": str(e) or e.__class__.__name__})


def serve(open_browser=True, idle_minutes=20):
    global DATA
    DATA = store.load()
    if store.recheck_unconfirmed(DATA):
        store.save(DATA)
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)

    def watchdog():
        # Quit on our own once the page has been closed for a while.
        while True:
            time.sleep(30)
            if time.time() - last_heartbeat > idle_minutes * 60:
                httpd.shutdown()
                return
    threading.Thread(target=watchdog, daemon=True).start()
    if open_browser:
        subprocess.run(["open", f"http://127.0.0.1:{PORT}/"])
    httpd.serve_forever()

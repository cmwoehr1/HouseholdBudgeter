"""Read each bank's CSV into a common list of rows.

Every row comes back with a signed amount from the household's point of view:
negative = money out (a purchase, a bill), positive = money in (a paycheck, a refund, a card payment).
"""
import csv
import datetime as dt
import io
import re


class ParsedFile:
    def __init__(self, fmt, label):
        self.fmt = fmt              # "capital_one", "usaa", "nwfcu", "apple", "venmo", "capital_one_bank", "custom"
        self.label = label          # plain-language name of the format
        self.ids = []               # card numbers / account numbers / Venmo handle found in the file
        self.rows = []
        self.skipped_pending = 0
        # USAA files don't say whether they are a card or a bank account, so the sign is fixed later.
        self.sign_depends_on_account = False
        self.format_id = None       # a custom format's id
        self.by_card = False        # rows carry a card number that tells accounts apart


class UnknownFormat(ValueError):
    """A CSV no format matches. Carries its column names and a few rows, so a format can be set up for it."""

    def __init__(self, headers, samples):
        super().__init__("This doesn't look like a CSV from any bank the app knows.")
        self.headers, self.samples = headers, samples


def parse_amount(s):
    s = (s or "").strip().replace("−", "-")
    if not s:
        return None
    neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = re.sub(r"[^0-9.]", "", s)
    if not s:
        return None
    v = float(s)
    return -v if neg else v


def parse_date(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d", "%b %d, %Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).date()
        except ValueError:
            pass
    return None


def _row(date, description, amount, merchant="", bank_category="", card="", ext_id="", **extra):
    r = {"date": date, "description": " ".join((description or "").split()), "amount": round(amount, 2),
         "merchant": merchant, "bank_category": bank_category, "card": card, "ext_id": ext_id}
    r.update(extra)
    return r


def _dicts(rows, header_index):
    header = [h.strip() for h in rows[header_index]]
    for raw in rows[header_index + 1:]:
        if any(c.strip() for c in raw):
            yield {h: (raw[i].strip() if i < len(raw) else "") for i, h in enumerate(header)}


# The banks the app reads out of the box, for the Settings screen. Any other bank's CSV can be set up as a
# custom format: you say which column holds what, once.
BUILT_IN = ["Capital One cards (incl. Discover from Capital One)", "Capital One checking and savings", "USAA",
            "NWFCU", "Apple Card", "Venmo statements"]


def _norm(cells):
    return [c.strip().lower() for c in cells]


def parse(text, formats=()):
    """Returns a ParsedFile, or raises ValueError with a plain-language reason (UnknownFormat when no format
    matches). formats: custom formats set up in the app, tried after the built-in ones."""
    text = text.lstrip("﻿")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise ValueError("The file is empty.")
    if rows[0] and rows[0][0].strip().startswith("Account Statement"):
        return _venmo(rows)
    # Some exports put a title line or two above the column names (Apple Card did from October 2026),
    # so the column names are looked for in the first few rows.
    for h, row in enumerate(rows[:5]):
        first = [c.strip() for c in row]
        if first[:3] == ["Transaction Date", "Posted Date", "Card No."]:
            return _capital_one(rows[h:])
        if first[:5] == ["Date", "Description", "Original Description", "Category", "Amount"]:
            return _usaa(rows[h:])
        if first and first[0] == "Transaction ID" and "Posting Date" in first:
            return _nwfcu(rows[h:])
        if first[:4] == ["Transaction Date", "Clearing Date", "Description", "Merchant"]:
            return _apple(rows[h:])
        if "Transaction Description" in first and "Transaction Amount" in first:
            return _capital_one_bank(rows[h:])
        for f in formats:
            if _norm(row)[:len(f["headers"])] == _norm(f["headers"]) and f["headers"]:
                return _custom(rows[h:], f)
    # The column names are the first row with at least three filled-in cells.
    h = next((i for i, r in enumerate(rows[:5]) if sum(1 for c in r if c.strip()) >= 3), 0)
    headers = [c.strip() for c in rows[h]]
    samples = [r for r in rows[h + 1:] if any(c.strip() for c in r)][:3]
    raise UnknownFormat(headers, samples)


def _custom(rows, f):
    """A format set up in the app. f names the columns: date, description, and either one amount column
    (money_out "negative" or "positive", as the bank shows money going out) or separate out/in columns;
    optionally the bank's category and a card number."""
    pf = ParsedFile("custom", f["name"])
    pf.format_id = f["id"]
    pf.by_card = bool(f.get("card"))
    for d in _dicts(rows, 0):
        col = lambda key: d.get(f[key], "") if f.get(key) else ""  # noqa: E731
        date = parse_date(col("date"))
        if f.get("amount"):
            amount = parse_amount(col("amount"))
            if amount is not None and f.get("money_out") == "positive":
                amount = -amount
        else:
            out, in_ = parse_amount(col("debit")), parse_amount(col("credit"))
            amount = None if out is None and in_ is None else -abs(out or 0) + abs(in_ or 0)
        if not date or amount is None:
            continue
        card = re.sub(r"\D", "", col("card"))[-4:]
        if card and card not in pf.ids:
            pf.ids.append(card)
        pf.rows.append(_row(date, col("description"), amount, bank_category=col("category"), card=card))
    return pf


def _capital_one(rows):
    pf = ParsedFile("capital_one", "Capital One card")
    pf.by_card = True
    for d in _dicts(rows, 0):
        date = parse_date(d["Transaction Date"])
        debit, credit = parse_amount(d.get("Debit")), parse_amount(d.get("Credit"))
        if not date or (debit is None and credit is None):
            continue
        amount = -(debit or 0) + (credit or 0)
        card = d.get("Card No.", "").strip()[-4:]
        if card and card not in pf.ids:
            pf.ids.append(card)
        pf.rows.append(_row(date, d["Description"], amount, bank_category=d.get("Category", ""), card=card,
                            is_payment_category=d.get("Category", "") == "Payment/Credit"))
    return pf


def _usaa(rows):
    pf = ParsedFile("usaa", "USAA")
    pf.sign_depends_on_account = True
    for d in _dicts(rows, 0):
        if d.get("Status", "").lower() == "pending":
            pf.skipped_pending += 1
            continue
        date, amount = parse_date(d["Date"]), parse_amount(d["Amount"])
        if not date or amount is None:
            continue
        pf.rows.append(_row(date, d["Description"], amount, bank_category=d.get("Category", ""),
                            match_text=d.get("Original Description", "")))
    return pf


def _nwfcu(rows):
    pf = ParsedFile("nwfcu", "NWFCU")
    for d in _dicts(rows, 0):
        if d.get("Posting Status", "Posted").lower() == "pending":
            pf.skipped_pending += 1
            continue
        date, amount = parse_date(d["Posting Date"]), parse_amount(d["Amount"])
        if not date or amount is None:
            continue
        parts = d["Transaction ID"].split()
        if len(parts) > 1 and parts[1] not in pf.ids:
            pf.ids.append(parts[1])
        pf.rows.append(_row(date, d["Description"], amount, bank_category=d.get("Transaction Category", ""),
                            ext_id=d["Transaction ID"], csv_id=parts[1] if len(parts) > 1 else "",
                            match_text=d.get("Extended Description", "")))
    return pf


def _apple(rows):
    pf = ParsedFile("apple", "Apple Card")
    for d in _dicts(rows, 0):
        date, amount = parse_date(d["Transaction Date"]), parse_amount(d["Amount (USD)"])
        if not date or amount is None:
            continue
        kind = d.get("Type", "")
        pf.rows.append(_row(date, d["Description"], -amount, merchant=d.get("Merchant", "").upper(),
                            bank_category=d.get("Category", ""), apple_type=kind,
                            is_payment_category=kind.lower() == "payment"))
    return pf


def _capital_one_bank(rows):
    # Capital One checking/savings layout. No sample yet, so this follows Capital One's usual export.
    pf = ParsedFile("capital_one_bank", "Capital One checking/savings")
    for d in _dicts(rows, 0):
        date, amount = parse_date(d.get("Transaction Date")), parse_amount(d.get("Transaction Amount"))
        if not date or amount is None:
            continue
        if d.get("Transaction Type", "").lower() == "debit":
            amount = -abs(amount)
        acct = d.get("Account Number", "")[-4:]
        if acct and acct not in pf.ids:
            pf.ids.append(acct)
        pf.rows.append(_row(date, d["Transaction Description"], amount, csv_id=acct))
    return pf


def _venmo(rows):
    pf = ParsedFile("venmo", "Venmo")
    m = re.search(r"\((@[^)]+)\)", rows[0][0])
    if m:
        pf.ids.append(m.group(1).strip().upper())
    header_i = next((i for i, r in enumerate(rows) if "ID" in r and "Datetime" in r), None)
    if header_i is None:
        raise ValueError("Couldn't find the transaction list in this Venmo file.")
    body = []
    for raw in rows[header_i + 1:]:
        if raw and raw[0].strip().startswith("Cryptocurrency summary"):
            break
        body.append(raw)
    header = [h.strip() for h in rows[header_i]]
    entries = [{h: (r[i].strip() if i < len(r) else "") for i, h in enumerate(header)} for r in body]
    entries = [e for e in entries if e.get("ID") and e.get("Datetime")]
    # The account owner is the name that appears in nearly every row.
    names = {}
    for e in entries:
        for n in (e.get("From"), e.get("To")):
            if n:
                names[n] = names.get(n, 0) + 1
    owner = max(names, key=names.get) if names else ""
    for e in entries:
        if e.get("Status") and e["Status"].lower() not in ("complete", "completed", "issued"):
            pf.skipped_pending += 1
            continue
        date, amount = parse_date(e["Datetime"]), parse_amount(e.get("Amount (total)"))
        if not date or amount is None:
            continue
        other = e["To"] if e.get("From") == owner else e.get("From", "")
        other = other or e.get("To") or e.get("From") or ""
        kind = e.get("Type", "")
        note = e.get("Note", "")
        if kind.lower().endswith("transfer"):
            desc = f"Venmo {kind.lower()} to {e.get('Destination') or 'bank'}"
        else:
            desc = f"{other} · {note}" if note else other
        pf.rows.append(_row(date, desc, amount, merchant=other.upper(), ext_id=e["ID"], venmo_type=kind,
                            funding=e.get("Funding Source", ""), destination=e.get("Destination", "")))
    return pf


# ---------------------------------------------------------------------------- bank statement PDFs

_MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
                                       "Dec"], 1)}


def parse_statement(text):
    """Reads a Capital One 360 statement's Account Summary: the period and each account's ending balance.
    Returns {"bank", "period_end" (date), "accounts": [{"name", "last4", "balance"}]}, or raises ValueError."""
    if "capitalone.com" not in text or "Account Summary" not in text:
        raise ValueError("This PDF isn't a Capital One bank statement, the only statement the app reads so far.")
    m = re.search(r"STATEMENT PERIOD\s+([A-Z][a-z]{2}) (\d{1,2}) - ([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", text)
    if not m:
        raise ValueError("Couldn't find the statement period in this PDF.")
    end_month, end_day, year = _MONTHS[m.group(3)], int(m.group(4)), int(m.group(5))
    period_end = dt.date(year, end_month, end_day)
    summary = text.split("Account Summary", 1)[1].split("All Accounts", 1)[0]
    accounts = []
    for line in summary.splitlines():
        a = re.match(r"\s*(.+?)\.\.\.(\d{4}) \$([\d,]+\.\d\d) \$([\d,]+\.\d\d)\s*$", line)
        if a:
            accounts.append({"name": a.group(1).strip(), "last4": a.group(2),
                             "balance": float(a.group(4).replace(",", ""))})
    if not accounts:
        raise ValueError("Couldn't find the account balances in this statement.")
    return {"bank": "Capital One", "period_end": period_end, "accounts": accounts}

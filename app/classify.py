"""Decide what each transaction is: spending in a category, income, or a transfer.

A transaction's `category` is one of:
  - a spending category (money out = spent; money in = a refund or reimbursement that subtracts from it)
  - "Income: <person>" (their paychecks) or "Income: Joint" (other outside money in)
  - "Transfer" (never counted)
`review` is "new_merchant" or "money_in" while it waits in the Needs review list, else "".
"""
import re

from config import (BANK_CATEGORY_GUESS, CARD_PAYMENT_BANK_CATEGORIES, CARD_PAYMENT_PATTERNS, INTEREST_PATTERNS,
                    TRANSFER, TRANSFER_PATTERNS)
from household import JOINT_INCOME, income_label, is_income

_PREFIXES = re.compile(r"^(TST\*|SQ \*|SQ\*|SPO\*|PP\*|WL \*|FS \*|SP |INKD GRATUITY |INKD |RCH\* |DD \*|POS |DEBIT )")


def merchant_key(description):
    """A short, stable name for a merchant, e.g. 'HARRIS TEETER #123 ARLINGTON' -> 'HARRIS TEETER'."""
    s = " ".join(description.upper().split())
    s = _PREFIXES.sub("", s)
    out = []
    for i, tok in enumerate(s.split(" ")):
        masked_account = re.fullmatch(r"\*+\d{2,}", tok)
        if not masked_account and "*" in tok.strip("*"):
            tok = tok.split("*")[0]  # SPOTIFY*P473F619A5 -> SPOTIFY
            if tok:
                out.append(tok)
            break
        if i > 0 and not masked_account and (re.search(r"\d", tok) or tok.startswith("#")):
            break
        out.append(tok)
        if masked_account or len(out) == 4:
            break
    return " ".join(out).strip(" -*,.") or s[:30]


def match_text(t):
    return " ".join((t["description"] + " " + t.get("match_text", "")).upper().split())


def employer_person(t, incomes):
    text = match_text(t)
    for person, employers in incomes.items():
        if any(e.strip() and e.strip().upper() in text for e in employers):
            return person
    return None


def find_rule(t, rules):
    if t.get("source") == "venmo":
        name = t["merchant"].upper()
        for r in rules:
            if r["pattern"].upper() == name:
                return r
        return None
    text = match_text(t) + " " + t["merchant"].upper()
    best = None
    for r in rules:
        if r.get("kind") == "person":
            continue
        if r["pattern"].upper() in text and (best is None or len(r["pattern"]) > len(best["pattern"])):
            best = r
    return best


def _any(patterns, text):
    return any(re.search(p, text) for p in patterns)


def bank_guess(bank_category):
    b = (bank_category or "").lower()
    for needle, cat in BANK_CATEGORY_GUESS:
        if needle in b:
            return cat
    return "Other"


def classify(t, account_type, incomes, rules, own_banks=()):
    """Fills in t['category'], t['auto'], t['review'], t['locked'] for a freshly imported transaction.
    incomes: {person: employer keywords}.
    own_banks: the banks of your accounts (upper case), used to spot moves between your own accounts."""
    t.update(auto=True, review="", locked=False)
    text = match_text(t)
    money_in = t["amount"] > 0
    is_card = account_type == "Credit card"
    venmo = t.get("source") == "venmo"

    if money_in and not is_card:
        person = employer_person(t, incomes)
        if person:  # paychecks and bonuses are always that person's income
            t.update(category=income_label(person), locked=True)
            return t

    rule = find_rule(t, rules)
    if rule and not (money_in and not is_card):
        t["category"] = rule["category"]
        return t

    if venmo:
        if t.get("venmo_type", "").lower().endswith("transfer"):
            t["category"] = TRANSFER
            return t
    elif is_card:
        # Apple Card's Type column says "Payment" only for payments; Capital One's "Payment/Credit" also covers
        # refunds, so there the description has to look like a payment too.
        apple_payment = t.get("source") == "apple" and t.get("is_payment_category")
        if money_in and (apple_payment or t.get("is_payment_category") and _any(CARD_PAYMENT_PATTERNS, text)
                         or _any(TRANSFER_PATTERNS, text)):
            t["category"] = TRANSFER
            return t
        if not money_in and "VENMO" in text:  # a card charge that funds a Venmo payment
            t["category"] = TRANSFER
            return t
    else:
        bank_label = (t.get("bank_category") or "").lower()
        paying_a_card = not money_in and bank_label in CARD_PAYMENT_BANK_CATEGORIES
        # The bank calls it a transfer and it names one of your own banks ("CAPITAL ONE TRANSFER", USAA) or an
        # account by its masked number ("Ext Xfer To *******4321", NWFCU): money moving between accounts.
        # The bank's label alone isn't trusted (a vendor or a Zelle to a person can carry it too).
        own_move = bank_label in ("transfer", "transfers") and (
            any(b and b in text for b in own_banks) or re.search(r"\*{3,}\d{3,}", text))
        if paying_a_card or own_move or _any(TRANSFER_PATTERNS, text):
            t["category"] = TRANSFER
            return t
        if money_in and _any(INTEREST_PATTERNS, text):
            t["category"] = TRANSFER  # interest is never income; it shows up only in balances
            return t

    if money_in and not is_card:
        # Outside money in: Joint income unless it is marked as a reimbursement.
        t.update(category=JOINT_INCOME, review="money_in", auto=False)
        return t
    if money_in and is_card and rule:  # a refund from a known merchant
        t["category"] = rule["category"]
        return t
    t.update(category=bank_guess(t.get("bank_category")), review="new_merchant", auto=False)
    return t


def counted_amount(t):
    """(kind, category, signed amount) for the totals, or None for a transfer."""
    c = t["category"]
    if c == TRANSFER:
        return None
    if is_income(c):
        return ("income", c, t["amount"])
    return ("spend", c, -t["amount"])  # any spending category: money out adds; refunds subtract

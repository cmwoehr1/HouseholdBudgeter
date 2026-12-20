"""Fixed settings: folders, categories, colors, and the patterns that spot transfers and card payments."""
import os
from pathlib import Path

APP_NAME = "Household Budgeter"

# Your data lives outside the app's code, in Documents/Household Budgeter, so it can never end up in git.
# BUDGET_HOME points the app at another folder, which the tests use.
BASE = Path(os.environ.get("BUDGET_HOME") or Path.home() / "Documents" / APP_NAME)
IMPORT_DIR = BASE / "Import"
DATA_DIR = BASE / "App Data"
DATA_FILE = DATA_DIR / "budget_data.json"
BACKUP_FILE = DATA_DIR / "budget_data (backup).json"
XLSX_FILE = DATA_DIR / "Household Budget.xlsx"
NUMBERS_FILE = BASE / "Household Budget.numbers"
ARCHIVE_DIR = BASE / "Imported Files"  # a zip of each save's imported CSVs

PORT = int(os.environ.get("BUDGET_PORT", 8766))  # tests use another port

CATEGORIES = [
    "Housing & Utilities", "Gas & Auto", "Groceries", "Restaurants", "Retail / Shopping",
    "Subscriptions", "Travel", "Health", "Pets", "Other",
]
JOINT = "Joint"  # accounts with two or more owners, and outside money in that isn't anyone's paycheck
TRANSFER = "Transfer"

ACCOUNT_TYPES = ["Credit card", "Checking", "Payment app", "Savings", "CD", "Investment"]
CSV_TYPES = {"Credit card", "Checking", "Payment app"}
BALANCE_TYPES = {"Savings", "CD", "Investment"}  # count as savings
# Accounts with a monthly balance box. Total money is the sum of all of these.
TOTAL_TYPES = BALANCE_TYPES | {"Checking", "Payment app"}

# Pastels. Meaning-colors are used only on the Overall tabs.
GREEN, GREEN_LIGHT = "D9EAD3", "EAF4E6"
YELLOW, YELLOW_LIGHT = "FFF2CC", "FFF8E1"
RED = "F4CCCC"
BLUE, BLUE_LIGHT = "D6E6F5", "EAF2FA"
WARM_GRAY = "EEEBE6"
CATEGORY_COLORS = ["A8C8E8", "F4B9A6", "B5D8A8", "F7D88C", "C9B6E4", "9FD6D2", "F2B5C9", "D4C4A8", "E3B07A", "C8C8C8"]
# The starting categories above; the real list lives in the app's data and is edited in Settings.
FALLBACK_CATEGORY = "Other"  # can't be removed
EXTRA_CATEGORY_COLORS = ["8FB8DE", "E8A08A", "9CCB8F", "E9C46A", "B39DDB", "7CC4BE", "E89AB5", "BFAE8F", "D99A6C",
                         "A3B5C9", "C5D88A", "E0B0D5"]  # for categories added later
# A soft color per person (light, deeper on totals), in the order people were added; Joint has its own.
PERSON_COLORS = [("FBE3EA", "F4C6D4"), ("E3EEF9", "C6DCF2"), ("E6F4E1", "CBE7C1"), ("FDF0D9", "F8DDAE"),
                 ("F9E5DC", "F1C8B6"), ("E2F3F2", "BFE3E0")]
JOINT_COLORS = ("EEE7F7", "D9CCEE")

# Descriptions that mean money moving between your own accounts (never counted).
# Checked against the upper-cased description of checking, savings, and card rows.
TRANSFER_PATTERNS = [
    r"CRCARDPMT", r"CREDIT CARD PAYMENT", r"CAPITAL ONE (AUTOPAY|ONLINE|MOBILE) (PYMT|PMT)", r"PAYMENT TO CAPITAL ONE",
    r"APPLECARD GSBANK", r"DISCOVER E-PAYMENT", r"DIRECTPAY FULL BALANCE", r"AUTOMATIC PAYMENT - THANK YOU",
    r"USAA FUNDS TRANSFER", r"ACH XFER", r"^XFER (FROM|TO) ", r"OVERDRAFT PROTECTION",
    r"NATL FIN SVC", r"FIDELITY", r"SCHWAB", r"VANGUARD", r"VENMO",  # brokerages = investing, not spending
]
# The bank's own label is trusted for card payments only (its "Transfer" label is not reliable).
CARD_PAYMENT_BANK_CATEGORIES = {"credit card payment", "credit card payments"}
CARD_PAYMENT_PATTERNS = [r"PYMT", r"PAYMENT", r"DIRECTPAY", r"AUTOPAY"]
INTEREST_PATTERNS = [r"INTEREST PAID", r"CREDIT DIVIDENDS", r"^DIVIDEND"]

# The bank's own category is only a first guess for a new merchant.
BANK_CATEGORY_GUESS = [
    ("restaurant", "Restaurants"), ("dining", "Restaurants"), ("food & drink", "Restaurants"),
    ("grocer", "Groceries"), ("supermarket", "Groceries"),
    ("gas", "Gas & Auto"), ("automotive", "Gas & Auto"), ("transportation", "Gas & Auto"), ("auto", "Gas & Auto"),
    ("car-rental", "Travel"), ("airfare", "Travel"), ("lodging", "Travel"), ("travel", "Travel"), ("hotel", "Travel"),
    ("utilit", "Housing & Utilities"), ("rent", "Housing & Utilities"), ("phone", "Housing & Utilities"),
    ("internet", "Housing & Utilities"), ("mortgage", "Housing & Utilities"),
    ("health", "Health"), ("medical", "Health"), ("pharmac", "Health"), ("doctor", "Health"),
    ("subscription", "Subscriptions"), ("streaming", "Subscriptions"),
    ("merchandise", "Retail / Shopping"), ("shopping", "Retail / Shopping"), ("pet", "Pets"),
]

# A starter rule; the app learns the rest as you review. "person" rules match a Venmo name exactly.
DEFAULT_RULES = [
    {"pattern": "TARGET", "kind": "merchant", "category": "Retail / Shopping"},
]

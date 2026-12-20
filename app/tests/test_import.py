"""Checks the CSV readers, counting rules, and household setup. Run:  python3 -m unittest discover app/tests

Every file here is made up: a household of Alex and Sam, with small CSVs in each bank's exact layout.
"""
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["BUDGET_HOME"] = tempfile.mkdtemp()
APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "vendor"))  # the app's own copy of openpyxl
sys.path.insert(0, str(APP))

import household  # noqa: E402
import ledger  # noqa: E402
import store  # noqa: E402

CAPITAL_ONE = """Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit
2026-09-03,2026-09-04,1111,HARRIS TEETER #0123,Merchandise,84.12,
2026-09-05,2026-09-06,2222,BLUE BOTTLE COFFEE,Dining,6.50,
2026-09-10,2026-09-10,1111,CAPITAL ONE AUTOPAY PYMT,Payment/Credit,,1200.00
2026-09-12,2026-09-13,2222,AMAZON MKTPLACE PMTS,Merchandise,,25.99
2026-08-31,2026-09-01,1111,EARLY THING,Merchandise,10.00,
"""
USAA = """Date,Description,Original Description,Category,Amount,Status
2026-09-01,ACME CORP PAYROLL,ACME CORP PAYROLL,Paycheck,3500.00,Posted
2026-09-02,VENMO *Pat Landlord,VENMO *Pat Landlord,Transfer,-1800.00,Posted
2026-09-03,USAA FUNDS TRANSFER CR,USAA FUNDS TRANSFER CR,Transfer,500.00,Posted
2026-09-04,Gift Registry,Gift Registry,Income,250.00,Posted
2026-09-05,Party Caterers,Party Caterers,Transfer,-860.52,Posted
2026-09-06,CAPITAL ONE CRCARDPMT,CAPITAL ONE ONLINE PMT,Credit Card Payment,-1200.00,Posted
2026-09-07,USAA P&C AUTOPAY,USAA P&C AUTOPAY,Insurance,-150.00,Posted
2026-09-08,INTEREST PAID,INTEREST PAID,Interest,0.42,Posted
2026-09-09,NATL FIN SVC LLC EFT,NATL FIN SVC LLC EFT,Transfer,-1000.00,Posted
2026-09-14,Schwab Brokerage,SCHWAB BROKERAGE MONEYLINK,Transfer,-250.00,Posted
2026-09-12,Capital One,CAPITAL ONE      TRANSFER   RT00000EXAMPLE1,Transfer,10000.00,Posted
2026-09-13,Zelle Transfer to Jo Smith,Zelle: Jo Smith,Transfer,-100.00,Posted
2026-09-10,Capital One Credit Card,CAPITAL ONE      ONLINE PMT ***********B,Credit Card Payment,-10000.00,Posted
2026-09-11,Capital One,CAPITAL ONE      MOBILE PMT ***********5,Credit Card Payment,-5000.00,Posted
2026-09-30,SOMETHING PENDING,SOMETHING PENDING,Shopping,-5.00,Pending
"""
USAA_CARD = """Date,Description,Original Description,Category,Amount,Status
2026-09-03,TRADER JOE'S #555,TRADER JOE'S #555,Groceries,45.10,Posted
2026-09-04,AUTOMATIC PAYMENT - THANK YOU,AUTOMATIC PAYMENT - THANK YOU,Payment,-900.00,Posted
2026-09-05,TARGET 00012345,TARGET 00012345,Shopping,-20.00,Posted
"""
APPLE_WITH_TITLE = """Apple Card Transactions - September 2026\r
Transaction Date,Clearing Date,Description,Merchant,Category,Type,Amount (USD),Purchased By\r
09/30/2026,09/30/2026,INTEREST CHARGE,Interest Charge,Interest,Interest,18.40,Sam Example\r
09/30/2026,09/30/2026,ACH DEPOSIT INTERNET TRANSFER FROM ACCOUNT ENDING IN 0000,Ach Deposit,Payment,Payment,-1500.00,Sam Example\r
09/28/2026,09/28/2026,AMAZON.COM*AB12CD34E SEATTLE,Amazon,Shopping,Purchase,120.00,Sam Example\r
"""
NWFCU = ('"Transaction ID","Posting Date","Effective Date","Transaction Type","Posting Status","Amount","Check Number",'
         '"Reference Number","Description","Transaction Category","Type","Balance","Memo","Extended Description"\n'
         '"20260915 900001 400,000 820","9/15/2026","9/15/2026","Credit","Posted","2100.00000","","1",'
         '"GLOBEX INC PAYROLL","Income","","0","","Deposit"\n'
         '"20260930 900001 400,000 822","9/30/2026","9/30/2026","Debit","Posted","-4000.00000","","2",'
         '"Ext Xfer To *******4321","Transfers","","0","","Withdrawal"\n'
         '"20260930 900001 35,000 823","9/30/2026","9/30/2026","Debit","Posted","-350.00000","","3",'
         '"Zelle JO SMITH (555)555-0100","Transfers","","0","","NOW Withdrawal"\n')
VENMO = """Account Statement - (@Alex-Example) ,,,,,,,,,,,,,,,,,,,,,
Account Activity,,,,,,,,,,,,,,,,,,,,,
,ID,Datetime,Type,Status,Note,From,To,Amount (total),Amount (tip),Amount (tax),Amount (fee),Tax Rate,Tax Exempt,Funding Source,Destination,Beginning Balance,Ending Balance,Statement Period Venmo Fees,Terminal Location,Year to Date Venmo Fees,Disclaimer
,,,,,,,,,,,,,,,,$0.00,,,,,
,111,2026-09-02T10:00:00,Payment,Complete,Rent,Alex Example,Pat Landlord,- $1800.00,,0,,0,,Visa *3333,,,,,Venmo,,
,112,2026-09-10T10:00:00,Payment,Complete,Concert,Alex Example,Lee Friend,- $60.00,,0,,0,,,,,,,Venmo,,
,113,2026-09-12T10:00:00,Payment,Complete,Dinner back,Kim Friend,Alex Example,+ $40.00,,0,,0,,,Venmo balance,,,,Venmo,,
,114,2026-09-20T10:00:00,Standard Transfer,Issued,,,,- $300.00,,,,,,,Bank *0000,,,,Venmo,,
,,,,,,,,,,,,,,,,,$0.00,$0.00,,$0.00,"In case of errors
        or questions"
"""
STATEMENT = """capitalone.com 1-888-464-0727
October 2026 STATEMENT PERIOD
Oct 1 - Oct 31, 2026
Account Summary
ACCOUNT NAME Oct 1 Oct 31
360 Checking...4001 $0.00 $500.00
360 Performance Savings...4002 $15,000.00 $18,250.75
360 Performance Savings...4003 $0.00 $4,100.50
CD...4004 $10,000.00 $10,050.25
All Accounts $25,000.00 $32,901.50
"""
CHASE = """Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #
DEBIT,09/03/2026,WHOLE FOODS MARKET,-52.30,DEBIT_CARD,1000.00,
CREDIT,09/15/2026,GLOBEX INC DIRECT DEP,2100.00,ACH_CREDIT,3100.00,
DEBIT,09/20/2026,CITY WATER UTILITY,-41.00,ACH_DEBIT,3059.00,
"""


def by_desc(data, text):
    return next(t for t in data["transactions"] if text in t["description"])


def household_data():
    """Alex (works at Acme Corp) and Sam (works at Globex), with personal and joint accounts."""
    d = store.default_data()
    d["start_month"] = "2026-09"
    alex = household.add_person(d, "Alex", ["Acme Corp"])["id"]
    sam = household.add_person(d, "Sam", ["Globex"])["id"]

    def acct(id_, bank, name, owners, type_, cards=(), import_csv=False):
        d["accounts"].append({"id": id_, "bank": bank, "name": name, "owners": owners, "type": type_,
                              "cards": [{"last4": c, "nickname": ""} for c in cards], "status": "Open",
                              "import_csv": import_csv, "csv_ids": []})
    both = [alex, sam]
    acct("rewards", "Capital One", "Rewards Card", both, "Credit card", ["1111", "2222"])
    acct("joint-savings", "Capital One", "Joint Savings", both, "Savings")
    acct("joint-amex", "USAA", "Amex", both, "Credit card")
    acct("joint-checking", "USAA", "Joint Checking", both, "Checking", ["3333", "4444"])
    acct("alex-checking", "USAA", "Alex's Checking", [alex], "Checking")
    acct("alex-visa", "USAA", "Alex's Visa", [alex], "Credit card")
    acct("alex-savings", "Capital One", "Alex's Savings", [alex], "Savings")
    acct("alex-cd", "Capital One", "Alex's CD", [alex], "CD")
    acct("alex-venmo", "Venmo", "Alex's Venmo", [alex], "Payment app")
    acct("alex-brokerage", "Fidelity", "Alex's Brokerage", [alex], "Investment")
    acct("sam-checking", "NWFCU", "Sam's Checking", [sam], "Checking")
    acct("sam-apple", "Apple", "Apple Card", [sam], "Credit card")
    acct("sam-venmo", "Venmo", "Sam's Venmo", [sam], "Payment app")
    d["setup_done"] = True
    return d


class HouseholdTests(unittest.TestCase):
    def test_new_install_starts_empty(self):
        d = store.default_data()
        self.assertEqual((d["people"], d["accounts"], d["setup_done"]), ([], [], False))

    def test_groups_and_owners(self):
        d = household_data()
        self.assertEqual(household.groups(d), ["Alex", "Sam", "Joint"])
        self.assertEqual(household.earners(d), ["Alex", "Sam", "Joint"])
        self.assertEqual(household.group_of(d, store.account(d, "joint-checking")), "Joint")
        self.assertEqual(household.group_of(d, store.account(d, "sam-apple")), "Sam")
        self.assertEqual(household.owner_label(d, store.account(d, "rewards")), "Alex & Sam")
        solo = store.default_data()
        household.add_person(solo, "Robin")
        self.assertEqual(household.groups(solo), ["Robin"])  # no Joint section for a one-person household

    def test_names_must_be_unique_and_not_reserved(self):
        d = household_data()
        for bad in ("alex", "Joint", "", "A & B"):
            with self.assertRaises(ValueError):
                household.add_person(d, bad)

    def test_rename_keeps_past_income(self):
        d = household_data()
        store.import_csv(d, "bk.csv", USAA, account_id="joint-checking")
        alex = d["people"][0]
        household.update_person(d, alex["id"], "Alexandra", ["Acme Corp"])
        self.assertEqual(by_desc(d, "ACME")["category"], "Income: Alexandra")
        self.assertEqual(ledger.month_summary(d, "2026-09")["income"]["Alexandra"], 3500.0)

    def test_remove_person_only_when_nothing_depends_on_them(self):
        d = household_data()
        with self.assertRaises(ValueError):
            household.remove_person(d, d["people"][0]["id"])  # still owns accounts
        extra = household.add_person(d, "Guest")
        household.remove_person(d, extra["id"])
        self.assertEqual(household.names(d), ["Alex", "Sam"])


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.d = household_data()

    def test_capital_one_cards_and_old_dates(self):
        r = store.import_csv(self.d, "c1.csv", CAPITAL_ONE)
        self.assertEqual(r["accounts"], ["Rewards Card"])
        self.assertEqual(r["ignored_old"], 1)  # before the start month
        self.assertEqual(by_desc(self.d, "AUTOPAY")["category"], "Transfer")
        self.assertEqual(by_desc(self.d, "AMAZON")["amount"], 25.99)  # a refund
        self.assertEqual(by_desc(self.d, "BLUE BOTTLE")["category"], "Restaurants")  # bank's first guess
        self.assertEqual(by_desc(self.d, "BLUE BOTTLE")["card"], "2222")

    def test_unknown_card_asks(self):
        r = store.import_csv(self.d, "x.csv", CAPITAL_ONE.replace("2222", "9999"))
        self.assertEqual(r["status"], "needs_account")

    def test_usaa_checking(self):
        r = store.import_csv(self.d, "bk.csv", USAA)
        self.assertEqual(r["status"], "needs_account")
        r = store.import_csv(self.d, "bk.csv", USAA, account_id="joint-checking")
        self.assertEqual(r["skipped_pending"], 1)
        d = self.d
        self.assertEqual(by_desc(d, "ACME")["category"], "Income: Alex")
        self.assertEqual(by_desc(d, "VENMO")["category"], "Transfer")
        self.assertEqual(by_desc(d, "FUNDS TRANSFER")["category"], "Transfer")
        self.assertEqual(by_desc(d, "Gift Registry")["category"], "Income: Joint")
        self.assertEqual(by_desc(d, "Caterers")["review"], "new_merchant")  # the bank's Transfer label isn't trusted
        self.assertEqual(by_desc(d, "CRCARDPMT")["category"], "Transfer")
        self.assertEqual(by_desc(d, "INTEREST")["category"], "Transfer")
        self.assertEqual(by_desc(d, "NATL FIN")["category"], "Transfer")
        self.assertEqual(by_desc(d, "Schwab")["category"], "Transfer")  # investing isn't spending
        self.assertEqual(next(t for t in d["transactions"] if t["amount"] == 10000)["category"], "Transfer")  # own bank
        self.assertEqual(by_desc(d, "Zelle")["review"], "new_merchant")  # a person, still reviewed
        self.assertEqual(by_desc(d, "Capital One Credit Card")["category"], "Transfer")
        self.assertEqual(next(t for t in d["transactions"] if t["amount"] == -5000)["category"], "Transfer")

    def test_nwfcu_paycheck_and_move_to_own_account(self):
        r = store.import_csv(self.d, "n.csv", NWFCU, account_id="sam-checking")
        self.assertEqual(r["added"], 3)
        self.assertEqual(by_desc(self.d, "GLOBEX")["category"], "Income: Sam")
        self.assertEqual(by_desc(self.d, "4321")["category"], "Transfer")
        self.assertEqual(by_desc(self.d, "Zelle")["review"], "new_merchant")
        self.assertEqual(store.import_csv(self.d, "n.csv", NWFCU)["duplicates"], 3)  # account remembered

    def test_usaa_card_signs(self):
        store.import_csv(self.d, "bk.csv", USAA_CARD, account_id="joint-amex")
        self.assertEqual(by_desc(self.d, "TRADER")["amount"], -45.10)
        self.assertEqual(by_desc(self.d, "AUTOMATIC PAYMENT")["category"], "Transfer")
        target = by_desc(self.d, "TARGET")
        self.assertEqual((target["amount"], target["category"]), (20.0, "Retail / Shopping"))  # refund

    def test_venmo(self):
        self.assertEqual(store.import_csv(self.d, "v.csv", VENMO)["status"], "needs_account")
        store.import_csv(self.d, "v.csv", VENMO, account_id="alex-venmo")
        self.assertIn("@ALEX-EXAMPLE", store.account(self.d, "alex-venmo")["csv_ids"])
        d = self.d
        self.assertEqual(by_desc(d, "Dinner back")["review"], "money_in")
        self.assertEqual(by_desc(d, "transfer")["category"], "Transfer")
        self.assertEqual(store.import_csv(self.d, "v.csv", VENMO)["duplicates"], 4)  # handle remembered

    def test_dropped_on_a_column(self):
        r = store.import_csv(self.d, "v.csv", VENMO, group="Alex")  # Alex has one Venmo
        self.assertEqual((r["status"], r["accounts"]), ("imported", ["Alex's Venmo"]))
        r = store.import_csv(self.d, "bk.csv", USAA, group="Joint")
        self.assertEqual([o["id"] for o in r["options"]], ["joint-amex", "joint-checking"])
        self.assertEqual(r["options"][0]["label"], "Amex (Alex & Sam)")
        r = store.import_csv(self.d, "bk.csv", USAA, group="Alex")
        self.assertEqual([o["id"] for o in r["options"]], ["alex-checking", "alex-visa"])
        r = store.import_csv(self.d, "bk.csv", USAA, group="bank:USAA")
        self.assertEqual({o["id"] for o in r["options"]}, {"joint-amex", "joint-checking", "alex-checking", "alex-visa"})
        r = store.import_csv(self.d, "c1.csv", CAPITAL_ONE, group="Sam")  # recognized files go to their own account
        self.assertEqual(r["accounts"], ["Rewards Card"])

    def test_apple_title_line_and_payments(self):
        r = store.import_csv(self.d, "apple.csv", APPLE_WITH_TITLE)
        self.assertEqual((r["status"], r["added"]), ("imported", 3))
        self.assertEqual(by_desc(self.d, "ACH DEPOSIT")["category"], "Transfer")  # a payment, not a refund
        self.assertEqual(by_desc(self.d, "AMAZON")["amount"], -120.00)

    def test_file_is_for_the_month_on_screen(self):
        two_months = CAPITAL_ONE.replace("2026-09-12,2026-09-13", "2026-10-02,2026-10-03")
        r = store.import_csv(self.d, "c1.csv", two_months, only_month="2026-09")
        self.assertEqual((r["added"], r["other_month"]), (3, 1))
        self.assertEqual(store.import_csv(self.d, "c1.csv", CAPITAL_ONE, only_month="2026-11")["status"], "error")

    def test_delete_an_import(self):
        d = self.d
        store.import_csv(d, "amex.csv", USAA_CARD, account_id="joint-amex")
        store.import_csv(d, "wrong.csv", USAA_CARD, account_id="joint-checking")  # the same file, wrong account
        files = {f["file"]: f for f in store.list_imports(d, "2026-09")}
        self.assertEqual(store.delete_import(d, files["wrong.csv"]["key"]), 3)
        self.assertEqual({t["account_id"] for t in d["transactions"]}, {"joint-amex"})

    def test_venmo_handle_belongs_to_one_account(self):
        d = self.d
        store.import_csv(d, "v.csv", VENMO, account_id="sam-venmo")  # picked the wrong Venmo
        store.delete_import(d, store.list_imports(d)[0]["key"])
        self.assertNotIn("@ALEX-EXAMPLE", store.account(d, "sam-venmo")["csv_ids"])  # forgotten with the import
        store.import_csv(d, "v.csv", VENMO, account_id="sam-venmo")
        store.import_csv(d, "v.csv", VENMO, account_id="alex-venmo")  # fixing it moves the handle
        self.assertNotIn("@ALEX-EXAMPLE", store.account(d, "sam-venmo")["csv_ids"])
        self.assertIn("@ALEX-EXAMPLE", store.account(d, "alex-venmo")["csv_ids"])


class CustomFormatTests(unittest.TestCase):
    def setUp(self):
        self.d = household_data()

    def test_unknown_bank_then_set_up(self):
        import server
        server.DATA = self.d
        r = store.import_csv(self.d, "chase.csv", CHASE)
        self.assertEqual(r["status"], "unknown_format")
        self.assertEqual(r["headers"][:4], ["Details", "Posting Date", "Description", "Amount"])
        self.assertEqual(len(r["samples"]), 3)
        server.save_format({"format": {"name": "Chase", "headers": r["headers"], "date": "Posting Date",
                                       "description": "Description", "amount": "Amount", "money_out": "negative"}})
        r = store.import_csv(self.d, "chase.csv", CHASE)
        self.assertEqual((r["status"], r["format"], r["remembers"]), ("needs_account", "Chase", False))
        r = store.import_csv(self.d, "chase.csv", CHASE, account_id="sam-checking")
        self.assertEqual(r["added"], 3)
        self.assertEqual(by_desc(self.d, "WHOLE FOODS")["amount"], -52.30)
        self.assertEqual(by_desc(self.d, "GLOBEX")["category"], "Income: Sam")
        self.assertEqual(store.import_csv(self.d, "chase.csv", CHASE)["preselect"], "sam-checking")

    def test_card_column_and_positive_purchases(self):
        import server
        server.DATA = self.d
        csv = ("Date,Card,Merchant,Amount\n"
               "2026-09-04,XXXX-1111,CORNER BAKERY,12.40\n"
               "2026-09-06,XXXX-2222,ONLINE PAYMENT THANK YOU,-500.00\n")
        headers = store.import_csv(self.d, "card.csv", csv)["headers"]
        server.save_format({"format": {"name": "Some Card", "headers": headers, "date": "Date", "description": "Merchant",
                                       "amount": "Amount", "money_out": "positive", "card": "Card"}})
        r = store.import_csv(self.d, "card.csv", csv)  # cards 1111 and 2222 are the Rewards Card's
        self.assertEqual((r["status"], r["accounts"]), ("imported", ["Rewards Card"]))
        self.assertEqual(by_desc(self.d, "BAKERY")["amount"], -12.40)
        self.assertEqual(by_desc(self.d, "BAKERY")["card"], "1111")

    def test_separate_out_and_in_columns(self):
        import server
        server.DATA = self.d
        csv = "Date,Memo,Withdrawal,Deposit\n09/08/2026,GROCERY OUTLET,30.00,\n09/09/2026,REFUND,,5.00\n"
        headers = store.import_csv(self.d, "cu.csv", csv)["headers"]
        with self.assertRaises(ValueError):
            server.save_format({"format": {"name": "Credit union", "headers": headers, "date": "Date", "description": "Memo"}})
        server.save_format({"format": {"name": "Credit union", "headers": headers, "date": "Date", "description": "Memo",
                                       "debit": "Withdrawal", "credit": "Deposit"}})
        store.import_csv(self.d, "cu.csv", csv, account_id="alex-checking")
        self.assertEqual((by_desc(self.d, "GROCERY")["amount"], by_desc(self.d, "REFUND")["amount"]), (-30.0, 5.0))


class TotalsTests(unittest.TestCase):
    def setUp(self):
        self.d = household_data()

    def test_income_per_person(self):
        store.import_csv(self.d, "bk.csv", USAA, account_id="joint-checking")
        store.import_csv(self.d, "n.csv", NWFCU, account_id="sam-checking")
        store.month_entry(self.d, "2026-09")["adjustments"].append({"description": "Fix", "amount": -50.0})
        s = ledger.month_summary(self.d, "2026-09")
        self.assertEqual(s["income"], {"Alex": 3500.0, "Sam": 2100.0, "Joint": 200.0})
        self.assertEqual(s["earned"], 5800.0)

    def test_fill_empty_balances(self):
        d = self.d
        store.month_entry(d, "2026-09")["balances"].update({"joint-checking": 4000, "alex-savings": 5000})
        october = USAA.replace("2026-09-", "2026-10-")
        store.import_csv(d, "bk.csv", october, account_id="joint-checking")
        self.assertFalse(ledger.fill_ready(d, "2026-10"))
        oct_ = store.month_entry(d, "2026-10")
        oct_["no_activity"] = [r["id"] for r in ledger.account_status(d, "2026-10") if r["csv"] and r["state"] == "needed"]
        self.assertTrue(ledger.fill_ready(d, "2026-10"))
        oct_["filled"] = True
        flow = ledger.account_flow(d, "joint-checking", "2026-10")
        b = ledger.balances(d, "2026-10")
        self.assertEqual(b["joint-checking"], (round(4000 + flow, 2), "estimated"))
        self.assertEqual(b["alex-savings"], (5000, "estimated"))      # no CSV: last month's balance
        self.assertEqual(b["alex-brokerage"], (None, None))          # nothing to start from
        store.import_csv(d, "late.csv", october.replace("Party Caterers", "Late Vendor"), account_id="joint-checking")
        self.assertEqual(ledger.balances(d, "2026-10")["joint-checking"][0], round(4000 + flow - 860.52, 2))
        oct_["balances"]["joint-checking"] = 1234
        self.assertEqual(ledger.balances(d, "2026-10")["joint-checking"], (1234, "entered"))
        self.assertEqual(ledger.balances(d, "2026-11")["alex-savings"], (5000, "carried"))

    def test_total_money_and_balances(self):
        self.assertIsNone(ledger.group_balances(self.d, "2026-09")["Total money"][0])
        store.month_entry(self.d, "2026-09")["balances"].update(
            {"alex-savings": 5000, "joint-savings": 700, "joint-checking": 2500, "alex-venmo": 40})
        store.month_entry(self.d, "2026-10")["balances"]["joint-checking"] = 3000
        g = ledger.group_balances(self.d, "2026-10")
        # Savings count only savings, CDs and investments; checking and Venmo add to Total money.
        self.assertEqual((g["Alex"], g["Sam"], g["Joint"]), ((5000, True), (0, False), (700, True)))
        self.assertEqual(g["Combined"], (5700, True))
        self.assertEqual(g["Total money"], (8740, True))
        status = {r["id"]: r for r in ledger.account_status(self.d, "2026-10")}
        self.assertTrue(status["joint-checking"]["balance_box"] and status["joint-checking"]["csv"])
        self.assertFalse(status["rewards"]["balance_box"])  # cards have no balance box

    def test_opens_on_last_finished_month(self):
        class FakeDate(dt.date):
            @classmethod
            def today(cls):
                return dt.date(2026, 11, 11)
        real = ledger.dt.date
        ledger.dt.date = FakeDate
        try:
            self.d["start_month"] = "2026-10"
            self.assertEqual(ledger.last_finished_month(self.d), "2026-10")
            self.assertEqual(ledger.all_months(self.d), ["2026-10"])  # November isn't over and is empty
            store.month_entry(self.d, "2026-11")["balances"]["alex-savings"] = 100
            self.assertEqual(ledger.all_months(self.d), ["2026-10", "2026-11"])
        finally:
            ledger.dt.date = real

    def test_statement_fills_balances(self):
        d = self.d
        r = store.import_statement(d, "s.pdf", STATEMENT)
        self.assertEqual([l["last4"] for l in r["lines"]], ["4001", "4002", "4003", "4004"])
        mapping = {"4001": "skip", "4002": "alex-savings", "4003": "joint-savings", "4004": "alex-cd"}
        r = store.import_statement(d, "s.pdf", STATEMENT, mapping=mapping)
        self.assertEqual((r["status"], r["month"], r["skipped"]), ("statement", "2026-10", ["360 Checking ...4001"]))
        b = d["months"]["2026-10"]["balances"]
        self.assertEqual((b["alex-savings"], b["joint-savings"], b["alex-cd"]), (18250.75, 4100.50, 10050.25))
        again = store.import_statement(d, "s.pdf", STATEMENT)
        self.assertEqual([l["current"] for l in again["lines"]], ["skip", "alex-savings", "joint-savings", "alex-cd"])
        store.import_statement(d, "s.pdf", STATEMENT, mapping=dict(mapping, **{"4003": "skip"}))
        self.assertNotIn("joint-savings", b)
        self.assertEqual(store.import_statement(d, "x.pdf", "not a statement")["status"], "error")


class ReviewAndSpreadsheetTests(unittest.TestCase):
    def setUp(self):
        self.d = household_data()

    def test_spreadsheet_model(self):
        import spreadsheet
        store.import_csv(self.d, "c1.csv", CAPITAL_ONE)
        store.import_csv(self.d, "bk.csv", USAA, account_id="joint-checking")
        sheets = spreadsheet.build_model(self.d)
        self.assertEqual([s["name"] for s in sheets[:2]], ["Overall Total", "Overall 2026"])
        year = sheets[1]
        self.assertEqual(year["tables"][0]["headers"][:4], ["Month", "Alex", "Sam", "Joint"])
        net_col = year["tables"][0]["headers"].index("Net")
        net = spreadsheet.chart_series(year, year["charts"][0])["series"][0]
        self.assertEqual(net["values"], [row[net_col] for row in year["tables"][0]["rows"]])  # chart = Net column
        self.assertEqual(net["values"][0], ledger.month_summary(self.d, "2026-09")["net"])
        sep = next(sh for sh in sheets if sh["name"] == "Sep 2026")
        income = next(t for t in sep["tables"] if t["title"] == "Income")
        totals = {r[1].split()[0]: r[4] for r in income["rows"] if r[1].endswith(" total")}
        self.assertEqual(totals, ledger.month_summary(self.d, "2026-09")["income"])
        savings = next(t for t in year["tables"] if t["title"].startswith("Savings"))
        self.assertEqual(savings["headers"], ["Month", "Alex savings", "Sam savings", "Joint savings",
                                              "Combined savings", "Total money"])

    def test_confirm_company_group_with_an_exception(self):
        import server
        amazon = ("Date,Description,Original Description,Category,Amount,Status\n"
                  "2026-09-03,Amazon,AMAZON MKTPL*513DA2K41,Shopping,3.70,Posted\n"
                  "2026-09-04,Amazon Digital Services,AMAZON DIGITAL SVCS,Electronics,11.99,Posted\n"
                  "2026-09-05,Amazon Prime,AMAZON PRIME*2K3,Subscriptions,14.99,Posted\n")
        store.import_csv(self.d, "a.csv", amazon, account_id="alex-visa")
        server.DATA = self.d
        rows = {t["description"]: t for t in self.d["transactions"]}
        ids = [t["id"] for t in rows.values()]
        server.set_category({"ids": ids, "category": "Retail / Shopping"})
        server.set_category({"id": rows["Amazon Prime"]["id"], "category": "Subscriptions"})  # the exception
        server.confirm({"ids": ids, "rule": {"pattern": "AMAZON", "category": "Retail / Shopping"}})
        self.assertEqual({t["description"]: (t["category"], t["review"]) for t in self.d["transactions"]},
                         {"Amazon": ("Retail / Shopping", ""), "Amazon Digital Services": ("Retail / Shopping", ""),
                          "Amazon Prime": ("Subscriptions", "")})

    def test_add_and_remove_categories(self):
        import spreadsheet
        d = self.d
        store.import_csv(d, "c1.csv", CAPITAL_ONE)
        store.add_category(d, "Gifts")
        self.assertEqual(store.category_names(d)[-2:], ["Gifts", "Other"])
        for bad in ("gifts", "Income: Joint", "Transfer"):
            with self.assertRaises(ValueError):
                store.add_category(d, bad)
        d["rules"].append({"pattern": "BLUE BOTTLE", "kind": "merchant", "category": "Restaurants"})
        store.remove_category(d, "Restaurants", from_month="2026-10")
        self.assertNotIn("Restaurants", store.active_categories(d, "2026-10"))
        self.assertIn("Restaurants", store.active_categories(d, "2026-09"))
        sheets = {sh["name"]: sh for sh in spreadsheet.build_model(d)}
        self.assertIn("Restaurants", [r[0] for r in sheets["Sep 2026"]["tables"][2]["rows"]])
        with self.assertRaises(ValueError):
            store.remove_category(d, "Other")

    def test_new_employer_files_waiting_deposits(self):
        import server
        server.DATA = self.d
        store.import_csv(self.d, "bk.csv", USAA.replace("ACME CORP", "INITECH"), account_id="joint-checking")
        self.assertEqual(by_desc(self.d, "INITECH")["review"], "money_in")
        alex = self.d["people"][0]
        server.save_person({"action": "edit", "id": alex["id"], "name": "Alex", "employers": ["Acme Corp", "Initech"]})
        self.assertEqual(by_desc(self.d, "INITECH")["category"], "Income: Alex")

    def test_account_needs_an_owner(self):
        import server
        server.DATA = self.d
        with self.assertRaises(ValueError):
            server.save_account({"account": {"bank": "Ally", "name": "Ally Savings", "type": "Savings", "owners": []}})
        server.save_account({"account": {"bank": "Ally", "name": "Ally Savings", "type": "Savings",
                                         "owners": [self.d["people"][1]["id"]]}})
        self.assertEqual(household.group_of(self.d, self.d["accounts"][-1]), "Sam")


if __name__ == "__main__":
    unittest.main()

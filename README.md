# Household Budgeter

A Mac app for tracking a household's money. Each month you drop in the CSV files your banks and cards let you
download. The app sorts every transaction into a category, keeps transfers and card payments from being counted
twice, and builds a Numbers spreadsheet with a tab per month plus yearly totals and charts.

Everything stays on your Mac. The app runs a small local web page in your browser, and nothing is sent anywhere.

## What it does

- **Your household, your way.** Add everyone who earns money or has an account. Each account belongs to one person
  or is a joint account shared by two or more.
- **Income by person.** Deposits from a person's employers count as their income, paychecks and bonuses alike.
  Other money coming in (gifts, Venmo, tax refunds) counts as Joint income.
- **Spending by category.** Credit card purchases and money that leaves for good count as spending. Moves between
  your own accounts, card payments, and investing never do. Refunds subtract from their category.
- **It learns.** The first time it sees a merchant, it asks you to confirm a category, then it remembers.
- **Balances.** Enter each savings, checking, CD, and investment balance at month end, or let the app estimate the
  blanks from last month plus that month's transactions.
- **A spreadsheet that rebuilds itself.** Every save writes `Household Budget.numbers` fresh from the app's data,
  with an Overall tab, a tab per year, and a tab per month.

## Banks it reads

Out of the box: Capital One cards (including Discover cards serviced by Capital One), Capital One checking and
savings, USAA, NWFCU, Apple Card, and Venmo statements. Capital One bank statement PDFs can fill in month-end
balances.

Any other bank works too: drop its CSV in and the app asks, once, which column holds the date, description, and
amount. Files with the same columns are read that way from then on.

## Requirements

- A Mac with Python 3.9 or newer (macOS includes one; `python3 --version` in Terminal shows it)
- Numbers, for the spreadsheet (free from the App Store)
- For statement PDFs only: Apple's command line tools (`xcode-select --install`)

## Getting started

1. Download this repository (Code → Download ZIP, or `git clone`), and put the folder somewhere it can stay.
2. Start the app from Terminal, inside the folder:

   ```bash
   python3 app/main.py
   ```

   Your browser opens to the app's setup screen. Add the people in your household, pick the month to start
   tracking, and add your accounts.
3. Optional: make a Dock app so you can start it with one click:

   ```bash
   zsh app/launcher/make_app.sh
   ```

   This creates `Household Budgeter.app` in the folder. Drag it to your Dock.

The app quits on its own about 20 minutes after you close its page.

## Each month

1. Download each account's CSV from your bank's website.
2. Drop them on the app's home screen (or onto one account's row). Files that don't say which account they are,
   like USAA's, ask once.
3. Enter month-end balances, or click **Fill empty balances** once every account is imported.
4. Open **Review transactions**, confirm anything new, and click **Save to Numbers**.

Importing a month in pieces is fine, and so is adding a missing file to a past month later. Files you import twice
are recognized and skipped.

## Where your data lives

Your data is kept in `Documents/Household Budgeter`, outside this folder, so it can never end up in git:

- `App Data/budget_data.json` holds everything the app knows, with one backup of the previous version
- `Household Budget.numbers` is the spreadsheet, rebuilt on every save; edit through the app, not by hand
- `Import/` is a drop folder for CSVs
- `Imported Files/` keeps a zip of each save's imported CSVs, after the originals go to the Trash

Set `BUDGET_HOME` to keep the data somewhere else.

## Running the tests

```bash
python3 -m unittest discover app/tests
```

The tests use a made-up household and made-up bank files.

## Credits

The app includes copies of [openpyxl](https://openpyxl.readthedocs.io/) and et_xmlfile, both MIT licensed (see
`app/vendor/licenses`), so it keeps working when your Mac's Python changes.

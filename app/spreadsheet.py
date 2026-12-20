"""Builds the spreadsheet from the app's data, then has Numbers save it as Household Budget.numbers."""
import datetime as dt
import shutil
import subprocess

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.marker import DataPoint
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

import classify
import household
import ledger
import store
from config import (BLUE, BLUE_LIGHT, DATA_DIR, GREEN, GREEN_LIGHT, JOINT, NUMBERS_FILE, RED, TRANSFER, WARM_GRAY,
                    XLSX_FILE, YELLOW, YELLOW_LIGHT)
from store import account

GRID = Side(style="thin", color="D9D6D0")
BLANK = Side(style="thin", color="FFFFFF")
TOTAL_COLS = ["Earned", "Spent", "Net", "Savings rate"]


# Each tab is first described as plain data (a "model"): titled tables, then charts that point at a
# table's columns. The Numbers workbook and the app's Spreadsheet screen are both drawn from the same
# model, so they always show the same numbers.

def _table(title, headers, rows, formats=None, title_color=None, header_color=WARM_GRAY, bold_rows=()):
    return {"title": title, "headers": headers, "rows": rows, "formats": formats or {},
            "title_color": title_color, "header_color": header_color, "bold_rows": list(bold_rows), "fills": []}


def _chart(kind, title, table, cols, colors, size="large", legend=False, rows=None, only_rows=None):
    """kind: "bar", "stacked", "line" or "pie"; cols index into the table's columns (column 0 = the labels),
    using every row, or only_rows when given (a pie leaves out the Total row).
    With rows given instead, each of those table rows is a series and the column headers are the labels."""
    return {"kind": kind, "title": title, "table": table, "cols": cols, "colors": colors, "size": size,
            "legend": legend, "rows": rows, "only_rows": only_rows}


# Summary columns: one per earner (each person, then Joint), then Earned, Spent, Net, Savings rate.

def _summary_cols(data):
    return household.earners(data) + TOTAL_COLS


def _summary_row(data, s):
    return [s["income"].get(e, 0.0) for e in household.earners(data)] + [s["earned"], s["spent"], s["net"], s["rate"]]


def _net_col(data, offset=1):
    return offset + len(household.earners(data)) + 2


def _summary_formats(data, offset=1):
    n = len(_summary_cols(data))
    f = {i + offset: "money" for i in range(n - 1)}
    f[n - 1 + offset] = "percent"
    return f


def _color_net(table, col):
    for r, row in enumerate(table["rows"]):
        if isinstance(row[col], (int, float)):
            table["fills"].append([r, col, GREEN if row[col] >= 0 else RED])


def _color_carried(table, flags, first_col):
    for r, row_flags in enumerate(flags):
        for j, carried in enumerate(row_flags):
            if carried:
                table["fills"].append([r, first_col + j, YELLOW])


def _shown_categories(data, months, summaries):
    """The categories a tab shows: those in use during any of its months, plus any removed one that still has
    spending there (so past totals always add up)."""
    cats = [c for c in data["categories"]
            if any(store.is_active(c, m) for m in months)
            or any(abs(s["by_category"].get(c["name"], 0)) > 0.004 for s in summaries)]
    names = [c["name"] for c in cats]
    names += sorted({k for s in summaries for k, v in s["by_category"].items() if k not in names and abs(v) > 0.004})
    colors = store.category_colors(data)
    return names, [colors.get(n, "C8C8C8") for n in names]


def _category_table(columns, summaries, cats):
    """Spending by category with the categories down the side: one row each, a column per year or month,
    and a Total row."""
    rows = [[c] + [s["by_category"].get(c, 0.0) for s in summaries] for c in cats]
    rows.append(["Total"] + [s["spent"] for s in summaries])
    return _table("Spending by category", ["Category"] + columns, rows,
                  {i: "money" for i in range(1, len(columns) + 1)}, bold_rows=(len(cats),))


# ---------------------------------------------------------------------------- tabs

def model_overall_total(data, years):
    latest = ledger.all_months(data)[-1]
    total, carried = ledger.group_balances(data, latest)["Total money"]
    headline = {"label": "Total money", "value": total, "carried": carried,
                "note": (f"balances as of {ledger.month_label(latest)}" + (" (some carried forward)" if carried else ""))
                if total is not None else "enter account balances on the app's home screen"}
    summaries = {y: ledger.year_summary(data, y) for y in years}
    by_year = _table("By year", ["Year"] + _summary_cols(data),
                     [[str(y)] + _summary_row(data, summaries[y]) for y in years], _summary_formats(data))
    _color_net(by_year, _net_col(data))
    cats, colors = _shown_categories(data, ledger.all_months(data), list(summaries.values()))
    by_category = _category_table([str(y) for y in years], [summaries[y] for y in years], cats)
    bal_rows, flags = [], []
    groups = household.groups(data)
    for y in years:
        last = max(k for k in ledger.all_months(data) if k.startswith(str(y)))
        g = ledger.group_balances(data, last, include_cash=True)
        bal_rows.append([str(y)] + [g[k][0] for k in groups + ["Combined"]])
        flags.append([g[k][1] for k in groups + ["Combined"]])
    # Each person's share of Total money: savings, CDs, investments, checking, and Venmo.
    savings = _table("Total money at year end", ["Year"] + groups + ["Total money"], bal_rows,
                     {i: "money" for i in range(1, len(groups) + 2)})
    _color_carried(savings, flags, 1)
    # The pie shows the newest year (years run newest first); the app's Spreadsheet screen can switch years.
    charts = [_chart("bar", "Net by year", 0, [_net_col(data)], ["A8C8E8"]),  # Numbers ignores per-bar colors
              _chart("pie", f"Spending by category, {years[0]}", 1, [1], colors, size="wide", legend=True,
                     only_rows=list(range(len(cats))))]
    return {"name": "Overall Total", "title": "Overall Total", "headline": headline,
            "tables": [by_year, by_category, savings], "charts": charts,
            "widths": [20] + [13] * len(_summary_cols(data))}


def model_overall_year(data, year, months):
    rows, bal_rows, flags, summaries = [], [], [], []
    groups = household.groups(data)
    for k in months:
        s = ledger.month_summary(data, k)
        summaries.append(s)
        rows.append([ledger.month_label(k)] + _summary_row(data, s))
        g = ledger.group_balances(data, k)
        bal_rows.append([ledger.month_label(k)] + [g[x][0] for x in groups + ["Combined", "Total money"]])
        flags.append([g[x][1] for x in groups + ["Combined", "Total money"]])
    by_month = _table("By month", ["Month"] + _summary_cols(data), rows, _summary_formats(data))
    _color_net(by_month, _net_col(data))
    cats, colors = _shown_categories(data, months, summaries)
    by_category = _category_table([ledger.month_label(k) for k in months], summaries, cats)
    balances = _table("Savings and total money at month end",
                      ["Month"] + [f"{g} savings" for g in groups] + ["Combined savings", "Total money"], bal_rows,
                      {i: "money" for i in range(1, len(groups) + 3)})
    _color_carried(balances, flags, 1)
    charts = [_chart("bar", "Net by month", 0, [_net_col(data)], ["A8C8E8"]),  # Numbers ignores per-bar colors
              _chart("stacked", "Spending by category", 1, [], colors, size="wide", legend=True,
                     rows=list(range(len(cats)))),
              _chart("line", "Total money at month end", 2, [len(groups) + 2], ["7FA7D1"])]
    for i, cat in enumerate(cats):
        charts.append(_chart("bar", cat, 1, [], [colors[i]], size="small", rows=[i]))
    return {"name": f"Overall {year}", "title": f"Overall {year}", "headline": None,
            "tables": [by_month, by_category, balances], "charts": charts,
            "widths": [20] + [13] * max(len(_summary_cols(data)), len(months))}


def card_label(data, t):
    a = account(data, t["account_id"])
    name = a["name"] if a else "Deleted account"
    if t.get("card") and a:
        c = next((c for c in a["cards"] if c["last4"] == t["card"]), None)
        if c and c.get("nickname"):
            return c["nickname"]
        return f"{name} {t['card']}"
    return name


def category_label(data, t):
    c = t["category"]
    if c == TRANSFER:
        return "Transfer (not counted)"
    if not household.is_income(c) and t["amount"] > 0:
        a = account(data, t["account_id"])
        return f"{c} ({'refund' if a and a['type'] == 'Credit card' else 'reimbursement'})"
    return c


def _income_table(data, key):
    """Every deposit behind the Summary's income figures (each person, then Joint), with a total per person.
    Manual adjustments are listed under Joint, where they count. Rows are tinted with each person's color."""
    by_person = {e: [] for e in household.earners(data)}
    for t in sorted(ledger.month_transactions(data, key), key=lambda t: (t["date"], t["description"])):
        if household.is_income(t["category"]):
            person = household.earner_of(t["category"])
            by_person.setdefault(person, []).append([dt.date.fromisoformat(t["date"]).strftime("%b %-d"),
                                                     t["description"], card_label(data, t), person, t["amount"]])
    for adj in data["months"].get(key, {}).get("adjustments", []):
        by_person[JOINT].append(["", adj["description"], "", f"{JOINT} (manual adjustment)", adj["amount"]])
    colors = household.colors(data)
    rows, bold, fills = [], [], []
    for person, items in by_person.items():
        light, deep = colors.get(person, colors[JOINT])
        for item in items:
            fills += [[len(rows), c, light] for c in range(5)]
            rows.append(item)
        bold.append(len(rows))
        fills += [[len(rows), c, deep] for c in range(5)]
        rows.append(["", f"{person} total", "", "", round(sum(r[4] for r in items), 2)])
    t = _table("Income", ["Date", "Description", "Card / account", "Earned by", "Amount"], rows, {4: "money"},
               GREEN, GREEN_LIGHT, bold_rows=bold)
    t["fills"] = fills
    return t


def model_month(data, key):
    s = ledger.month_summary(data, key)
    summary = _table("Summary", _summary_cols(data), [_summary_row(data, s)], _summary_formats(data, offset=0),
                     GREEN, GREEN_LIGHT)
    colors = household.colors(data)
    summary["fills"] = [[0, i, colors[e][0]] for i, e in enumerate(household.earners(data))]
    tables = [summary]
    tables.append(_income_table(data, key))
    spent = s["spent"]
    cats, _colors = _shown_categories(data, [key], [s])
    cat_rows = [[c, s["by_category"].get(c, 0.0), (s["by_category"].get(c, 0.0) / spent) if spent else None] for c in cats]
    cat_rows.append(["Total", spent, 1 if spent else None])
    tables.append(_table("By category", ["Category", "Spent", "% of spending"], cat_rows, {1: "money", 2: "percent"},
                         YELLOW, YELLOW_LIGHT, bold_rows=(len(cats),)))

    # By card: each account with its subtotal, then its cards underneath.
    txns = ledger.month_transactions(data, key)
    per = {}
    for t in txns:
        counted = classify.counted_amount(t)
        if not counted or counted[0] != "spend":
            continue
        acct = per.setdefault(t["account_id"], {"total": {c: 0.0 for c in cats}, "cards": {}})
        acct["total"][t["category"]] += -t["amount"]
        if t.get("card"):
            card = acct["cards"].setdefault(t["card"], {c: 0.0 for c in cats})
            card[t["category"]] += -t["amount"]
    card_rows, bold = [], []
    order = {a["id"]: i for i, a in enumerate(data["accounts"])}
    for acct_id in sorted(per, key=lambda x: order.get(x, 999)):
        a = account(data, acct_id)
        vals = per[acct_id]["total"]
        bold.append(len(card_rows))
        card_rows.append([a["name"] if a else "Deleted account"] + [round(vals[c], 2) for c in cats]
                         + [round(sum(vals.values()), 2)])
        for last4, cv in sorted(per[acct_id]["cards"].items()):
            label = card_label(data, {"account_id": acct_id, "card": last4})
            card_rows.append(["    " + label] + [round(cv[c], 2) for c in cats] + [round(sum(cv.values()), 2)])
    if not card_rows:
        card_rows = [["No spending yet"] + [None] * (len(cats) + 1)]
    tables.append(_table("By card", ["Card / account"] + cats + ["Total"], card_rows,
                         {i: "money" for i in range(1, len(cats) + 2)}, BLUE, BLUE_LIGHT, bold_rows=bold))

    tx_rows = [[dt.date.fromisoformat(t["date"]).strftime("%b %-d"), t["description"], card_label(data, t),
                category_label(data, t), t["amount"]] for t in sorted(txns, key=lambda t: (t["date"], t["description"]))]
    for adj in data["months"].get(key, {}).get("adjustments", []):
        tx_rows.append(["", adj["description"], "", "Manual adjustment", adj["amount"]])
    if not tx_rows:
        tx_rows = [["", "No transactions imported yet", "", "", None]]
    tables.append(_table("Transactions", ["Date", "Description", "Card / account", "Category", "Amount"], tx_rows,
                         {4: "money"}, GREEN, GREEN_LIGHT))
    return {"name": ledger.month_label(key), "title": None, "headline": None, "tables": tables, "charts": [],
            "widths": [24, 40, 24, 26, 13, 13, 13, 13, 13, 13, 13]}


def build_model(data):
    """Every tab in order: Overall Total, then each year (newest first) with its months, newest first."""
    months = ledger.all_months(data)
    years = sorted({int(k[:4]) for k in months}, reverse=True)
    sheets = [model_overall_total(data, years)]
    for y in years:
        ym = [k for k in months if k.startswith(str(y))]
        sheets.append(model_overall_year(data, y, ym))
        sheets.extend(model_month(data, k) for k in reversed(ym))
    return sheets


def chart_series(sheet, chart):
    """A chart's labels and series, read from the table it points at."""
    t = sheet["tables"][chart["table"]]
    if chart.get("rows") is not None:
        return {"labels": t["headers"][1:],
                "series": [{"name": t["rows"][r][0], "values": t["rows"][r][1:], "color": color}
                           for r, color in zip(chart["rows"], chart["colors"])]}
    rows = [t["rows"][i] for i in chart["only_rows"]] if chart.get("only_rows") is not None else t["rows"]
    if chart["kind"] == "pie":  # one series; each slice gets its own color
        c = chart["cols"][0]
        return {"labels": [r[0] for r in rows],
                "series": [{"name": t["headers"][c], "values": [r[c] for r in rows], "colors": chart["colors"]}],
                "columns": t["headers"][1:], "by_column": [[r[i] for r in rows] for i in range(1, len(t["headers"]))]}
    return {"labels": [r[0] for r in rows],
            "series": [{"name": t["headers"][c], "values": [r[c] for r in rows], "color": color}
                       for c, color in zip(chart["cols"], chart["colors"])]}


# ---------------------------------------------------------------------------- Numbers workbook

XLSX_FORMATS = {"money": '$#,##0.00', "percent": '0%'}


def _fill(color):
    return PatternFill("solid", start_color=color, end_color=color)


def _write_table(ws, top, t, inside):
    """Writes one model table at row `top`. Returns the row its header sits on."""
    width = len(t["headers"])
    ws.cell(row=top, column=1, value=t["title"]).font = Font(bold=True, size=13)
    if t["title_color"]:
        inner = Side(style="thin", color=t["title_color"])
        for c in range(1, width + 1):
            cell = ws.cell(row=top, column=c)
            cell.fill = _fill(t["title_color"])
            cell.border = Border(top=GRID, bottom=GRID, left=GRID if c == 1 else inner,
                                 right=GRID if c == width else inner)
    for c, h in enumerate(t["headers"], 1):
        cell = ws.cell(row=top + 1, column=c, value=h)
        cell.fill = _fill(t["header_color"])
        cell.font = Font(bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical="bottom")
    for r, values in enumerate(t["rows"]):
        for c, v in enumerate(values):
            cell = ws.cell(row=top + 2 + r, column=c + 1, value=v)
            fmt = t["formats"].get(c)
            if fmt and isinstance(v, (int, float)):
                cell.number_format = XLSX_FORMATS[fmt]
            if r in t["bold_rows"]:
                cell.font = Font(bold=True)
    for r, c, color in t["fills"]:
        ws.cell(row=top + 2 + r, column=c + 1).fill = _fill(color)
    first = top if t["title_color"] else top + 1
    for r in range(first, top + 2 + len(t["rows"])):
        for c in range(1, width + 1):
            inside.add((r, c))
    return top + 1


CHART_SIZES = {"large": (14, 7.5), "wide": (20, 9), "small": (10.5, 6)}


def _pie(ws, ch, t, head):
    rows = ch["only_rows"] if ch.get("only_rows") is not None else list(range(len(t["rows"])))
    first, last = head + 1 + min(rows), head + 1 + max(rows)
    c = PieChart()
    c.title = ch["title"]
    c.width, c.height = CHART_SIZES[ch["size"]]
    col = ch["cols"][0] + 1
    c.add_data(Reference(ws, min_col=col, min_row=first, max_row=last))
    c.set_categories(Reference(ws, min_col=1, min_row=first, max_row=last))
    s = c.series[0]
    for i, color in enumerate(ch["colors"][:len(rows)]):
        pt = DataPoint(idx=i)
        pt.graphicalProperties = GraphicalProperties(solidFill=color)
        s.dPt.append(pt)
    s.dLbls = DataLabelList()
    s.dLbls.showPercent = True
    s.dLbls.showVal = s.dLbls.showCatName = s.dLbls.showSerName = s.dLbls.showLeaderLines = False
    return c


def _write_charts(ws, sheet, header_rows, first_row):
    """Lays charts out in rows: large and wide ones two to a row, small ones three to a row."""
    row, slot, slots, height = first_row, 0, 0, 0
    for ch in sheet["charts"]:
        per_row, rows_tall = (3, 13) if ch["size"] == "small" else (2, 18)
        if slot >= per_row or (slots and slots != per_row):
            row, slot = row + height, 0
        slots, height = per_row, rows_tall
        t = sheet["tables"][ch["table"]]
        head, n = header_rows[ch["table"]], len(t["rows"])
        if ch["kind"] == "pie":
            ws.add_chart(_pie(ws, ch, t, head), f"{['A', 'F'][slot]}{row}")
            slot += 1
            continue
        c = BarChart() if ch["kind"] in ("bar", "stacked") else LineChart()
        if isinstance(c, BarChart):
            c.type = "col"
        if ch["kind"] == "stacked":
            c.grouping, c.overlap = "stacked", 100
        c.title = ch["title"]
        c.width, c.height = CHART_SIZES[ch["size"]]
        if not ch["legend"]:
            c.legend = None
        c.x_axis.delete = c.y_axis.delete = False
        c.y_axis.number_format = '$#,##0'
        if ch.get("rows") is not None:  # each table row is a series; the header row holds the labels
            width = len(t["headers"])
            first, last = head + 1 + min(ch["rows"]), head + 1 + max(ch["rows"])
            c.add_data(Reference(ws, min_col=1, max_col=width, min_row=first, max_row=last),
                       from_rows=True, titles_from_data=True)
            c.set_categories(Reference(ws, min_col=2, max_col=width, min_row=head, max_row=head))
        else:
            for col in ch["cols"]:
                c.add_data(Reference(ws, min_col=col + 1, min_row=head, max_row=head + n), titles_from_data=True)
            c.set_categories(Reference(ws, min_col=1, min_row=head + 1, max_row=head + n))
        for series, color in zip(c.series, ch["colors"]):
            if isinstance(c, LineChart):
                series.graphicalProperties.line.solidFill = color
                series.graphicalProperties.line.width = 28000
                series.smooth = False
            else:
                series.graphicalProperties = GraphicalProperties(solidFill=color)
        anchor_col = ["A", "F", "K"][slot] if per_row == 3 else ["A", "F"][slot]
        ws.add_chart(c, f"{anchor_col}{row}")
        slot += 1


def _write_sheet(wb, sheet):
    ws = wb.create_sheet(sheet["name"])
    inside, row = set(), 1
    if sheet["title"]:
        ws.cell(row=1, column=1, value=sheet["title"]).font = Font(bold=True, size=16)
        row = 3
    h = sheet["headline"]
    if h:
        ws.cell(row=2, column=1, value=h["label"])
        if h["value"] is not None:
            c = ws.cell(row=2, column=2, value=h["value"])
            c.number_format, c.font = XLSX_FORMATS["money"], Font(bold=True, size=13)
            if h["carried"]:
                c.fill = _fill(YELLOW)
        ws.cell(row=2, column=3, value=h["note"])
        row = 4
    header_rows = []
    for t in sheet["tables"]:
        header_rows.append(_write_table(ws, row, t, inside))
        row += len(t["rows"]) + 4
    _write_charts(ws, sheet, header_rows, row - 1)
    for i, w in enumerate(sheet["widths"], 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w
    for r in ws.iter_rows(min_row=1, max_row=ws.max_row + 2, max_col=max(ws.max_column, len(sheet["widths"])) + 2):
        for cell in r:
            if (cell.row, cell.column) not in inside:
                cell.border = Border(left=BLANK, right=BLANK, top=BLANK, bottom=BLANK)
            elif cell.border.left.style is None:
                cell.border = Border(left=GRID, right=GRID, top=GRID, bottom=GRID)


def build_workbook(data):
    wb = Workbook()
    wb.remove(wb.active)
    for sheet in build_model(data):
        _write_sheet(wb, sheet)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    wb.save(XLSX_FILE)
    return XLSX_FILE


def _as(path):
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def convert_to_numbers():
    """Has Numbers open the workbook and save it as Household Budget.numbers. Raises on failure."""
    tmp = DATA_DIR / "Household Budget (saving).numbers"
    _remove(tmp)
    script = f"""
tell application "Numbers"
    repeat with i from (count of documents) to 1 by -1
        if name of document i starts with "Household Budget" then close document i saving no
    end repeat
    set d to open POSIX file {_as(XLSX_FILE)}
    save d in POSIX file {_as(tmp)}
    close d saving no
end tell
"""
    res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=300)
    if res.returncode != 0 or not tmp.exists():
        msg = res.stderr.strip() or "Numbers didn't respond."
        if "-1743" in msg or "Not authorized" in msg:
            msg = ("macOS didn't allow the app to control Numbers. Open System Settings > Privacy & Security > "
                   "Automation and turn on Numbers for Household Budgeter, then save again.")
        raise RuntimeError(msg)
    _remove(NUMBERS_FILE)  # the app's own output from the last save; it is never edited by hand
    shutil.move(str(tmp), str(NUMBERS_FILE))
    return NUMBERS_FILE


def _remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()

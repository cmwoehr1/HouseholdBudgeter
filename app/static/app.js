"use strict";

const view = document.getElementById("view");
let month = null;            // "2026-10"
let reviewFilter = "review"; // review | all | spending | income | transfers
let reviewSearch = "";
const expanded = new Set(); // review groups opened to show their rows

// ---------------------------------------------------------------------------- helpers

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  const data = await r.json();
  if (!r.ok) { toast(data.error || "Something went wrong.", true); throw new Error(data.error); }
  return data;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function money(v) {
  if (v === null || v === undefined) return "";
  const s = Math.abs(v).toLocaleString("en-US", { style: "currency", currency: "USD" });
  return v < 0 ? "-" + s : s;
}

function toast(msg, err) {
  const el = document.createElement("div");
  el.className = "toast" + (err ? " err" : "");
  el.textContent = msg;
  document.getElementById("toasts").appendChild(el);
  setTimeout(() => el.remove(), err ? 9000 : 5000);
}

function shortDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function openModal(html) {
  document.getElementById("modal-box").innerHTML = html;
  document.getElementById("modal").hidden = false;
}
function closeModal() { document.getElementById("modal").hidden = true; }

// The chosen month is kept only while the app is open; each launch starts on the last finished month.
function remember() { try { sessionStorage.setItem("month", month); } catch (e) { /* private window */ } }
try { month = sessionStorage.getItem("month"); } catch (e) { month = null; }

function monthBar(st) {
  const i = st.months.findIndex(m => m.key === st.month);
  const opts = st.months.map(m => `<option value="${m.key}" ${m.key === st.month ? "selected" : ""}>${esc(m.label)}${m.gaps ? ` · ${m.gaps} account${m.gaps === 1 ? "" : "s"} not imported` : ""}</option>`).join("");
  return `<div class="monthbar">
    <button class="iconbtn" data-step="-1" ${i <= 0 ? "disabled" : ""} aria-label="Previous month">‹</button>
    <select id="month-select" aria-label="Month">${opts}</select>
    <button class="iconbtn" data-step="1" ${i >= st.months.length - 1 ? "disabled" : ""} aria-label="Next month">›</button>
  </div>`;
}

function wireMonthBar(st, rerender) {
  view.querySelector("#month-select").onchange = e => { month = e.target.value; remember(); rerender(); };
  view.querySelectorAll("[data-step]").forEach(b => b.onclick = () => {
    const i = st.months.findIndex(m => m.key === st.month) + Number(b.dataset.step);
    if (st.months[i]) { month = st.months[i].key; remember(); rerender(); }
  });
}

// ---------------------------------------------------------------------------- importing

// Months that just received transactions, so the screen can show where they went.
const landed = new Set();

function monthName(key) {
  const [y, m] = key.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString("en-US", { month: "long", year: "numeric" });
}

// Transactions are filed by their own date. If none landed in the month on screen, switch to the newest one that got some.
function showImportedMonth() {
  if (landed.size && !landed.has(month)) {
    month = [...landed].sort().pop();
    remember();
    toast(`Now showing ${monthName(month)}, where these transactions are filed.`);
  }
  landed.clear();
}

async function importFiles(files, accountId, group) {
  for (const f of files) {
    if (f.name.toLowerCase().endsWith(".pdf")) { await importStatement(f); continue; }
    if (!f.name.toLowerCase().endsWith(".csv")) { toast(`${f.name} isn't a CSV or a statement PDF, so it was skipped.`, true); continue; }
    const text = await f.text();
    const r = await api("/api/import", { name: f.name, text, account_id: accountId || null, group: group || null, month });
    await handleImportResult(r, { name: f.name, text, group });
  }
  showImportedMonth();
  route();
}

async function handleImportResult(r, retry) {
  if (r.status === "imported") {
    let msg = `${r.file}: ${r.added} new transaction${r.added === 1 ? "" : "s"} for ${r.accounts.join(", ")}.`;
    if (r.duplicates) msg += ` ${r.duplicates} already imported, skipped.`;
    if (r.ignored_old) msg += ` ${r.ignored_old} before ${r.start_label} ignored.`;
    if (r.other_month) msg += ` ${r.other_month} from other months left out, since this file is for ${monthName(month)}.`;
    if (r.skipped_pending) msg += ` ${r.skipped_pending} pending left out until they post.`;
    if (r.months.length) msg += ` Filed under ${r.months.map(monthName).join(" and ")}.`;
    if (r.closed && r.closed.length) msg += ` ${r.closed.join(" and ")} ${r.closed.length === 1 ? "is" : "are"} closed, so ${r.closed.length === 1 ? "it doesn't" : "they don't"} show on the checklist; reopen in Settings to see ${r.closed.length === 1 ? "it" : "them"}.`;
    r.months.forEach(m => landed.add(m));
    toast(msg);
  } else if (r.status === "error") {
    toast(`${r.file}: ${r.message}`, true);
  } else if (r.status === "unknown_format") {
    const saved = await askFormat(r);
    if (!saved) { toast(`${r.file} was not imported.`); return; }
    const again = r.path
      ? await api("/api/import_path", { path: r.path, account_id: null, month })
      : await api("/api/import", { name: retry.name, text: retry.text, account_id: null, group: retry.group || null, month });
    await handleImportResult(again, retry);
  } else if (r.status === "needs_account") {
    const choice = await askAccount(r);
    if (!choice) { toast(`${r.file} was not imported.`); return; }
    const again = r.path
      ? await api("/api/import_path", { path: r.path, account_id: choice, month })
      : await api("/api/import", { name: retry.name, text: retry.text, account_id: choice, month });
    await handleImportResult(again, retry);
  }
}

// Bank statement PDFs fill that month's balance boxes from the statement's ending balances.
async function importStatement(f, mapping) {
  const bytes = new Uint8Array(await f.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  const r = await api("/api/import_statement", { name: f.name, data: btoa(bin), mapping: mapping || null });
  if (r.status === "error") { toast(`${r.file}: ${r.message}`, true); return; }
  if (r.status === "needs_mapping") {
    const answer = await askStatementAccounts(r);
    if (answer) await importStatement(f, answer);
    else toast(`${r.file} was not used.`);
    return;
  }
  landed.add(r.month);
  toast(`${r.file}: filled ${r.filled.length} balance${r.filled.length === 1 ? "" : "s"} for ${monthName(r.month)} (${r.filled.map(x => x.account).join(", ")}).`);
}

function askStatementAccounts(r) {
  return new Promise(resolve => {
    const remembered = r.lines.some(l => l.current);
    openModal(`<h3>Which accounts are these?</h3>
      <p>Match each account on <strong>${esc(r.file)}</strong> to one in the app, and its ending balance fills ${monthName(r.month)}.
      ${remembered ? "Your last answers are filled in; change any that were wrong." : "Next time your answers will be filled in."}</p>
      ${r.lines.map(l => `<div class="field"><label>${esc(l.label)} · ${money(l.balance)}</label>
        <select data-last4="${l.last4}"><option value="skip">Not tracked in the app</option>
        ${r.options.map(o => `<option value="${o.id}" ${o.id === l.current ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select></div>`).join("")}
      <div class="modal-actions"><button class="btn" id="skip">Cancel</button><button class="btn primary" id="ok">Fill balances</button></div>`);
    document.getElementById("ok").onclick = () => {
      const mapping = {};
      document.querySelectorAll("#modal-box [data-last4]").forEach(s => mapping[s.dataset.last4] = s.value);
      closeModal(); resolve(mapping);
    };
    document.getElementById("skip").onclick = () => { closeModal(); resolve(null); };
  });
}

// Changing an automatic category: by default only this transaction changes and the merchant's usual
// category (its rule) stays. Resolves true to change the rule too, false for just this one, null to cancel.
function askJustThisOne(merchant, category) {
  return new Promise(resolve => {
    openModal(`<h3>Change just this one?</h3>
      <p>This changes only this transaction to <strong>${esc(category)}</strong>. ${esc(merchant)} keeps its usual category for everything else.</p>
      <label class="noact" style="font-size:14px;color:inherit;margin:8px 0"><input type="checkbox" id="make-default">
        Also make ${esc(category)} the usual category for ${esc(merchant)} from now on</label>
      <div class="modal-actions"><button class="btn" id="cancel">Cancel</button><button class="btn primary" id="ok">Change it</button></div>`);
    const box = document.getElementById("modal-box");
    box.querySelector("#ok").focus();
    box.querySelector("#ok").onclick = () => { const v = box.querySelector("#make-default").checked; closeModal(); resolve(v); };
    box.querySelector("#cancel").onclick = () => { closeModal(); resolve(null); };
  });
}

function askAccount(r) {
  return new Promise(resolve => {
    openModal(`<h3>Which account is this?</h3>
      <p><strong>${esc(r.file)}</strong> is a ${esc(r.format)} file, and the app can't tell which account it belongs to.
      ${r.remembers ? "It will remember the answer next time." : `${esc(r.format)} files never say which account they are, so next time you can drop them straight onto the account's row on the home screen.`}</p>
      <div class="field"><label for="acct-choice">Account</label>
      <select id="acct-choice">${r.options.map(o => `<option value="${o.id}" ${o.id === r.preselect ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select></div>
      <div class="modal-actions"><button class="btn" id="skip">Don't import</button><button class="btn primary" id="ok">Import</button></div>`);
    document.getElementById("ok").onclick = () => { const v = document.getElementById("acct-choice").value; closeModal(); resolve(v); };
    document.getElementById("skip").onclick = () => { closeModal(); resolve(null); };
  });
}

// A CSV from a bank the app doesn't know: say once which column holds what, and files with the same
// columns are read that way from then on. Resolves true once the format is saved.
function askFormat(r) {
  return new Promise(resolve => {
    const sample = i => r.samples.map(row => row[i]).filter(v => v && v.trim()).slice(0, 2).join(", ");
    const opts = (id, optional) => `<select id="${id}">${optional ? '<option value="">None</option>' : '<option value="">Choose a column</option>'}
      ${r.headers.map((h, i) => h ? `<option value="${esc(h)}">${esc(h)}${sample(i) ? ` (e.g. ${esc(sample(i))})` : ""}</option>` : "").join("")}</select>`;
    const guess = (id, words) => {
      const h = r.headers.find(x => words.some(w => x.toLowerCase().includes(w)));
      if (h) document.getElementById(id).value = h;
    };
    openModal(`<h3>Set up this bank's CSV</h3>
      <p>The app doesn't know the layout of <strong>${esc(r.file)}</strong> yet. Say which column holds what, once, and
      files with these columns are read the same way from then on.</p>
      <div class="field"><label for="fmt-name">Bank or card name</label><input id="fmt-name" placeholder="e.g. Chase Sapphire"></div>
      <div class="grid2">
        <div class="field"><label for="fmt-date">Date</label>${opts("fmt-date")}</div>
        <div class="field"><label for="fmt-desc">Description</label>${opts("fmt-desc")}</div>
      </div>
      <div class="field"><label>Amounts</label>
        <label class="noact" style="font-size:14px;color:inherit"><input type="radio" name="fmt-mode" value="single" checked> One amount column</label>
        <label class="noact" style="font-size:14px;color:inherit"><input type="radio" name="fmt-mode" value="split"> Separate money out and money in columns</label></div>
      <div class="grid2" id="fmt-single">
        <div class="field"><label for="fmt-amount">Amount</label>${opts("fmt-amount")}</div>
        <div class="field"><label for="fmt-sign">Money going out (purchases, bills) shows as</label>
          <select id="fmt-sign"><option value="negative">Negative numbers, like -25.00</option><option value="positive">Positive numbers, like 25.00</option></select></div>
      </div>
      <div class="grid2" id="fmt-split" hidden>
        <div class="field"><label for="fmt-debit">Money out</label>${opts("fmt-debit", true)}</div>
        <div class="field"><label for="fmt-credit">Money in</label>${opts("fmt-credit", true)}</div>
      </div>
      <div class="grid2">
        <div class="field"><label for="fmt-cat">Bank's category (optional)</label>${opts("fmt-cat", true)}</div>
        <div class="field"><label for="fmt-card">Card number (optional)</label>${opts("fmt-card", true)}</div>
      </div>
      <p class="muted small">Most credit cards show purchases as positive numbers; most bank accounts show money out as negative.
        A card number column lets the app tell a household's cards apart on its own.</p>
      <div class="modal-actions"><button class="btn" id="skip">Don't import</button><button class="btn primary" id="ok">Save and import</button></div>`);
    guess("fmt-date", ["date"]); guess("fmt-desc", ["description", "merchant", "payee", "name"]);
    guess("fmt-amount", ["amount"]); guess("fmt-debit", ["debit", "withdrawal"]); guess("fmt-credit", ["credit", "deposit"]);
    guess("fmt-cat", ["category"]); guess("fmt-card", ["card"]);
    const box = document.getElementById("modal-box");
    const mode = () => box.querySelector('[name="fmt-mode"]:checked').value;
    box.querySelectorAll('[name="fmt-mode"]').forEach(x => x.onchange = () => {
      box.querySelector("#fmt-single").hidden = mode() !== "single";
      box.querySelector("#fmt-split").hidden = mode() !== "split";
    });
    box.querySelector("#skip").onclick = () => { closeModal(); resolve(false); };
    box.querySelector("#ok").onclick = async () => {
      const v = id => box.querySelector("#" + id).value;
      const single = mode() === "single";
      const format = { name: v("fmt-name"), headers: r.headers, date: v("fmt-date"), description: v("fmt-desc"),
        amount: single ? v("fmt-amount") : "", money_out: v("fmt-sign"), debit: single ? "" : v("fmt-debit"),
        credit: single ? "" : v("fmt-credit"), category: v("fmt-cat"), card: v("fmt-card") };
      try { await api("/api/format", { format }); } catch (e) { return; }  // the reason is shown; the form stays open
      closeModal(); resolve(true);
    };
  });
}

// Clicking a drop area opens the Mac's file picker instead.
function pickFiles(accountId, group) {
  const input = document.createElement("input");
  input.type = "file";
  input.multiple = true;
  input.accept = ".csv,text/csv,.pdf,application/pdf";
  input.onchange = () => { if (input.files.length) importFiles([...input.files], accountId, group); };
  input.click();
}

function wireClick(el, accountId, group) {
  el.setAttribute("role", "button");
  el.tabIndex = 0;
  el.onclick = e => { e.stopPropagation(); pickFiles(accountId, group); };
  el.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickFiles(accountId, group); } };
}

function wireDrop(el, accountId, group) {
  el.addEventListener("dragover", e => { e.preventDefault(); e.stopPropagation(); el.classList.add("over"); });
  el.addEventListener("dragleave", () => el.classList.remove("over"));
  el.addEventListener("drop", e => {
    e.preventDefault(); e.stopPropagation(); el.classList.remove("over");
    importFiles([...e.dataTransfer.files], accountId, group);
  });
}
// Dropping anywhere else on the page shouldn't open the file in the browser.
window.addEventListener("dragover", e => e.preventDefault());
window.addEventListener("drop", e => e.preventDefault());

// ---------------------------------------------------------------------------- home

// Home columns: by person (each person, then Joint) or by bank. Remembered on this computer.
let homeGroupBy = "person";
try { homeGroupBy = localStorage.getItem("homeGroupBy") || "person"; } catch (e) { /* private window */ }

function groupBySwitch() {
  return `<div class="groupby" role="group" aria-label="Group accounts by">
    <span class="muted small">Group accounts by</span>
    <button class="f ${homeGroupBy === "person" ? "on" : ""}" data-groupby="person">Person</button>
    <button class="f ${homeGroupBy === "bank" ? "on" : ""}" data-groupby="bank">Bank</button>
  </div>`;
}

// Wires the switch on whichever screen shows it; the choice is shared by Home and Settings.
function wireGroupBySwitch(rerender) {
  view.querySelectorAll("[data-groupby]").forEach(b => b.onclick = () => {
    homeGroupBy = b.dataset.groupby;
    try { localStorage.setItem("homeGroupBy", homeGroupBy); } catch (e) { /* private window */ }
    rerender();
  });
}

// Settings lists every account (closed ones too), split the same way as the home screen.
function settingsSections(s) {
  if (homeGroupBy === "bank") return [...new Set(s.accounts.map(a => a.bank))].map(b => [b, s.accounts.filter(a => a.bank === b)]);
  return s.groups.map(g => [g, s.accounts.filter(a => a.group === g)]);
}

function homeColumns(st) {
  if (homeGroupBy === "bank") {
    const banks = [...new Set(st.accounts.map(a => a.bank))];
    return banks.map(b => ({ key: "bank:" + b, title: b, drop: `Drop ${b} CSVs here or click to choose`,
                             accounts: st.accounts.filter(a => a.bank === b) }));
  }
  return st.groups.map(g => ({ key: g, title: g, drop: `Drop ${g === "Joint" ? "joint" : g + "'s"} CSVs here or click to choose`,
                               accounts: st.accounts.filter(a => a.group === g) }));
}

// "4/4" beside a column title: CSV accounts that are Imported or No activity, out of all its CSV accounts.
function columnCount(c) {
  const csv = c.accounts.filter(a => a.csv);
  if (!csv.length) return "";
  const done = csv.filter(a => a.state !== "needed").length;
  return ` <span class="pill ${done === csv.length ? "done" : ""}" title="${done} of ${csv.length} CSVs done">${done}/${csv.length}</span>`;
}

async function renderHome() {
  const st = await api(`/api/state?month=${month || ""}`);
  if (!st.setup_done) return renderSetup();
  month = st.month;
  const reviewHere = st.review_counts[st.month] || 0;

  const acctRow = a => {
    let right = "";
    if (a.csv) {
      const label = { imported: "Imported", needed: "Not imported yet", no_activity: "No activity" }[a.state];
      right += `<span class="chip ${a.state}">${label}</span><button class="btn small" data-pickacct="${a.id}">Choose file</button>`;
      if (a.state !== "imported") {
        right += `<label class="noact"><input type="checkbox" data-noact="${a.id}" ${a.state === "no_activity" ? "checked" : ""}> No activity this month</label>`;
      }
    }
    if (a.balance_box) {
      const carried = a.balance === null && a.carried !== null;
      right += `<input class="money-input ${carried ? "carried" : ""}" inputmode="decimal" data-balance="${a.id}"
        value="${a.balance ?? ""}" placeholder="${carried ? (a.estimated ? "estimate " : "carried ") + money(a.carried) : "Balance"}"
        title="Balance at month end" aria-label="${esc(a.name)} balance">`;
    }
    return `<div class="acct" ${a.csv ? `data-dropacct="${a.id}"` : ""}>
      <div><div class="name">${esc(a.name)}</div><div class="sub">${esc(homeGroupBy === "bank" ? a.owners : a.bank)}${a.group === "Joint" && homeGroupBy !== "bank" ? ` · ${esc(a.owners)}` : ""} · ${esc(a.type)}${a.csv ? " · drop its CSV here or choose it" : ""}</div></div>
      <div class="right">${right}</div></div>`;
  };

  view.innerHTML = `
    ${monthBar(st)}
    <div class="drop" id="dropzone">
      <strong>Drop this month's CSVs or bank statement PDFs here, or click to choose them</strong>
      <div class="muted small">or drop them on a column below, or onto one account's row. You can also put them in the Import folder inside Documents/Household Budgeter.</div>
      <div class="counters">
        <span class="pill ${st.csv_done === st.csv_total ? "done" : ""}">${st.csv_done} of ${st.csv_total} CSVs done</span>
        <span class="pill ${st.balances_done === st.balances_total ? "done" : ""}">${st.balances_done} of ${st.balances_total} balances entered${st.balances_estimated ? ` · ${st.balances_estimated} estimated` : ""}</span>
      </div>
      <div class="fillrow">
        <button class="btn small" id="fill-balances" ${st.fill_ready ? "" : "disabled"}>${st.filled ? "Empty balances are estimated" : "Fill empty balances"}</button>
        <span class="muted small">${st.fill_ready
          ? "Blank boxes get last month's balance, plus this month's imported money in and out for accounts with CSVs. Type a real balance over any estimate."
          : "Available once every CSV account is Imported or marked No activity."}</span>
      </div>
      ${st.import_waiting.length ? `<div class="waiting">${st.import_waiting.length} CSV${st.import_waiting.length === 1 ? "" : "s"} in the Import folder
        <button class="btn small" id="import-folder">Import them</button></div>` : ""}
    </div>
    ${groupBySwitch()}
    <div class="groups">
      ${homeColumns(st).map(c => `<div class="card group" data-dropgroup="${esc(c.key)}"><h3>${esc(c.title)}${columnCount(c)}</h3>
        <div class="group-drop">${esc(c.drop)}</div>${c.accounts.map(acctRow).join("") || '<div class="muted small">No open accounts</div>'}</div>`).join("")}
    </div>
    <div class="card imports">
      <h2>Files imported for ${esc(st.month_label)}</h2>
      ${st.imports.length ? `<ul class="import-list">${st.imports.map(b => `<li>
        <div><strong>${esc(b.file)}</strong>
          <div class="muted small">${Object.entries(b.accounts).map(([n, c]) => `${esc(n)} · ${c} transaction${c === 1 ? "" : "s"}`).join(", ")}
            · imported ${new Date(b.imported_at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
            ${b.months.length > 1 ? ` · also in ${b.months.filter(m => m !== st.month).map(monthName).join(", ")}` : ""}</div></div>
        <button class="btn small danger" data-delimport="${esc(b.key)}" data-label="${esc(b.file)}" data-count="${b.count}"
          data-accounts="${esc(Object.keys(b.accounts).join(", "))}">Delete</button></li>`).join("")}</ul>`
        : '<div class="muted small">Nothing imported for this month yet.</div>'}
    </div>
    <div class="card">
      <h2>Manual adjustments</h2>
      <div class="muted small">Corrections only. Each one adds to or subtracts from Joint income for ${esc(st.month_label)}.</div>
      <ul class="adjust-list">${st.adjustments.map((a, i) => `<li><span>${esc(a.description)}</span><span>${money(a.amount)}
        <button class="btn small danger" data-deladj="${i}">Remove</button></span></li>`).join("")}</ul>
      <form class="row-form" id="adj-form">
        <input name="description" placeholder="Description" required>
        <input name="amount" placeholder="Amount, e.g. -25.00" inputmode="decimal" required>
        <button class="btn">Add</button>
      </form>
    </div>
    <div class="home-actions"><a class="btn primary" href="#review">Review transactions${reviewHere ? ` · ${reviewHere} need review` : ""}</a></div>`;

  wireMonthBar(st, renderHome);
  wireGroupBySwitch(renderHome);
  wireDrop(view.querySelector("#dropzone"));
  view.querySelectorAll("[data-dropgroup]").forEach(el => wireDrop(el, null, el.dataset.dropgroup));
  view.querySelectorAll("[data-dropacct]").forEach(el => wireDrop(el, el.dataset.dropacct));
  wireClick(view.querySelector("#dropzone"));
  view.querySelectorAll("[data-dropgroup] .group-drop").forEach(el => wireClick(el, null, el.closest("[data-dropgroup]").dataset.dropgroup));
  view.querySelectorAll("[data-pickacct]").forEach(b => b.onclick = () => pickFiles(b.dataset.pickacct));
  view.querySelectorAll("[data-delimport]").forEach(b => b.onclick = async () => {
    const d = b.dataset;
    if (!confirm(`Delete ${d.label} from ${d.accounts}?\n\nThis removes the ${d.count} transactions it added, including any categories you set on them. You can import the file again afterward.`)) return;
    const r = await api("/api/import_delete", { key: d.delimport });
    toast(`Removed ${r.removed} transaction${r.removed === 1 ? "" : "s"} from ${d.label}.`);
    renderHome();
  });
  const fillBtn = view.querySelector("#fill-balances");
  fillBtn.onclick = async e => {
    e.stopPropagation();  // the button sits inside the click-to-choose area
    const r = await api("/api/fill_balances", { month: st.month });
    toast(`Estimated ${r.filled} balance${r.filled === 1 ? "" : "s"}.${r.blank ? ` ${r.blank} left blank because there's no earlier balance to start from.` : ""}`);
    renderHome();
  };
  const folderBtn = view.querySelector("#import-folder");
  if (folderBtn) folderBtn.onclick = async e => {
    e.stopPropagation();  // the button sits inside the click-to-choose area
    folderBtn.disabled = true;
    const res = await api("/api/import_folder", { month });
    for (const r of res.results) await handleImportResult(r, {});
    showImportedMonth();
    route();
  };
  view.querySelectorAll("[data-noact]").forEach(cb => cb.onchange = async () => {
    await api("/api/no_activity", { month: st.month, account_id: cb.dataset.noact, value: cb.checked });
    renderHome();
  });
  view.querySelectorAll("[data-balance]").forEach(inp => inp.onchange = async () => {
    const raw = inp.value.replace(/[$,\s]/g, "");
    if (raw !== "" && isNaN(Number(raw))) { toast("Enter the balance as a number, like 12500.00", true); return; }
    await api("/api/balance", { month: st.month, account_id: inp.dataset.balance, amount: raw === "" ? null : Number(raw) });
    renderHome();
  });
  view.querySelector("#adj-form").onsubmit = async e => {
    e.preventDefault();
    const f = new FormData(e.target);
    const amt = Number(String(f.get("amount")).replace(/[$,\s]/g, ""));
    if (isNaN(amt)) { toast("Enter the amount as a number, like -25.00", true); return; }
    await api("/api/adjustment", { month: st.month, action: "add", description: f.get("description"), amount: amt });
    renderHome();
  };
  view.querySelectorAll("[data-deladj]").forEach(b => b.onclick = async () => {
    await api("/api/adjustment", { month: st.month, action: "delete", index: Number(b.dataset.deladj) });
    renderHome();
  });
}

// ---------------------------------------------------------------------------- review

function categoryOptions(t, opts) {
  const sel = v => (v === t.category ? "selected" : "");
  if (t.locked) return opts.income.map(c => `<option ${sel(c)}>${c}</option>`).join("");
  const moneyIn = t.amount > 0;
  const card = t.account_type === "Credit card";
  // A row filed under a category since removed still shows it, so its menu doesn't jump to another one.
  const list = opts.categories.includes(t.category) || t.category === "Transfer" || opts.income.includes(t.category) || !t.category
    ? opts.categories : [...opts.categories, t.category];
  const cats = list.map(c => `<option value="${esc(c)}" ${sel(c)}>${moneyIn ? (card ? "Refund: " : "Reimbursement: ") : ""}${esc(c)}</option>`).join("");
  const income = opts.income.map(c => `<option ${sel(c)}>${c}</option>`).join("");
  const transfer = `<option value="Transfer" ${sel("Transfer")}>Transfer (not counted)</option>`;
  if (!moneyIn) return cats + transfer;
  return card ? cats + transfer + income : income + `<optgroup label="Mark as reimbursement">${cats}</optgroup>` + transfer;
}

// In Needs review, rows from the same merchant (same kind, same direction) collapse into one row
// with one category menu and one Confirm for all of them.
// The company a row belongs to: the first word of its merchant ("AMAZON MKTPLACE PMTS" -> "AMAZON"), or the
// first two when the first is too short or common to tell companies apart ("THE HOME DEPOT", "CVS PHARMACY").
// Venmo rows are people, so the whole name is kept ("JORDAN LEE" isn't grouped with another Jordan).
const TOO_GENERIC = new Set(["THE", "A", "AN", "LE", "LA", "LOS", "EL", "SAN", "SAINT", "ST", "NEW", "CAPITAL", "MY"]);
function companyOf(t) {
  if (!t.merchant) return t.id;
  if (t.account_type === "Payment app") return t.merchant.toUpperCase();
  const words = t.merchant.toUpperCase().split(/[^A-Z0-9&']+/).filter(Boolean);  // "AMAZON.COM" -> AMAZON
  const first = words[0] || "";
  return first.length <= 3 || TOO_GENERIC.has(first) || /\d/.test(first) ? words.slice(0, 2).join(" ") : first;
}

function groupKey(t) {
  return [t.review, companyOf(t), t.amount > 0 ? "in" : "out", t.locked].join("|");
}

function groupRows(rows) {
  if (reviewFilter !== "review") return rows.map(t => [t]);
  const groups = new Map();
  for (const t of rows) {
    const key = groupKey(t);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(t);
  }
  return [...groups.values()];
}

function rowHtml(g, opts) {
  const t = g[0];
  const ids = g.map(x => x.id).join(",");
  const many = g.length > 1;
  const key = groupKey(t);
  const open = many && expanded.has(key);
  const company = companyOf(t);
  // The group's category is the one most of its rows have; a mix shows as "Mixed" until confirmed.
  const counts = {};
  g.forEach(x => counts[x.category] = (counts[x.category] || 0) + 1);
  const groupCat = Object.keys(counts).sort((a, b) => counts[b] - counts[a])[0];
  const mixed = Object.keys(counts).length > 1;
  const total = g.reduce((s, x) => s + x.amount, 0);
  const dates = many ? `${shortDate(g[0].date)} – ${shortDate(g[g.length - 1].date)}` : shortDate(t.date);
  const accounts = [...new Set(g.map(x => x.account))].join(", ");
  const desc = many
    ? `<strong>${esc(company)}</strong> · ${g.length} transactions <button class="linkbtn" data-toggle="${esc(key)}">${open ? "Hide" : "Show"} them</button>`
    : esc(t.description);
  const sub = t.merchant && t.review === "new_merchant"
    ? `<div class="merchant">${many ? "" : `Merchant: ${esc(t.merchant)}`}${t.bank_category ? `${many ? "" : " · "}bank says ${esc(t.bank_category)}` : ""}</div>` : "";
  const status = t.review
    ? `<span class="badge ${t.review}">${t.review === "new_merchant" ? "New merchant" : "Money in"}</span>
       <button class="btn small" data-confirm="${ids}" ${many && t.review === "new_merchant" ? `data-company="${esc(company)}" data-groupcat="${esc(groupCat)}"` : ""}>${many ? `Confirm all ${g.length}` : "Confirm"}</button>`
    : t.auto ? '<span class="badge auto">Auto</span>' : "";
  let html = `<tr class="${many ? "grouprow" : ""}">
    <td class="datecol">${dates}</td>
    <td class="desc">${desc}${sub}</td>
    <td class="acctcol small">${esc(accounts)}</td>
    <td class="amt ${total > 0 ? "in" : ""}">${money(Math.round(total * 100) / 100)}</td>
    <td><select data-cat="${ids}" aria-label="Category">${mixed ? '<option selected disabled value="">Mixed</option>' : ""}${categoryOptions({ ...t, category: mixed ? "" : t.category }, opts)}</select></td>
    <td><div class="status">${status}</div></td></tr>`;
  if (open) {
    // Each row in an open group has its own menu, so one can be filed differently before confirming the group.
    html += g.map(x => `<tr class="childrow"><td class="datecol">${shortDate(x.date)}</td><td class="desc">${esc(x.description)}</td>
      <td class="acctcol small">${esc(x.account)}</td><td class="amt ${x.amount > 0 ? "in" : ""}">${money(x.amount)}</td>
      <td><select data-cat="${x.id}" aria-label="Category for this one">${categoryOptions(x, opts)}</select></td>
      <td>${x.category !== groupCat ? '<span class="badge auto">Different</span>' : ""}</td></tr>`).join("");
  }
  return html;
}

// Click a column heading to sort by it; click again to reverse.
let reviewSort = { key: "date", dir: 1 };
const SORT_KEYS = {
  date: g => g[0].date,
  description: g => (g.length > 1 ? companyOf(g[0]) : g[0].description).toLowerCase(),
  account: g => [...new Set(g.map(t => t.account))].join(", ").toLowerCase(),
  amount: g => g.reduce((s, t) => s + t.amount, 0),
  category: g => g[0].category.toLowerCase(),
};

function sortGroups(groups) {
  const key = SORT_KEYS[reviewSort.key];
  return groups.slice().sort((a, b) => {
    const x = key(a), y = key(b);
    return (x < y ? -1 : x > y ? 1 : 0) * reviewSort.dir || (a[0].date < b[0].date ? -1 : 1);
  });
}

function sortHeader(key, label, cls = "") {
  const on = reviewSort.key === key;
  return `<th class="${cls} sortable ${on ? "sorted" : ""}" data-sort="${key}" aria-sort="${on ? (reviewSort.dir > 0 ? "ascending" : "descending") : "none"}"
    style="${cls === "num" ? "text-align:right" : ""}">${label}<span class="arrow">${on ? (reviewSort.dir > 0 ? " ▲" : " ▼") : ""}</span></th>`;
}

function matchesFilter(t, opts) {
  if (reviewFilter === "review" && !t.review) return false;
  if (reviewFilter === "spending" && !opts.categories.includes(t.category)) return false;
  if (reviewFilter === "income" && !t.category.startsWith("Income")) return false;
  if (reviewFilter === "transfers" && t.category !== "Transfer") return false;
  if (reviewSearch) {
    const q = reviewSearch.toLowerCase();
    return (t.description + " " + t.merchant + " " + t.account + " " + t.category).toLowerCase().includes(q);
  }
  return true;
}

async function renderReview() {
  const st = await api(`/api/state?month=${month || ""}`);
  month = st.month;
  const data = await api(`/api/transactions?month=${month}`);
  const s = data.summary;
  const rows = data.transactions.filter(t => matchesFilter(t, data.options));
  const needCount = data.transactions.filter(t => t.review).length;
  const filterBtn = (key, label) => `<button class="f ${reviewFilter === key ? "on" : ""}" data-filter="${key}">${label}</button>`;
  const elsewhere = Object.entries(data.review_elsewhere);

  view.innerHTML = `
    ${monthBar(st)}
    <div class="totals">
      <div class="total"><div class="label">Earned</div><div class="value">${money(s.earned)}</div></div>
      <div class="total"><div class="label">Spent</div><div class="value">${money(s.spent)}</div></div>
      <div class="total net ${s.net >= 0 ? "pos" : "neg"}"><div class="label">Net</div><div class="value">${money(s.net)}</div></div>
    </div>
    ${elsewhere.length ? `<p class="elsewhere">Also waiting for review: ${elsewhere.map(([k, n]) =>
      `<a href="#review" data-goto="${k}">${esc(st.months.find(m => m.key === k)?.label || k)} (${n})</a>`).join(", ")}</p>` : ""}
    <div class="filters">
      ${filterBtn("review", `Needs review (${needCount})`)}${filterBtn("all", "All")}${filterBtn("spending", "Spending")}
      ${filterBtn("income", "Income")}${filterBtn("transfers", "Transfers")}
      ${reviewFilter === "review" && rows.length ? `<button class="btn small" id="confirm-all">Confirm everything shown (${rows.length})</button>` : ""}
      <input type="search" id="search" placeholder="Search" value="${esc(reviewSearch)}">
    </div>
    ${rows.length ? `<table class="tx"><thead><tr>${sortHeader("date", "Date", "datecol")}${sortHeader("description", "Description")}
      ${sortHeader("account", "Card / account", "acctcol")}${sortHeader("amount", "Amount", "num")}${sortHeader("category", "Category")}<th></th></tr></thead><tbody>
      ${sortGroups(groupRows(rows)).map(g => rowHtml(g, data.options)).join("")}</tbody></table>`
      : `<div class="card empty">${reviewFilter === "review" ? "Nothing needs review this month." : "No transactions to show."}</div>`}
    <div class="savebar">
      <span class="muted small">${data.files_to_trash ? `Saving zips the ${data.files_to_trash} imported file${data.files_to_trash === 1 ? "" : "s"} into Household Budgeter/Imported Files and moves the originals to the Trash.` : ""}</span>
      <button class="btn primary" id="save">Save to Numbers</button>
    </div>`;

  wireMonthBar(st, renderReview);
  view.querySelectorAll("[data-goto]").forEach(a => a.onclick = e => { e.preventDefault(); month = a.dataset.goto; remember(); renderReview(); });
  view.querySelectorAll("[data-filter]").forEach(b => b.onclick = () => { reviewFilter = b.dataset.filter; renderReview(); });
  const search = view.querySelector("#search");
  search.oninput = () => { reviewSearch = search.value; clearTimeout(search._t); search._t = setTimeout(async () => { await renderReview(); const s2 = view.querySelector("#search"); s2.focus(); s2.setSelectionRange(s2.value.length, s2.value.length); }, 250); };

  view.querySelectorAll("[data-sort]").forEach(th => th.onclick = () => {
    const key = th.dataset.sort;
    reviewSort = { key, dir: reviewSort.key === key ? -reviewSort.dir : 1 };
    renderReview();
  });
  view.querySelectorAll("[data-toggle]").forEach(b => b.onclick = () => {
    const k = b.dataset.toggle;
    expanded.has(k) ? expanded.delete(k) : expanded.add(k);
    renderReview();
  });
  view.querySelectorAll("[data-cat]").forEach(sel => sel.onchange = async () => {
    const ids = sel.dataset.cat.split(",");
    const t = data.transactions.find(x => x.id === ids[0]);
    let always = false;
    if (!t.review && t.auto && t.merchant && !(t.amount > 0 && t.account_type !== "Credit card")) {
      always = await askJustThisOne(t.merchant, sel.value);
      if (always === null) { renderReview(); return; }
    }
    const r = await api("/api/category", { ids, category: sel.value, always });
    if (always && r.changed > 1) toast(`Updated ${r.changed} transactions from ${t.merchant}.`);
    renderReview();
  });
  view.querySelectorAll("[data-confirm]").forEach(b => b.onclick = async () => {
    const body = { ids: b.dataset.confirm.split(",") };
    if (b.dataset.company) body.rule = { pattern: b.dataset.company, category: b.dataset.groupcat };
    const r = await api("/api/confirm", body);
    if (r.confirmed > 1) toast(`Confirmed ${r.confirmed} transactions.`);
    renderReview();
  });
  const all = view.querySelector("#confirm-all");
  if (all) all.onclick = async () => {
    const r = await api("/api/confirm", { ids: rows.map(t => t.id) });
    toast(`Confirmed ${r.confirmed} transactions.`);
    renderReview();
  };
  view.querySelector("#save").onclick = async e => {
    const btn = e.target;
    btn.disabled = true; btn.textContent = "Saving… (Numbers opens for a moment)";
    try {
      const r = await api("/api/save", {});
      r.messages.forEach(m => toast(m));
    } finally { renderReview(); }
  };
}

// ---------------------------------------------------------------------------- settings

async function renderSettings() {
  const s = await api("/api/settings");
  const ruleCats = [...s.options.categories, "Transfer"];
  view.innerHTML = `
    <div class="settings-nav">
      <a class="btn small" href="#settings" data-jump="people">People</a>
      <a class="btn small" href="#settings" data-jump="accounts">Accounts</a>
      <a class="btn small" href="#settings" data-jump="categories">Categories</a>
      <a class="btn small" href="#settings" data-jump="rules">Category rules</a>
      <a class="btn small" href="#settings" data-jump="formats">Bank formats</a>
      <a class="btn small" href="#settings" data-jump="tracking">Tracking start</a>
    </div>
    ${peopleSection(s)}
    <section class="section card" id="accounts">
      <h2>Accounts</h2>
      ${groupBySwitch()}
      <p class="muted small">Drag an account by its handle to reorder it within its section.</p>
      ${settingsSections(s).map(([title, list]) => `<h3 style="margin:12px 0 4px">${esc(title)}</h3><div class="acct-section">${list.map(a => `
        <div class="list-row clickable ${a.status === "Closed" ? "closed" : ""}" data-acct="${a.id}" draggable="true">
          <div><span class="drag-handle" aria-hidden="true" title="Drag to reorder">⠿</span><strong>${esc(a.name)}</strong> <span class="muted small">${esc(homeGroupBy === "bank" ? a.owner_label : a.bank)}${a.group === "Joint" && homeGroupBy !== "bank" ? " · " + esc(a.owner_label) : ""} · ${esc(a.type)}${a.cards.length ? " · cards " + a.cards.map(c => esc(c.last4)).join(", ") : ""}${a.status === "Closed" ? " · Closed" : ""}${a.type === "Savings" && a.import_csv ? " · Import CSVs on" : ""}</span></div>
          <span class="row-actions">
            <span class="muted small">Edit</span>
            ${a.status === "Closed" ? `<button class="btn small" data-reopen="${a.id}">Reopen</button>`
              : `<button class="btn small danger" data-remove="${a.id}">Remove</button>`}</span></div>`).join("")}</div>`).join("")}
      <div style="margin-top:12px"><button class="btn" id="add-acct">Add account</button></div>
    </section>
    <section class="section card" id="categories">
      <h2>Categories</h2>
      <p class="muted small">Removing a category hides it from this month on. Earlier months keep it, so their totals don't change. Its rules, and anything still waiting for review, move to Other.</p>
      ${s.categories.map(c => `<div class="list-row ${c.removed_from ? "closed" : ""}">
        <div><i class="cat-swatch" style="background:#${c.color}"></i><strong>${esc(c.name)}</strong>
          <span class="muted small">${c.used} transaction${c.used === 1 ? "" : "s"}${c.removed_label ? ` · removed from ${esc(c.removed_label)} on` : ""}</span></div>
        ${c.name === "Other" ? '<span class="muted small">Always kept</span>'
          : c.removed_from ? `<button class="btn small" data-catrestore="${esc(c.name)}">Restore</button>`
          : `<button class="btn small danger" data-catremove="${esc(c.name)}">Remove</button>`}</div>`).join("")}
      <form class="row-form" id="cat-form" style="margin-top:10px">
        <input name="name" placeholder="New category, e.g. Gifts" required>
        <button class="btn">Add category</button>
      </form>
    </section>
    <section class="section card" id="rules">
      <h2>Category rules</h2>
      <p class="muted small">Merchants and Venmo people the app has learned. A merchant rule matches any description containing its text.</p>
      <table class="tx rules"><thead><tr><th>Merchant or person</th><th>Kind</th><th>Category</th><th></th></tr></thead><tbody>
      ${s.rules.map((r, i) => `<tr><td><input data-rule="${i}" data-k="pattern" value="${esc(r.pattern)}"></td>
        <td><select data-rule="${i}" data-k="kind"><option value="merchant" ${r.kind !== "person" ? "selected" : ""}>Merchant</option><option value="person" ${r.kind === "person" ? "selected" : ""}>Venmo person</option></select></td>
        <td><select data-rule="${i}" data-k="category">${ruleCats.map(c => `<option ${c === r.category ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></td>
        <td><button class="btn small danger" data-delrule="${i}">Remove</button></td></tr>`).join("")}
      </tbody></table>
      <form class="row-form" id="rule-form" style="margin-top:10px">
        <input name="pattern" placeholder="Merchant, e.g. HEB" required>
        <select name="kind"><option value="merchant">Merchant</option><option value="person">Venmo person</option></select>
        <select name="category">${ruleCats.map(c => `<option>${esc(c)}</option>`).join("")}</select>
        <button class="btn">Add rule</button>
      </form>
    </section>
    <section class="section card" id="formats">
      <h2>Bank formats</h2>
      <p class="muted small">The app reads these banks' CSVs on its own: ${s.built_in.map(esc).join(", ")}.
        For any other bank, drop its CSV on the home screen and the app asks which column holds what.</p>
      ${s.formats.map(f => `<div class="list-row"><div><strong>${esc(f.name)}</strong>
        <span class="muted small">date: ${esc(f.date)} · description: ${esc(f.description)} · ${f.amount ? `amount: ${esc(f.amount)} (money out is ${f.money_out})` : `out: ${esc(f.debit || "none")}, in: ${esc(f.credit || "none")}`}${f.card ? " · card: " + esc(f.card) : ""}</span></div>
        <button class="btn small danger" data-delformat="${f.id}" data-name="${esc(f.name)}">Remove</button></div>`).join("") || '<p class="muted small">No custom formats yet.</p>'}
    </section>
    <section class="section card" id="tracking">
      <h2>Tracking start</h2>
      <p class="muted small">Transactions before this month are left out when you import.</p>
      <div class="row-form"><select id="start-month">${startMonthOptions(s)}</select></div>
    </section>
`;

  view.querySelectorAll("[data-jump]").forEach(a => a.onclick = e => { e.preventDefault(); document.getElementById(a.dataset.jump).scrollIntoView({ behavior: "smooth" }); });
  view.querySelectorAll("[data-acct]").forEach(r => r.onclick = () => editAccount(s, s.accounts.find(a => a.id === r.dataset.acct)));
  view.querySelector("#add-acct").onclick = () => editAccount(s, null);
  wireGroupBySwitch(renderSettings);
  wireAccountDrag();
  view.querySelectorAll("[data-remove]").forEach(b => b.onclick = e => {
    e.stopPropagation();  // the row itself opens the edit form
    removeAccount(s, s.accounts.find(a => a.id === b.dataset.remove));
  });
  view.querySelectorAll("[data-reopen]").forEach(b => b.onclick = async e => {
    e.stopPropagation();
    const a = s.accounts.find(x => x.id === b.dataset.reopen);
    await api("/api/account", { account: { ...a, status: "Open" } });
    toast(`${a.name} is open again.`); renderSettings();
  });
  wirePeople(renderSettings);
  view.querySelectorAll("[data-delformat]").forEach(b => b.onclick = async () => {
    if (!confirm(`Remove the ${b.dataset.name} format? Files already imported stay. Its CSVs will need setting up again.`)) return;
    await api("/api/format", { id: b.dataset.delformat, delete: true }); renderSettings();
  });
  view.querySelector("#start-month").onchange = async e => {
    await api("/api/setup", { action: "start_month", month: e.target.value });
    toast(`Tracking starts ${e.target.selectedOptions[0].textContent}.`);
  };
  view.querySelectorAll("[data-rule]").forEach(el => el.onchange = async () => {
    const i = Number(el.dataset.rule);
    const get = k => view.querySelector(`[data-rule="${i}"][data-k="${k}"]`).value;
    await api("/api/rule", { index: i, pattern: get("pattern"), kind: get("kind"), category: get("category") });
    toast("Rule saved.");
  });
  view.querySelectorAll("[data-delrule]").forEach(b => b.onclick = async () => {
    await api("/api/rule", { index: Number(b.dataset.delrule), delete: true }); renderSettings();
  });
  view.querySelector("#cat-form").onsubmit = async e => {
    e.preventDefault();
    const name = new FormData(e.target).get("name");
    await api("/api/category_change", { action: "add", name });
    toast(`Added ${name}. It's in the category menus now.`); renderSettings();
  };
  view.querySelectorAll("[data-catremove]").forEach(b => b.onclick = async () => {
    const name = b.dataset.catremove;
    if (!confirm(`Remove ${name} from this month on?\n\nEarlier months keep it. Rules for ${name}, and anything still waiting for review, will go to Other. You can restore it later.`)) return;
    await api("/api/category_change", { action: "remove", name });
    toast(`${name} removed from this month on.`); renderSettings();
  });
  view.querySelectorAll("[data-catrestore]").forEach(b => b.onclick = async () => {
    await api("/api/category_change", { action: "restore", name: b.dataset.catrestore });
    toast(`${b.dataset.catrestore} restored.`); renderSettings();
  });
  view.querySelector("#rule-form").onsubmit = async e => {
    e.preventDefault(); const f = new FormData(e.target);
    await api("/api/rule", { pattern: f.get("pattern"), kind: f.get("kind"), category: f.get("category") }); renderSettings();
  };
}

// People: each person's name and the employers whose deposits count as their income.
function peopleSection(s) {
  return `<section class="section card" id="people">
    <h2>People</h2>
    <p class="muted small">Everyone in the household who earns money or has an account. Deposits from a person's employers count as their income (paychecks and bonuses); separate employer names with commas. Other money in counts as Joint income.</p>
    ${s.people.map(p => `<div class="row-form person-row" data-person="${p.id}">
      <input data-p="name" value="${esc(p.name)}" aria-label="Name" style="width:160px">
      <input data-p="employers" value="${esc(p.employers.join(", "))}" placeholder="Employers, e.g. Acme Corp" aria-label="${esc(p.name)}'s employers">
      <button class="btn small" data-saveperson>Save</button>
      <button class="btn small danger" data-delperson>Remove</button></div>`).join("") || '<p class="muted small">No one added yet.</p>'}
    <form class="row-form" id="person-form" style="margin-top:10px">
      <input name="name" placeholder="Name" required style="width:160px">
      <input name="employers" placeholder="Employers (optional)">
      <button class="btn">Add person</button>
    </form>
  </section>`;
}

function wirePeople(rerender) {
  const employers = v => String(v).split(",").map(e => e.trim()).filter(Boolean);
  view.querySelectorAll("[data-person]").forEach(row => {
    const get = k => row.querySelector(`[data-p="${k}"]`).value;
    row.querySelector("[data-saveperson]").onclick = async () => {
      await api("/api/person", { action: "edit", id: row.dataset.person, name: get("name"), employers: employers(get("employers")) });
      toast("Saved."); rerender();
    };
    row.querySelector("[data-delperson]").onclick = async () => {
      if (!confirm(`Remove ${get("name")}?`)) return;
      await api("/api/person", { action: "delete", id: row.dataset.person }); rerender();
    };
  });
  view.querySelector("#person-form").onsubmit = async e => {
    e.preventDefault();
    const f = new FormData(e.target);
    await api("/api/person", { action: "add", name: f.get("name"), employers: employers(f.get("employers")) });
    rerender();
  };
}

function startMonthOptions(s) {
  return s.month_choices.map(m => `<option value="${m.key}" ${m.key === s.start_month ? "selected" : ""}>${esc(m.label)}</option>`).join("");
}

// The first-run screen: people, the month to start from, and accounts. Shown until Finish setup.
async function renderSetup() {
  const s = await api("/api/settings");
  const owned = p => s.accounts.filter(a => a.owners.length === 1 && a.owners[0] === p.id);
  const joint = s.accounts.filter(a => a.owners.length > 1);
  const acctList = list => list.map(a => `<div class="list-row clickable" data-acct="${a.id}"><div><strong>${esc(a.name)}</strong>
    <span class="muted small">${esc(a.bank)} · ${esc(a.type)}${a.owners.length > 1 ? " · " + esc(a.owner_label) : ""}</span></div><span class="muted small">Edit</span></div>`).join("");
  view.innerHTML = `
    <div class="card setup-intro">
      <h1>Welcome to Household Budgeter</h1>
      <p>Set up your household in three steps. Everything stays on this Mac, and you can change any of it later in Settings.</p>
    </div>
    <div class="setup-step"><span class="step-num">1</span>${peopleSection(s)}</div>
    <div class="setup-step"><span class="step-num">2</span><section class="section card">
      <h2>When should tracking start?</h2>
      <p class="muted small">Pick the first month to track. Transactions before it are left out when you import.</p>
      <div class="row-form"><select id="start-month">${startMonthOptions(s)}</select></div>
    </section></div>
    <div class="setup-step"><span class="step-num">3</span><section class="section card">
      <h2>Your accounts</h2>
      <p class="muted small">Add each checking, savings, credit card, CD, investment, and payment app (like Venmo) account, and who owns it.
        An account owned by two or more people is a joint account. You can also add accounts later.</p>
      ${s.people.length ? s.people.map(p => `<h3 style="margin:12px 0 4px">${esc(p.name)}</h3>${acctList(owned(p)) || '<div class="muted small">No accounts yet</div>'}`).join("")
        + (s.people.length > 1 ? `<h3 style="margin:12px 0 4px">Joint</h3>${acctList(joint) || '<div class="muted small">No joint accounts yet</div>'}` : "")
        : '<p class="muted small">Add a person first.</p>'}
      <div style="margin-top:12px"><button class="btn" id="add-acct" ${s.people.length ? "" : "disabled"}>Add account</button></div>
    </section></div>
    <div class="home-actions"><button class="btn primary" id="finish" ${s.people.length ? "" : "disabled"}>Finish setup</button></div>`;
  wirePeople(renderSetup);
  view.querySelector("#start-month").onchange = e => api("/api/setup", { action: "start_month", month: e.target.value });
  view.querySelector("#add-acct").onclick = () => editAccount(s, null, renderSetup);
  view.querySelectorAll("[data-acct]").forEach(r => r.onclick = () => editAccount(s, s.accounts.find(a => a.id === r.dataset.acct), renderSetup));
  view.querySelector("#finish").onclick = async () => {
    await api("/api/setup", { action: "start_month", month: view.querySelector("#start-month").value });
    await api("/api/setup", { action: "finish" });
    toast("You're set up. Drop your first CSVs below.");
    renderHome();
  };
}

// Drag to reorder: a row moves live within its own section; dropping saves that section's new order.
function wireAccountDrag() {
  let dragged = null;
  view.querySelectorAll(".acct-section [data-acct]").forEach(row => {
    row.addEventListener("dragstart", e => {
      dragged = row;
      row.classList.add("dragging");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", row.dataset.acct);
    });
    row.addEventListener("dragover", e => {
      if (!dragged || dragged === row || dragged.parentElement !== row.parentElement) return;
      e.preventDefault();
      e.stopPropagation();
      const box = row.getBoundingClientRect();
      row.parentElement.insertBefore(dragged, e.clientY < box.top + box.height / 2 ? row : row.nextSibling);
    });
    row.addEventListener("dragend", async () => {
      row.classList.remove("dragging");
      if (dragged !== row) return;
      dragged = null;
      const ids = [...row.parentElement.querySelectorAll("[data-acct]")].map(r => r.dataset.acct);
      await api("/api/account_order", { ids });
      const y = window.scrollY;
      await renderSettings();
      window.scrollTo(0, y);
    });
  });
}

// Remove = Close (hidden from the checklist, history kept) or Delete (gone, for accounts added by mistake).
function removeAccount(s, a, done = renderSettings) {
  const count = s.txn_counts[a.id] || 0;
  openModal(`<h3>Remove ${esc(a.name)}?</h3>
    <p><strong>Close</strong> hides it from the monthly checklist. Its past transactions and balances stay in the spreadsheet, and you can reopen it any time.</p>
    <p><strong>Delete</strong> removes it for good${count ? `, along with its ${count} imported transaction${count === 1 ? "" : "s"}` : ""}. Use it only for an account added by mistake.</p>
    <div class="modal-actions"><button class="btn" id="cancel">Cancel</button>
      <span><button class="btn danger" id="delete">Delete</button> <button class="btn primary" id="close">Close account</button></span></div>`);
  const box = document.getElementById("modal-box");
  box.querySelector("#cancel").onclick = closeModal;
  box.querySelector("#close").onclick = async () => {
    await api("/api/account", { account: { ...a, status: "Closed" } });
    closeModal(); toast(`${a.name} is closed.`); done();
  };
  box.querySelector("#delete").onclick = async () => {
    if (!confirm(`Delete ${a.name} for good? This can't be undone.`)) return;
    await api("/api/account_delete", { id: a.id });
    closeModal(); toast(`${a.name} deleted.`); done();
  };
}

function editAccount(s, a, done = renderSettings) {
  const isNew = !a;
  a = a || { bank: "", name: "", owners: s.people.length === 1 ? [s.people[0].id] : [], type: "Credit card", cards: [], status: "Open", import_csv: false };
  const count = isNew ? 0 : (s.txn_counts[a.id] || 0);
  const cardRow = c => `<div class="row-form"><input placeholder="Last 4" maxlength="4" data-c="last4" value="${esc(c.last4)}" style="width:80px">
    <input placeholder="Nickname (optional)" data-c="nickname" value="${esc(c.nickname)}"><button type="button" class="btn small danger" data-rmcard>Remove</button></div>`;
  openModal(`<h3>${isNew ? "Add account" : "Edit " + esc(a.name)}</h3>
    <div class="grid2">
      <div class="field"><label>Bank</label><input id="f-bank" value="${esc(a.bank)}"></div>
      <div class="field"><label>Name</label><input id="f-name" value="${esc(a.name)}"></div>
      <div class="field"><label>Type</label><select id="f-type">${s.types.map(t => `<option ${t === a.type ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      <div class="field"><label>Status</label><select id="f-status"><option ${a.status === "Open" ? "selected" : ""}>Open</option><option ${a.status === "Closed" ? "selected" : ""}>Closed</option></select></div>
      <div class="field" id="import-field"><label>CSV import</label><label class="noact" style="font-size:14px;color:inherit"><input type="checkbox" id="f-import" ${a.import_csv ? "checked" : ""}> Import CSVs for this savings account</label></div>
    </div>
    <div class="field"><label>Owned by (pick two or more for a joint account)</label><div class="owners">
      ${s.people.map(p => `<label class="noact" style="font-size:14px;color:inherit"><input type="checkbox" data-owner="${p.id}" ${(a.owners || []).includes(p.id) ? "checked" : ""}> ${esc(p.name)}</label>`).join("")}</div></div>
    <div class="field cards-edit"><label>Cards (last 4 digits and an optional nickname)</label><div id="cards">${a.cards.map(cardRow).join("")}</div>
      <div><button type="button" class="btn small" id="add-card">Add card</button></div></div>
    <div class="modal-actions">
      ${isNew ? "<span></span>" : `<button class="btn danger" id="del">Delete account</button>`}
      <span><button class="btn" id="cancel">Cancel</button> <button class="btn primary" id="save-acct">Save</button></span>
    </div>`);
  const box = document.getElementById("modal-box");
  const syncImport = () => { box.querySelector("#import-field").style.visibility = box.querySelector("#f-type").value === "Savings" ? "visible" : "hidden"; };
  syncImport();
  box.querySelector("#f-type").onchange = syncImport;
  const wireCards = () => box.querySelectorAll("[data-rmcard]").forEach(b => b.onclick = () => b.parentElement.remove());
  wireCards();
  box.querySelector("#add-card").onclick = () => { box.querySelector("#cards").insertAdjacentHTML("beforeend", cardRow({ last4: "", nickname: "" })); wireCards(); };
  box.querySelector("#cancel").onclick = closeModal;
  box.querySelector("#save-acct").onclick = async () => {
    const name = box.querySelector("#f-name").value.trim();
    if (!name) { toast("Give the account a name.", true); return; }
    const cards = [...box.querySelectorAll("#cards .row-form")].map(r => ({ last4: r.querySelector('[data-c="last4"]').value, nickname: r.querySelector('[data-c="nickname"]').value }));
    const type = box.querySelector("#f-type").value;
    const owners = [...box.querySelectorAll("[data-owner]:checked")].map(c => c.dataset.owner);
    if (!owners.length) { toast("Pick who owns the account.", true); return; }
    await api("/api/account", { account: { ...a, bank: box.querySelector("#f-bank").value.trim(), name, owners,
      type, status: box.querySelector("#f-status").value, import_csv: type === "Savings" && box.querySelector("#f-import").checked, cards } });
    closeModal(); toast("Account saved."); done();
  };
  const del = box.querySelector("#del");
  if (del) del.onclick = async () => {
    const msg = count ? `Delete ${a.name} and its ${count} imported transactions? Delete is only for accounts added by mistake. To stop tracking a real account, set its status to Closed instead.`
      : `Delete ${a.name}? Delete is only for accounts added by mistake.`;
    if (!confirm(msg)) return;
    await api("/api/account_delete", { id: a.id }); closeModal(); toast("Account deleted."); done();
  };
}

// ---------------------------------------------------------------------------- spreadsheet

let sheetName = null;  // the tab open on the Spreadsheet screen

function cellText(v, fmt) {
  if (v === null || v === undefined || v === "") return "";
  if (fmt === "money" && typeof v === "number") return money(v);
  if (fmt === "percent" && typeof v === "number") return Math.round(v * 100) + "%";
  return esc(v);
}

// The Transactions table on month tabs can be sorted by clicking a heading (the Numbers file keeps date order).
let ssSort = { col: 0, dir: 1 };

function sheetTable(t) {
  const fill = {};
  t.fills.forEach(([r, c, color]) => fill[r + "," + c] = color);
  const titleStyle = t.title_color ? ` style="background:#${t.title_color}"` : "";
  const sortable = t.title === "Transactions" && t.rows.length > 1;
  let order = t.rows.map((_, r) => r);  // rows come in date order, so the date column sorts by position
  if (sortable && ssSort.col > 0) {
    const val = r => { const v = t.rows[r][ssSort.col]; return typeof v === "number" ? v : String(v ?? "").toLowerCase(); };
    order.sort((a, b) => (val(a) < val(b) ? -1 : val(a) > val(b) ? 1 : a - b) * ssSort.dir);
  } else if (sortable && ssSort.dir < 0) {
    order.reverse();
  }
  const head = (h, c) => {
    if (!sortable) return `<th style="background:#${t.header_color}">${esc(h)}</th>`;
    const on = ssSort.col === c;
    return `<th class="sortable ${on ? "sorted" : ""}" data-sscol="${c}" style="background:#${t.header_color}">${esc(h)}<span class="arrow">${on ? (ssSort.dir > 0 ? " ▲" : " ▼") : ""}</span></th>`;
  };
  return `<div class="ss-block">
    <div class="ss-title"${titleStyle}>${esc(t.title)}</div>
    <div class="ss-scroll"><table class="ss-table"><thead><tr>${t.headers.map(head).join("")}</tr></thead><tbody>
    ${order.map(r => [t.rows[r], r]).map(([row, r]) => `<tr class="${t.bold_rows.includes(r) ? "bold" : ""}">${row.map((v, c) => {
      const fmt = t.formats[c];
      const bg = fill[r + "," + c] ? ` style="background:#${fill[r + "," + c]}"` : "";
      return `<td class="${fmt ? "num" : ""}"${bg}>${cellText(v, fmt)}</td>`;
    }).join("")}</tr>`).join("")}</tbody></table></div></div>`;
}

// Charts are drawn as SVG from the same rows as the table above them, in the same colors as Numbers.
function niceTicks(lo, hi) {
  if (lo === hi) hi = lo + 100;  // nothing to show yet: a plain $0-$100 scale
  const raw = (hi - lo) / 4, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw);
  const ticks = [];
  for (let v = Math.floor(lo / step) * step; v <= hi + step * 0.001; v += step) ticks.push(Math.round(v * 100) / 100);
  if (ticks[ticks.length - 1] < hi) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}

function axisMoney(v, step) {
  const a = Math.abs(v);
  // Shorten to "K" only when the ticks are whole thousands apart, so close values stay distinguishable.
  const s = a >= 10000 && step >= 1000 && step % 1000 === 0 ? "$" + Math.round(a / 1000) + "K" : "$" + a.toLocaleString("en-US");
  return v < 0 ? "-" + s : s;
}

// Spending by category as a donut: hover a slice or a legend row to see its amount and share.
let pieColumn = 0;  // which year (column of the table) the pie shows; 0 = newest

function sheetPie(ch) {
  const cols = ch.columns || [ch.series[0].name];
  const col = Math.min(pieColumn, cols.length - 1);
  const values = (ch.by_column ? ch.by_column[col] : ch.series[0].values).map(v => (typeof v === "number" && v > 0 ? v : 0));
  const total = values.reduce((a, b) => a + b, 0);
  const R = 110, r = 64, C = 130;
  let angle = -Math.PI / 2, slices = "";
  values.forEach((v, i) => {
    if (!v) return;
    const a2 = angle + (v / total) * Math.PI * 2;
    const large = a2 - angle > Math.PI ? 1 : 0;
    const p = (rad, a) => `${C + rad * Math.cos(a)},${C + rad * Math.sin(a)}`;
    const d = values.filter(Boolean).length === 1
      ? `M${C - R},${C} a${R},${R} 0 1,0 ${2 * R},0 a${R},${R} 0 1,0 ${-2 * R},0 M${C - r},${C} a${r},${r} 0 1,1 ${2 * r},0 a${r},${r} 0 1,1 ${-2 * r},0`
      : `M${p(R, angle)} A${R},${R} 0 ${large} 1 ${p(R, a2)} L${p(r, a2)} A${r},${r} 0 ${large} 0 ${p(r, angle)} Z`;
    const pct = Math.round((v / total) * 1000) / 10;
    slices += `<path d="${d}" fill="#${ch.colors[i]}" stroke="#fff" stroke-width="2" fill-rule="evenodd" class="ss-slice"
      data-slice="${i}" data-tip="${esc(ch.labels[i])}: ${money(v)} (${pct}%)"/>`;
    angle = a2;
  });
  const legend = ch.labels.map((name, i) => values[i] ? `<li data-slice="${i}"><i style="background:#${ch.colors[i]}"></i>
    <span class="nm">${esc(name)}</span><span class="amt">${money(values[i])}</span><span class="pct">${Math.round((values[i] / total) * 100)}%</span></li>` : "").join("");
  const switcher = cols.length > 1 ? `<div class="ss-piecols">${cols.map((c, i) =>
    `<button class="f ${i === col ? "on" : ""}" data-piecol="${i}">${esc(c)}</button>`).join("")}</div>` : "";
  return `<figure class="ss-chart wide ss-pie"><figcaption>Spending by category, ${esc(cols[col])}</figcaption>${switcher}
    ${total ? `<div class="ss-pie-body"><svg viewBox="0 0 260 260" role="img" aria-label="Spending by category, ${esc(cols[col])}">${slices}
      <text x="${C}" y="${C - 4}" text-anchor="middle" class="ss-pie-total">${money(total)}</text>
      <text x="${C}" y="${C + 16}" text-anchor="middle" class="ss-axis">spent</text></svg>
      <ul class="ss-pie-legend">${legend}</ul></div>` : '<p class="muted small">No spending yet.</p>'}</figure>`;
}

function sheetChart(ch) {
  if (ch.kind === "pie") return sheetPie(ch);
  const W = ch.size === "small" ? 300 : 420, H = ch.size === "small" ? 170 : 240;
  const m = { l: 56, r: 12, t: 8, b: 26 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  const n = ch.labels.length;
  const num = v => (typeof v === "number" ? v : 0);
  let lo = 0, hi = 0;
  if (ch.kind === "stacked") {
    ch.labels.forEach((_, i) => { hi = Math.max(hi, ch.series.reduce((s, x) => s + Math.max(0, num(x.values[i])), 0)); });
  } else {
    ch.series.forEach(s => s.values.forEach(v => { if (typeof v === "number") { lo = Math.min(lo, v); hi = Math.max(hi, v); } }));
    if (ch.kind === "line") {
      const vals = ch.series.flatMap(s => s.values.filter(v => typeof v === "number"));
      if (vals.length) { lo = Math.min(...vals); hi = Math.max(...vals); const pad = (hi - lo) * 0.1 || Math.abs(hi) * 0.05 || 1; lo -= pad; hi += pad; }
    }
  }
  const ticks = niceTicks(lo, hi);
  const y0 = ticks[0], y1 = ticks[ticks.length - 1];
  const y = v => m.t + ph - (v - y0) / (y1 - y0) * ph;
  const band = pw / Math.max(n, 1), bw = Math.min(24, band * 0.6);
  const x = i => m.l + band * i + band / 2;
  let marks = "";
  const tip = (label, name, v) => `data-tip="${esc(label)}${name ? " · " + esc(name) : ""}: ${money(num(v))}"`;
  // A bar from the zero line (yBase) to its value (yEnd): square at the baseline, 4px rounded at the value end.
  const bar = (cx, yBase, yEnd, color, attrs) => {
    const h = Math.abs(yBase - yEnd);
    if (h < 0.5) return "";
    const r = Math.min(4, h / 2, bw / 2), d = yEnd < yBase ? 1 : -1, l = cx - bw / 2, rt = cx + bw / 2;
    return `<path d="M${l},${yBase} V${yEnd + d * r} Q${l},${yEnd} ${l + r},${yEnd} H${rt - r} Q${rt},${yEnd} ${rt},${yEnd + d * r} V${yBase} Z" fill="#${color}" ${attrs}/>`;
  };
  if (ch.kind === "line") {
    ch.series.forEach(s => {
      const pts = s.values.map((v, i) => typeof v === "number" ? [x(i), y(v), v, i] : null).filter(Boolean);
      if (pts.length > 1) marks += `<polyline points="${pts.map(p => p[0] + "," + p[1]).join(" ")}" fill="none" stroke="#${s.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
      pts.forEach(p => { marks += `<circle cx="${p[0]}" cy="${p[1]}" r="4.5" fill="#${s.color}" stroke="var(--card)" stroke-width="2" ${tip(ch.labels[p[3]], "", p[2])}/>`; });
    });
  } else if (ch.kind === "stacked") {
    ch.labels.forEach((label, i) => {
      let base = 0;
      ch.series.forEach(s => {
        const v = Math.max(0, num(s.values[i]));
        if (!v) return;
        const bottom = y(base) - (base ? 1 : 0), top = y(base + v) + 1;  // 2px surface gap between segments
        marks += `<rect x="${x(i) - bw / 2}" y="${top}" width="${bw}" height="${Math.max(0, bottom - top)}" fill="#${s.color}" ${tip(label, s.name, v)}/>`;
        base += v;
      });
    });
  } else {
    const s = ch.series[0];
    s.values.forEach((v, i) => {
      if (typeof v !== "number" || !v) return;
      marks += bar(x(i), y(0), y(v), s.color, tip(ch.labels[i], "", v));
    });
  }
  const grid = ticks.map(t => `<line x1="${m.l}" x2="${W - m.r}" y1="${y(t)}" y2="${y(t)}" class="ss-grid${t === 0 ? " zero" : ""}"/>
    <text x="${m.l - 6}" y="${y(t) + 4}" class="ss-axis" text-anchor="end">${axisMoney(t, ticks[1] - ticks[0])}</text>`).join("");
  const xl = ch.labels.map((l, i) => `<text x="${x(i)}" y="${H - 8}" class="ss-axis" text-anchor="middle">${esc(l)}</text>`).join("");
  const legend = ch.legend ? `<div class="ss-legend">${ch.series.map(s => `<span><i style="background:#${s.color}"></i>${esc(s.name)}</span>`).join("")}</div>` : "";
  return `<figure class="ss-chart ${ch.size}"><figcaption>${esc(ch.title)}</figcaption>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(ch.title)}">${grid}${marks}${xl}</svg>${legend}</figure>`;
}

async function renderSheet() {
  const data = await api("/api/spreadsheet");
  const sheets = data.sheets;
  const sh = sheets.find(s => s.name === sheetName) || sheets[0];
  sheetName = sh.name;
  const h = sh.headline;
  view.innerHTML = `
    <p class="muted small ss-note">This is what Household Budget.numbers shows, built from the app's data right now. Click <strong>Save to Numbers</strong> on the Review screen to update the file itself.</p>
    <div class="ss-tabs" role="tablist">${sheets.map(s => `<button role="tab" class="ss-tab ${s.name === sh.name ? "on" : ""} ${s.name.startsWith("Overall") ? "overall" : ""}"
      aria-selected="${s.name === sh.name}" data-sheet="${esc(s.name)}">${esc(s.name)}</button>`).join("")}</div>
    <div class="card ss-sheet">
      ${sh.title ? `<h1 class="ss-h1">${esc(sh.title)}</h1>` : ""}
      ${h ? `<div class="ss-headline">${esc(h.label)} <strong class="${h.carried ? "carried" : ""}">${h.value === null ? "" : money(h.value)}</strong> <span class="muted small">${esc(h.note)}</span></div>` : ""}
      ${sh.tables.map(sheetTable).join("")}
      ${sh.charts.length ? `<div class="ss-charts">${sh.charts.map(sheetChart).join("")}</div>` : ""}
    </div>
    <div id="ss-tip" class="ss-tip" hidden></div>`;
  view.querySelectorAll("[data-sheet]").forEach(b => b.onclick = () => { sheetName = b.dataset.sheet; renderSheet(); });
  view.querySelectorAll("[data-piecol]").forEach(b => b.onclick = () => { pieColumn = Number(b.dataset.piecol); renderSheet(); });
  view.querySelectorAll("[data-sscol]").forEach(th => th.onclick = () => {
    const col = Number(th.dataset.sscol);
    ssSort = { col, dir: ssSort.col === col ? -ssSort.dir : 1 };
    const y = window.scrollY;
    renderSheet().then(() => window.scrollTo(0, y));
  });
  // Hovering a slice or its legend row fades the other slices.
  view.querySelectorAll(".ss-pie [data-slice]").forEach(el => {
    const pie = el.closest(".ss-pie");
    el.addEventListener("mouseenter", () => pie.querySelectorAll("[data-slice]").forEach(x =>
      x.classList.toggle("dim", x.dataset.slice !== el.dataset.slice)));
    el.addEventListener("mouseleave", () => pie.querySelectorAll("[data-slice]").forEach(x => x.classList.remove("dim")));
  });
  const tipEl = view.querySelector("#ss-tip");
  view.querySelectorAll("[data-tip]").forEach(el => {
    el.addEventListener("mousemove", e => {
      tipEl.textContent = el.dataset.tip; tipEl.hidden = false;
      tipEl.style.left = e.clientX + 12 + "px"; tipEl.style.top = e.clientY - 28 + "px";
    });
    el.addEventListener("mouseleave", () => { tipEl.hidden = true; });
  });
}

// ---------------------------------------------------------------------------- routing

function route() {
  const screen = (location.hash || "#home").slice(1);
  document.querySelectorAll("[data-nav]").forEach(a => a.classList.toggle("active", a.dataset.nav === screen));
  ({ review: renderReview, settings: renderSettings, sheet: renderSheet }[screen] || renderHome)().catch(() => {});
}
window.addEventListener("hashchange", route);
document.getElementById("modal").addEventListener("click", e => { if (e.target.id === "modal") closeModal(); });
setInterval(() => fetch("/api/heartbeat", { method: "POST", body: "{}" }).catch(() => {}), 60000);
route();

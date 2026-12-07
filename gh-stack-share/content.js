// Adds a share button to GitHub's stacked-PR modal. Clicking copies a
// Slack-ready summary of the stack (rich HTML + plain-text fallback).

const STATUS_EMOJI = {
  merged: "\u{1F7E3}",
  approved: "\u2705",
  closed: "\u{1F534}",
  draft: "\u{1F4DD}",
  open: "\u{1F7E2}",
  none: "⚪",
};

const escapeHtml = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const escapeAttr = (s) => escapeHtml(s).replace(/"/g, "&quot;");

// "[MST-XXXXX]" / "(MST-XXXXX)" anywhere, or a leading "MST-XXXXX:" / "MST-XXXXX ".
// Bare keys mid-title stay, so names like "UTF-8" survive.
const JIRA_KEY = /\s*[[(][A-Z][A-Z0-9]+-\d+[\])]|^[A-Z][A-Z0-9]+-\d+:?\s+/g;
const stripJira = (title) => title.replace(JIRA_KEY, "").trim();

const label = (row) => row.title || row.branch || `#${row.number}`;
const diffFor = (row) => (row.diff ? ` +${row.diff.added.toLocaleString("en-US")} −${row.diff.deleted.toLocaleString("en-US")}` : "");

// Rows arrive top-of-stack first, matching the modal. A stack is linear, so
// indentation grows by one level per row.

/** Monospace tree for the plain-text flavor, where the glyphs line up. */
function indentFor(i) {
  return i === 0 ? "" : "    ".repeat(i - 1) + "└── ";
}

/**
 * The HTML flavor lands in proportional-font targets like Slack, where a
 * box-drawing connector and four spaces are different widths — so the step
 * between the first two rows reads differently from every other step. Indenting
 * with a single repeated character keeps it uniform.
 */
const HTML_INDENT = "&nbsp;".repeat(4);
const htmlIndentFor = (i) => HTML_INDENT.repeat(i);

function renderText(rows, heading, showNumbers) {
  const lines = [heading];
  rows.forEach((row, i) => {
    let line = `${indentFor(i)}${STATUS_EMOJI[row.status] || STATUS_EMOJI.none} ${label(row)}`;
    if (row.isTrunk) line += " (trunk)";
    if (row.number && showNumbers) line += ` #${row.number}`;
    line += diffFor(row);
    if (row.url) line += `  ·  ${row.url}`;
    lines.push(line);
  });
  return lines.join("\n");
}

function renderHtml(rows, heading, showNumbers) {
  const lines = [`<b>${escapeHtml(heading)}</b>`];
  rows.forEach((row, i) => {
    const name = escapeHtml(label(row));
    let line = htmlIndentFor(i) + `${STATUS_EMOJI[row.status] || STATUS_EMOJI.none} `;
    if (row.isTrunk) {
      line += `<i>${name} (trunk)</i>`;
    } else {
      const linked = row.url ? `<a href="${escapeAttr(row.url)}">${name}</a>` : name;
      line += row.number && showNumbers ? `${linked} <i>#${row.number}</i>` : linked;
      line += diffFor(row);
    }
    lines.push(line);
  });
  return lines.join("<br>\n");
}

function buildSummary(rows, heading, { showNumbers = false, stripJiraKeys = false } = {}) {
  if (stripJiraKeys) rows = rows.map((row) => ({ ...row, title: stripJira(row.title || "") }));
  return {
    text: renderText(rows, heading, showNumbers),
    html: renderHtml(rows, heading, showNumbers),
  };
}

// --- Settings ---------------------------------------------------------------
//
// Read eagerly and kept in sync, so the click handler stays synchronous and
// keeps its user activation for the clipboard write.

const settings = { includeTrunk: false, showPrNumbers: false, stripJiraKeys: true };

if (typeof chrome !== "undefined" && chrome.storage) {
  chrome.storage.sync.get(settings, (stored) => Object.assign(settings, stored));
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "sync") return;
    for (const [key, { newValue }] of Object.entries(changes)) settings[key] = newValue;
  });
}

// --- DOM scraping -----------------------------------------------------------
//
// The modal is Primer React with CSS-module class names like
// `StackState-module__overlayHeader__vrXgX` — the hash changes between
// deploys, so every selector matches on the readable part only.

const PR_META = /^#(\d+)\s*·\s*(\S+)$/; // "#3423 · fix/some-branch"
const HEADING = /^\s*Stack\s+#\d+\s*$/;

function findOverlay() {
  const title = document.querySelector('[class*="overlayHeaderTitle"]');
  if (!title || !HEADING.test(title.textContent || "")) return null;
  return title.closest('[class*="Overlay-Overlay"]');
}

function headingText(overlay) {
  const title = overlay.querySelector('[class*="overlayHeaderTitle"]');
  return title ? title.textContent.trim() : "Stack";
}

// State comes from the icon: its aria-label when GitHub sets one, else the class.
function statusFromIconClass(hint) {
  if (!hint || !hint.trim()) return "none";
  if (/\bMerged\b|fgColor-done|octicon-git-merge/.test(hint)) return "merged";
  if (/\bClosed\b|fgColor-closed|octicon-git-pull-request-closed/.test(hint)) return "closed";
  if (/\bDraft\b|octicon-git-pull-request-draft/.test(hint)) return "draft";
  if (/\bOpen\b|octicon-git-pull-request/.test(hint)) return "open";
  return "none";
}

const svgClass = (el) => (el ? String(el.className.baseVal || el.className || "") : "");

/** Reads the modal top-down: top of stack first, trunk last. */
function scrapeRows(overlay) {
  const rows = [];

  for (const li of overlay.querySelectorAll("li")) {
    if (/addToStackItem/.test(String(li.className))) continue;

    const iconEl = li.querySelector('[class*="octicon"]');
    // GitHub labels the state icon ("Open", "Merged", "Draft", "Closed");
    // the class name is the fallback when it doesn't.
    const iconHint = `${iconEl ? iconEl.getAttribute("aria-label") || "" : ""} ${svgClass(iconEl)}`;

    const branchChip = li.querySelector('[data-component="BranchName"], [class*="BranchName"]');
    if (branchChip && !li.querySelector('a[href*="/pull/"]')) {
      rows.push({
        number: "",
        branch: branchChip.textContent.trim(),
        title: "",
        url: "",
        status: "none",
        isTrunk: true,
      });
      continue;
    }

    const link = li.querySelector('a[href*="/pull/"]');
    const meta = PR_META.exec((li.querySelector('[data-component="ActionList.Description"]')?.textContent || "").trim());
    if (!link || !meta) continue;

    rows.push({
      number: meta[1],
      branch: meta[2],
      title: (li.querySelector('[data-component="ActionList.Item.Label"]')?.textContent || "").trim(),
      url: link.href,
      status: statusFromIconClass(iconHint),
      isTrunk: false,
    });
  }

  return rows;
}

// --- Approval and diff size --------------------------------------------------
//
// The modal carries neither, so each PR's data is fetched:
// - approval: the hovercard partial (~5 KB) has a success-colored check octicon
// - diff size: the PR page's own diffstat JSON

// Keyed by PR path. Populated when the modal opens so the ~480 ms of parallel
// fetches is spent while the user is reading the stack, not after they click.
// ponytail: cache lives for the page load — an approval or push landing mid-session
// won't show until reload.
const fetchCache = new Map();

// A failed fetch resolves to `fallback` so one bad PR never blocks the copy.
function cachedFetch(url, headers, parse, fallback) {
  if (!fetchCache.has(url)) {
    fetchCache.set(
      url,
      fetch(url, { headers: { "x-requested-with": "XMLHttpRequest", ...headers } })
        .then((res) => (res.ok ? res.text() : Promise.reject()))
        .then(parse)
        .catch(() => fallback),
    );
  }
  return fetchCache.get(url);
}

const isApproved = (prPath) =>
  cachedFetch(`${prPath}/hovercard`, {}, (html) =>
    Boolean(new DOMParser().parseFromString(html, "text/html").querySelector(".octicon-check.color-fg-success")),
  false);

// Same endpoint the PR page uses for its +/- header badge.
const diffstat = (prPath) =>
  cachedFetch(`${prPath}/page_data/diffstat`, { accept: "application/json" }, (json) => {
    const { linesAdded, linesDeleted } = JSON.parse(json).diffstat;
    return { added: linesAdded, deleted: linesDeleted };
  }, null);

const prPath = (row) => new URL(row.url).pathname;

function prefetch(rows) {
  for (const row of rows) {
    if (!row.url) continue;
    diffstat(prPath(row));
    if (row.status === "open") isApproved(prPath(row));
  }
}

async function enrich(rows) {
  await Promise.all(
    rows
      .filter((row) => row.url)
      .map(async (row) => {
        row.diff = await diffstat(prPath(row));
        if (row.status === "open" && (await isApproved(prPath(row)))) row.status = "approved";
      }),
  );
  return rows;
}

// --- Button -----------------------------------------------------------------

const BUTTON_ID = "gh-stack-share-button";
const LABEL_IDLE = "Copy stack summary";

// octicon-copy-16
const ICON_SHARE =
  '<path d="M0 6.75C0 5.784.784 5 1.75 5h1.5a.75.75 0 0 1 0 1.5h-1.5a.25.25 0 0 0-.25.25v7.5c0 .138.112.25.25.25h7.5a.25.25 0 0 0 .25-.25v-1.5a.75.75 0 0 1 1.5 0v1.5A1.75 1.75 0 0 1 9.25 16h-7.5A1.75 1.75 0 0 1 0 14.25Z"></path><path d="M5 1.75C5 .784 5.784 0 6.75 0h7.5C15.216 0 16 .784 16 1.75v7.5A1.75 1.75 0 0 1 14.25 11h-7.5A1.75 1.75 0 0 1 5 9.25Zm1.75-.25a.25.25 0 0 0-.25.25v7.5c0 .138.112.25.25.25h7.5a.25.25 0 0 0 .25-.25v-7.5a.25.25 0 0 0-.25-.25Z"></path>';
// octicon-sync-16
const ICON_SPINNER =
  '<path d="M1.705 8.005a.75.75 0 0 1 .834.656 5.5 5.5 0 0 0 9.592 2.97l-1.204-1.204a.25.25 0 0 1 .177-.427h3.646a.25.25 0 0 1 .25.25v3.646a.25.25 0 0 1-.427.177l-1.38-1.38A7.002 7.002 0 0 1 1.05 8.84a.75.75 0 0 1 .656-.834ZM8 2.5a5.487 5.487 0 0 0-4.131 1.869l1.204 1.204A.25.25 0 0 1 4.896 6H1.25A.25.25 0 0 1 1 5.75V2.104a.25.25 0 0 1 .427-.177l1.38 1.38A7.002 7.002 0 0 1 14.95 7.16a.75.75 0 0 1-1.49.178A5.5 5.5 0 0 0 8 2.5Z"></path>';
// octicon-check-16
const ICON_CHECK =
  '<path d="M13.78 4.22a.75.75 0 0 1 0 1.06l-7.25 7.25a.75.75 0 0 1-1.06 0L2.22 9.28a.75.75 0 0 1 1.06-1.06L6 10.94l6.72-6.72a.75.75 0 0 1 1.06 0Z"></path>';

const SPIN_CLASS = "gh-stack-share-spin";

function installSpinnerStyle() {
  if (document.getElementById("gh-stack-share-style")) return;
  const style = document.createElement("style");
  style.id = "gh-stack-share-style";
  style.textContent = `@keyframes ${SPIN_CLASS} { to { transform: rotate(360deg) } } .${SPIN_CLASS} { animation: ${SPIN_CLASS} 1s linear infinite }`;
  document.head.append(style);
}

const icon = (paths, name, extra = "") =>
  `<svg data-component="Octicon" aria-hidden="true" focusable="false" class="octicon octicon-${name} ${extra}" viewBox="0 0 16 16" width="16" height="16" fill="currentColor" display="inline-block" overflow="visible" style="vertical-align: text-bottom;">${paths}</svg>`;

/**
 * Clones the existing header icon button so ours inherits Primer's hashed
 * classes and data-attributes verbatim — no style guesswork, and it keeps
 * matching when GitHub reskins the modal.
 *
 * The tooltip uses Primer CSS's `tooltipped` classes rather than a cloned
 * TooltipV2 popover: TooltipV2 is positioned by React, so a clone opens at the
 * viewport corner. `tooltipped` is pure CSS and renders identically.
 */
function makeButton(sibling) {
  const btn = document.createElement("button");
  btn.type = "button";
  if (sibling) {
    for (const attr of sibling.attributes) {
      if (["id", "aria-label", "aria-labelledby", "type", "class"].includes(attr.name)) continue;
      btn.setAttribute(attr.name, attr.value);
    }
    btn.className = sibling.className;
  }
  btn.classList.add("tooltipped", "tooltipped-s");
  btn.id = BUTTON_ID;
  btn.setAttribute("aria-label", LABEL_IDLE);
  btn.innerHTML = icon(ICON_SHARE, "copy");
  btn.addEventListener("click", onShareClick);
  return btn;
}

function onShareClick(event) {
  event.preventDefault();
  event.stopPropagation();

  const btn = event.currentTarget;
  const overlay = findOverlay();
  if (!overlay) return;

  const rows = scrapeRows(overlay);
  if (!rows.length) {
    flash(btn, "Nothing to copy");
    return;
  }

  const visible = settings.includeTrunk ? rows : rows.filter((row) => !row.isTrunk);
  const heading = `${headingText(overlay)} summary`;
  // Only show the spinner if the prefetch hasn't already landed.
  const pending = setTimeout(() => {
    setLabel(btn, "Copying\u2026");
    btn.innerHTML = icon(ICON_SPINNER, "sync", SPIN_CLASS);
  }, 150);
  const summary = enrich(visible).then((enriched) => {
    clearTimeout(pending);
    return buildSummary(enriched, heading, { showNumbers: settings.showPrNumbers, stripJiraKeys: settings.stripJiraKeys });
  });
  const blob = (type, pick) =>
    summary.then((s) => new Blob([pick(s)], { type }));

  // ClipboardItem takes promises, so the write call itself stays synchronous
  // and keeps the click's user activation while the hovercards are fetched.
  navigator.clipboard
    .write([
      new ClipboardItem({
        "text/plain": blob("text/plain", (s) => s.text),
        "text/html": blob("text/html", (s) => s.html),
      }),
    ])
    .catch(async () => navigator.clipboard.writeText((await summary).text))
    .then(
      () => flash(btn, "Copied"),
      () => flash(btn, "Copy failed"),
    );
}

const setLabel = (btn, text) => btn.setAttribute("aria-label", text);

function flash(btn, message) {
  setLabel(btn, message);
  btn.innerHTML = icon(ICON_CHECK, "check", "fgColor-success");
  setTimeout(() => {
    setLabel(btn, LABEL_IDLE);
    btn.innerHTML = icon(ICON_SHARE, "copy");
  }, 1500);
}

function inject(overlay) {
  const actions = overlay.querySelector('[class*="overlayHeaderActions"]');
  if (!actions || actions.querySelector(`#${BUTTON_ID}`)) return;

  installSpinnerStyle();
  actions.insertBefore(makeButton(actions.querySelector("button")), actions.firstChild);

  prefetch(scrapeRows(overlay));
}

function init() {
  const observer = new MutationObserver(() => {
    const overlay = findOverlay();
    if (overlay) inject(overlay);
  });
  observer.observe(document.body, { childList: true, subtree: true });
}

if (typeof document !== "undefined" && document.body) init();

if (typeof module !== "undefined") {
  module.exports = { buildSummary, stripJira, statusFromIconClass, indentFor, htmlIndentFor, STATUS_EMOJI };
}

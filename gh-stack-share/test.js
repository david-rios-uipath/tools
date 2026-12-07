// Run: node test.js
const assert = require("assert");
const { buildSummary, stripJira, statusFromIconClass, indentFor, htmlIndentFor } = require("./content.js");

assert.equal(statusFromIconClass("octicon octicon-git-merge"), "merged");
assert.equal(statusFromIconClass("octicon-git-pull-request-draft"), "draft");
assert.equal(statusFromIconClass("octicon-git-pull-request-closed"), "closed");
assert.equal(statusFromIconClass("octicon-git-pull-request"), "open");
assert.equal(statusFromIconClass(""), "none");

assert.equal(indentFor(0), "");
assert.equal(indentFor(1), "└── ");
assert.equal(indentFor(2), "    └── ");

const rows = [
  { number: "", branch: "develop", title: "", url: "", status: "none", isTrunk: true },
  { number: "3419", branch: "fix/a", title: "fix(canvas): unify <output>", url: "https://x/pull/3419", status: "merged" },
  { number: "3423", branch: "fix/b", title: "", url: "https://x/pull/3423", status: "draft" },
];
const { text, html } = buildSummary(rows, "Stack #3456 summary", { showNumbers: true });

assert.equal(
  text,
  [
    "Stack #3456 summary",
    "⚪ develop (trunk)",
    "└── 🟣 fix(canvas): unify <output> #3419  ·  https://x/pull/3419",
    "    └── 📝 fix/b #3423  ·  https://x/pull/3423",
  ].join("\n"),
);

assert.ok(html.includes("<b>Stack #3456 summary</b>"));
assert.ok(html.includes("<i>develop (trunk)</i>"));
assert.ok(html.includes('<a href="https://x/pull/3419">fix(canvas): unify &lt;output&gt;</a> <i>#3419</i>'));
// HTML indents with one repeated character so every step is the same width
assert.ok(html.includes("&nbsp;&nbsp;&nbsp;&nbsp;🟣 <a"));
assert.equal(htmlIndentFor(0), "");
assert.equal(htmlIndentFor(2).length, htmlIndentFor(1).length * 2);

console.log("ok");

// aria-label wins over the class name when GitHub provides it
assert.equal(statusFromIconClass("Merged octicon octicon-git-merge"), "merged");
assert.equal(statusFromIconClass("Open octicon octicon-git-pull-request fgColor-open"), "open");
assert.equal(statusFromIconClass(" "), "none");
console.log("ok (icon labels)");

// approved renders with a check and still links the PR
const approved = buildSummary(
  [{ number: "3455", branch: "feat/x", title: "feat: thing", url: "https://x/pull/3455", status: "approved" }],
  "Stack #1 summary",
  { showNumbers: true },
);
assert.ok(approved.text.includes("✅ feat: thing #3455"));
assert.ok(approved.html.includes('✅ <a href="https://x/pull/3455">feat: thing</a>'));
console.log("ok (approved)");

// dropping the trunk row shifts the first PR back to zero indent
const noTrunk = buildSummary(
  [
    { number: "3419", branch: "a", title: "first", url: "https://x/pull/3419", status: "open" },
    { number: "3422", branch: "b", title: "second", url: "https://x/pull/3422", status: "open" },
  ],
  "Stack #1 summary",
  { showNumbers: true },
);
assert.equal(
  noTrunk.text,
  ["Stack #1 summary", "🟢 first #3419  ·  https://x/pull/3419", "└── 🟢 second #3422  ·  https://x/pull/3422"].join("\n"),
);
console.log("ok (no trunk)");

// numbers can be dropped from both flavors; the link still points at the PR
const noNumbers = buildSummary(
  [{ number: "3419", branch: "a", title: "first", url: "https://x/pull/3419", status: "open" }],
  "Stack #1 summary",
  { showNumbers: false },
);
assert.ok(!noNumbers.text.includes("#3419  ·"));
assert.ok(noNumbers.text.includes("🟢 first  ·  https://x/pull/3419"));
assert.equal(noNumbers.html.includes("<i>#3419</i>"), false);
assert.ok(noNumbers.html.includes('<a href="https://x/pull/3419">first</a>'));
console.log("ok (no numbers)");

// numbers are off unless asked for
assert.ok(
  !buildSummary([{ number: "9", branch: "a", title: "t", url: "https://x/pull/9", status: "open" }], "H").text.includes("#9 "),
);
console.log("ok (numbers default off)");


// diff size goes after the number, before the link, in both flavors
const sized = buildSummary(
  [{ number: "7", branch: "a", title: "t", url: "https://x/pull/7", status: "open", diff: { added: 1003, deleted: 15 } }],
  "H",
  { showNumbers: true },
);
assert.ok(sized.text.includes("🟢 t #7 +1,003 −15  ·  https://x/pull/7"));
assert.ok(sized.html.includes("<i>#7</i> +1,003 −15"));
console.log("ok (diffstat)");

// Jira keys come out of titles
assert.equal(stripJira("feat(portal): connect a terminal [MST-19530]"), "feat(portal): connect a terminal");
assert.equal(stripJira("[MST-1] fix: a"), "fix: a");
assert.equal(stripJira("MST-1: fix: a"), "fix: a");
assert.equal(stripJira("fix: thing (AB-12)"), "fix: thing");
assert.equal(stripJira("fix: decode UTF-8 names"), "fix: decode UTF-8 names");
console.log("ok (jira)");

// the summary only strips Jira keys when asked
const jiraRow = [{ number: "1", branch: "a", title: "fix: a [MST-1]", url: "https://x/pull/1", status: "open" }];
assert.ok(buildSummary(jiraRow, "H").text.includes("fix: a [MST-1]"));
assert.ok(buildSummary(jiraRow, "H", { stripJiraKeys: true }).text.includes("🟢 fix: a  ·"));
console.log("ok (jira option)");

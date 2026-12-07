const FIELDS = {
  "include-trunk": "includeTrunk",
  "show-pr-numbers": "showPrNumbers",
  "strip-jira-keys": "stripJiraKeys",
};

// Keep in sync with `settings` in content.js.
const defaults = { includeTrunk: false, showPrNumbers: false, stripJiraKeys: true };

chrome.storage.sync.get(defaults, (stored) => {
  for (const [id, key] of Object.entries(FIELDS)) {
    const box = document.getElementById(id);
    box.checked = stored[key];
    box.addEventListener("change", () => chrome.storage.sync.set({ [key]: box.checked }));
  }
});

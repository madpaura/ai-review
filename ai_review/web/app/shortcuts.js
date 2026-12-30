// The keyboard: the keys that work on every page, and the list of them.
import { isDialogOpen, openDialog } from "../lib/dialogs.js";
import { html } from "../lib/dom.js";
import { openFinder } from "./finder.js";
import { state } from "./state.js";

const SHORTCUTS = [
  ["Find anything", "Ctrl", "K"],
  ["Find anything", "/"],
  ["Next or previous row", "J", "K"],
  ["Open the row", "Enter"],
  ["Close", "Esc"],
  ["This list", "?"],
];

export function openShortcuts() {
  if (isDialogOpen()) return;
  openDialog(html`
    <form method="dialog">
      <h2>Keyboard</h2>
      <dl class="keys">
        ${SHORTCUTS.map(
          ([title, ...keys]) => html`
            <div><dt>${title}</dt><dd>${keys.map((key) => html`<kbd>${key}</kbd>`)}</dd></div>
          `,
        )}
      </dl>
      <div class="bar end"><button class="main">Close</button></div>
    </form>
  `);
}

/** `closeMenu` closes the sidebar on a phone, if it is open. */
export function listenToKeys({ closeMenu }) {
  addEventListener("keydown", (event) => {
    if (!state.user) return;
    const hasModifier = event.ctrlKey || event.metaKey || event.altKey;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      openFinder();
      return;
    }
    if (event.key === "Escape") closeMenu();

    const isTyping = event.target.closest?.("input, textarea, select, dialog");
    if (isTyping || hasModifier) return;
    if (event.key === "/") {
      event.preventDefault();
      openFinder();
    }
    if (event.key === "?") openShortcuts();
    if (event.key === "j") focusRow(1);
    if (event.key === "k") focusRow(-1);
  });
}

/** Moves the focus among the rows of the page, which carry `data-nav`. */
function focusRow(step) {
  const rows = [...document.querySelectorAll("#main [data-nav]")].filter((row) => row.offsetParent);
  const current = rows.indexOf(document.activeElement);
  const next = rows[current < 0 ? 0 : current + step];
  next?.focus();
  next?.scrollIntoView({ block: "nearest" });
}

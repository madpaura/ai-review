// The team's own rules, a row each: a pattern that new lines must not contain.
import { button } from "../../../components/basics.js";
import { html } from "../../../lib/dom.js";

const COLUMNS = [
  { name: "name", heading: "Name", label: "Name", example: "No printf" },
  {
    name: "pattern",
    heading: "New lines must not contain",
    label: "Must not contain (regular expression)",
    example: "\\bprintf\\(",
    isCode: true,
  },
  {
    name: "message",
    heading: "Comment to write",
    label: "Comment to write",
    example: "Use LOG_INF instead.",
  },
  {
    name: "paths",
    heading: "Only in",
    label: "Only in (optional)",
    example: "src/**",
    isCode: true,
  },
];

/** Gives `{ nodes, read }`. Rows without a name and a pattern are left out. */
export function ownRules(rules) {
  const rows = new Set();
  const list = html`<div class="rule-rows"></div>`;

  const addRow = (rule = {}) => {
    const row = ruleRow(rule, () => {
      rows.delete(row);
      // Taking a rule away is a change too, and the form listens for this event.
      row.node.dispatchEvent(new Event("input", { bubbles: true }));
      row.node.remove();
    });
    rows.add(row);
    list.append(row.node);
    return row;
  };
  for (const rule of rules) addRow(rule);

  const nodes = html`
    <div class="rule-row heads small" aria-hidden="true">
      ${COLUMNS.map(({ heading }) => html`<span>${heading}</span>`)}<span></span>
    </div>
    ${list}
    ${button("Add a rule", { icon: "plus", onclick: () => addRow().focus() })}
  `;
  const read = () => [...rows].map((row) => row.read()).filter((rule) => rule.name || rule.pattern);
  return { nodes, read };
}

function ruleRow(rule, onRemove) {
  const inputs = COLUMNS.map(
    ({ name, label, example, isCode }) => html`
      <input
        value=${rule[name] || ""}
        placeholder=${example}
        class=${isCode ? "code" : ""}
        aria-label=${label}
        title=${label}
        spellcheck="false"
      />
    `,
  );
  const node = html`
    <div class="rule-row">
      ${inputs}
      ${button("", {
        icon: "trash",
        kind: "ghost",
        label: "Remove this rule",
        onclick: onRemove,
      })}
    </div>
  `;
  return {
    node,
    focus: () => inputs[0].focus(),
    read: () =>
      Object.fromEntries(COLUMNS.map(({ name }, index) => [name, inputs[index].value.trim()])),
  };
}

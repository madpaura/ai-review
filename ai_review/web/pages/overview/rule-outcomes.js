// What became of the findings of each rule, to see which rules are noise.
import { card } from "../../components/layout.js";
import { numberCell, numeric, table } from "../../components/table.js";
import { html } from "../../lib/dom.js";

export function ruleOutcomesCard(rules) {
  if (!rules.length) return null;
  return card(
    {
      title: "Rules and their outcome",
      note: "A rule that is mostly dismissed is noise. ai-review suggests silencing it under the project's Team preferences.",
      isFlush: true,
    },
    table(
      ["Rule", "Outcome", ...["Found", "Fixed", "Dismissed", "Open"].map(numeric)],
      rules.map(ruleRow),
    ),
  );
}

const ruleRow = (rule) => html`
  <tr>
    <td class="wrap">
      <span class="small">${rule.tool === "ai" ? "AI" : rule.tool}${" / "}</span>${rule.rule}
    </td>
    <td>${outcomeBar(rule)}</td>
    ${numberCell(rule.total)}
    ${numberCell(rule.fixed)}
    ${numberCell(rule.dismissed)}
    ${numberCell(rule.open)}
  </tr>
`;

/** One bar in three colours, each as wide as its share. */
function outcomeBar(rule) {
  const parts = ["fixed", "dismissed", "open"]
    .filter((outcome) => rule[outcome])
    .map((outcome) => {
      const part = html`<i class=${outcome}></i>`;
      part.style.flexGrow = rule[outcome];
      return part;
    });
  return html`<div class="outcome-bar" aria-hidden="true">${parts}</div>`;
}

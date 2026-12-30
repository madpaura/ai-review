// Small lint rules that reviews leave out: those much of the code breaks, and those the team names.
import { field } from "../../../components/form.js";
import { card } from "../../../components/layout.js";
import { numberCell, numeric, table } from "../../../components/table.js";
import { html } from "../../../lib/dom.js";
import { linesOf } from "../../../lib/text.js";

/** `learned` is null for a group, which has no code. Gives `{ node, read }`. */
export function lintRules(style, learned) {
  const broken = Object.entries(learned?.lint || {}).map(([rule, found]) => ({
    rule,
    found,
    keep: html`
      <input
        type="checkbox"
        checked=${style.lint_keep.includes(rule)}
        aria-label="Check ${rule} anyway"
      />
    `,
  }));
  const leftOut = html`
    <textarea class="code" value=${style.lint_off.join("\n")} placeholder="ruff/SIM108"></textarea>
  `;

  const node = card(
    { title: "Lint rules", note: learned && describe(broken.length > 0) },
    broken.length > 0 &&
      table(["Check anyway", "Rule", numeric("Files that break it"), "Example"], broken.map(row)),
    field(
      "Leave out as well",
      leftOut,
      "One rule per line, as tool/rule. A * stands for anything, e.g. ruff/SIM*",
    ),
  );

  const read = () => {
    const isListed = (rule) => broken.some((one) => one.rule === rule);
    const ticked = broken.filter(({ keep }) => keep.checked).map(({ rule }) => rule);
    return {
      lint_off: linesOf(leftOut.value),
      lint_keep: [...style.lint_keep.filter((rule) => !isListed(rule)), ...ticked],
    };
  };
  return { node, read };
}

const describe = (hasRules) =>
  hasRules
    ? "Much of the existing code breaks these small rules, so reviews leave them out. Tick one to check it anyway."
    : "Small lint rules that much of the existing code breaks are listed here and left out of reviews.";

const row = ({ rule, found, keep }) => html`
  <tr>
    <td>${keep}</td>
    <td class="nowrap"><code>${rule}</code></td>
    ${numberCell(`${found.files} of ${found.of}`)}
    <td class="wrap small">${found.message}</td>
  </tr>
`;

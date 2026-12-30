// The rules of the wiki that this change touches, and the pages the model read.
import { projectAddress } from "../../app/places.js";
import { link } from "../../components/basics.js";
import { card } from "../../components/layout.js";
import { status } from "../../components/status.js";
import { table } from "../../components/table.js";
import { html } from "../../lib/dom.js";
import { plural } from "../../lib/format.js";
import { inlineMarkdown } from "../../lib/markdown.js";

// As [level, text], with what needs a person first.
const RESULTS = {
  broken: ["fail", "Broken"],
  unclear: ["", "Unclear"],
  followed: ["pass", "Followed"],
};
const ORDER = Object.keys(RESULTS);

export function wikiRulesCard(review) {
  const {
    rules_checked: checkedCount,
    wiki_pages: givenPages,
    wiki_looked_up: lookedUpPages = [],
  } = review.metrics.context;
  const rules = review.summary.rules || [];
  if (!checkedCount && !givenPages.length && !lookedUpPages.length) return null;

  const pageLinks = (label, pages) =>
    pages.length > 0 &&
    html`<p class="small pills">${label}${pages.map((page) => pageLink(review.project_id, page))}</p>`;

  return card(
    {
      title: "Wiki rules",
      note:
        checkedCount > 0 &&
        `${plural(checkedCount, "rule")} held against this change, ${rules.length} touched by it.`,
      isFlush: true,
    },
    rules.length > 0 && ruleTable(rules),
    html`
      <div class="pad">
        ${pageLinks("Given to the model", givenPages)}
        ${pageLinks("Looked up by it", lookedUpPages)}
      </div>
    `,
  );
}

const pageLink = (projectId, page) => html`
  <a class="pill" href="${projectAddress(projectId, "wiki")}?page=${encodeURIComponent(page)}">
    ${page}
  </a>
`;

function ruleTable(rules) {
  const sorted = [...rules].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  return table(
    ["Result", "Rule", "Page", "Why"],
    sorted.map(
      (rule) => html`
        <tr>
          <td class="nowrap">${status(...RESULTS[rule.status])}</td>
          <td>${inlineMarkdown(rule.rule)}</td>
          <td>${link(rule.url.slice(rule.url.indexOf("#")), rule.page)}</td>
          <td>${inlineMarkdown(rule.note)}</td>
        </tr>
      `,
    ),
  );
}

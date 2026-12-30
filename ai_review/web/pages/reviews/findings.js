// The findings of a review, with their filters.
import { api } from "../../app/api.js";
import { refresh } from "../../app/router.js";
import { isAdmin } from "../../app/state.js";
import { button, pill, searchBox, segments, select } from "../../components/basics.js";
import { calmLine, rowGroup } from "../../components/layout.js";
import { SEVERITIES, statusIcon } from "../../components/status.js";
import { codeBlock } from "../../lib/code.js";
import { action, copyText, toast } from "../../lib/dialogs.js";
import { classNames, fill, html } from "../../lib/dom.js";
import { capitalize } from "../../lib/format.js";
import { icon } from "../../lib/icons.js";
import { inlineMarkdown, markdown } from "../../lib/markdown.js";
import { recall, remember } from "../../lib/storage.js";
import { groupBy, matches } from "../../lib/text.js";

const isOpen = (finding) => finding.status === "open";

/** The open findings by severity, such as `{ high: 2, low: 1 }`. */
export function countOpen(findings) {
  const counts = {};
  for (const { severity } of findings.filter(isOpen))
    counts[severity] = (counts[severity] || 0) + 1;
  return counts;
}

const mostSevereFirst = (a, b) =>
  SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity) ||
  a.path.localeCompare(b.path) ||
  a.line - b.line;

export function findingsList(unsorted) {
  const findings = [...unsorted].sort(mostSevereFirst);
  const openCount = findings.filter(isOpen).length;

  let showOpen = true;
  let grouping = recall("findings-by") || "severity";
  let search = "";
  let expandAll = null; // null: only the first severe one is open

  const list = html`<div class="items"></div>`;
  const expandButton = button("Expand all", {
    kind: "ghost",
    onclick: () => {
      expandAll = !expandAll;
      draw();
    },
  });

  const isShown = (finding) =>
    isOpen(finding) === showOpen &&
    matches(
      search,
      `${finding.message} ${finding.path} ${finding.tool}/${finding.rule} ${finding.category}`,
    );

  const draw = () => {
    const shown = findings.filter(isShown);
    const firstSevere =
      showOpen && shown.find((one) => ["critical", "high"].includes(one.severity));
    const isExpanded = (finding) => expandAll ?? finding === firstSevere;

    expandButton.textContent = expandAll ? "Collapse all" : "Expand all";
    expandButton.hidden = shown.length < 2;
    fill(
      list,
      shown.length
        ? findingGroups(shown, grouping, isExpanded)
        : nothingShown({ showOpen, search }),
    );
  };

  const onStatus = (value) => {
    showOpen = value === "open";
    expandAll = null;
    draw();
  };
  const onSearch = (text) => {
    search = text;
    draw();
  };
  const onGrouping = (event) => {
    grouping = event.target.value;
    remember("findings-by", grouping);
    draw();
  };

  draw();
  const statuses = [
    { value: "open", text: "Open", count: openCount },
    { value: "closed", text: "Closed", count: findings.length - openCount },
  ];
  const groupings = [
    { value: "severity", text: "Severity" },
    { value: "file", text: "File" },
  ];
  return html`
    <section class="findings">
      <div class="tools">
        <h2>Findings</h2>
        ${segments("Findings", statuses, "open", onStatus)}
        <span class="grow"></span>
        ${expandButton}
        ${findings.length > 4 && searchBox("Find in the findings", onSearch)}
        <label class="inline">
          Group by${select(groupings, grouping, { onchange: onGrouping })}
        </label>
      </div>
      ${list}
    </section>
  `;
}

function nothingShown({ showOpen, search }) {
  if (search) return calmLine("No finding matches.");
  return showOpen ? calmLine(icon("check"), "No open findings.") : calmLine("None closed yet.");
}

function findingGroups(findings, grouping, isExpanded) {
  const byFile = grouping === "file";
  const keyOf = (finding) => (byFile ? finding.path || "Whole change" : finding.severity);
  return [...groupBy(findings, keyOf)].map(([key, members]) =>
    rowGroup(
      {
        title: byFile ? html`<span class="mono">${key}</span>` : capitalize(key),
        sign: byFile && icon("file"),
        count: members.length,
      },
      members.map((finding) => findingRow(finding, { isExpanded: isExpanded(finding), byFile })),
    ),
  );
}

// ---- one finding -------------------------------------------------------------------------------

/** The first paragraph is the heading, the rest opens below it. */
function splitMessage(message) {
  const end = message.search(/\n\s*\n|\n\s*```/);
  if (end < 0) return { title: message, rest: "" };
  return { title: message.slice(0, end), rest: message.slice(end).trim() };
}

function findingRow(finding, { isExpanded, byFile }) {
  const { severity, status, path, line } = finding;
  const { title, rest } = splitMessage(finding.message);
  const spot = path && (line ? `${path}:${line}` : path);
  const shortSpot = line ? `line ${line}` : "file"; // enough when the file is in the heading
  return html`
    <details class=${classNames("finding", !isOpen(finding) && "closed")} open=${isExpanded}>
      <summary data-nav>
        ${statusIcon(severity, capitalize(severity))}
        <span class="name">${inlineMarkdown(title.replace(/\s*\n\s*/g, " "))}</span>
        <span class="end">
          ${!isOpen(finding) && pill(capitalize(status))}
          ${spot && html`<code class="spot" title=${spot}>${byFile ? shortSpot : spot}</code>`}
        </span>
      </summary>
      <div class="inside">
        ${rest && markdown(rest)}
        ${finding.fix && [html`<h3>How to fix</h3>`, markdown(finding.fix)]}
        ${suggestedCode(finding)}
        <div class="bar finding-foot">
          <span class="small wrap grow">${origin(finding)}<code>${finding.rule}</code></span>
          ${
            spot &&
            button("Copy place", { icon: "copy", kind: "ghost", onclick: () => copyText(spot) })
          }
          ${canChangeStatus(finding) && statusButton(finding)}
        </div>
      </div>
    </details>
  `;
}

function suggestedCode({ suggestion, line, end_line: endLine }) {
  if (suggestion === null || suggestion === undefined) return null;
  const lines = line === endLine ? `line ${line}` : `lines ${line} to ${endLine}`;
  return [
    html`<h3>Replace ${lines} with</h3>`,
    suggestion ? codeBlock(suggestion) : html`<p class="small">Nothing. Delete it.</p>`,
  ];
}

function origin({ severity, category, tool }) {
  const finder = tool === "ai" ? "the AI model" : tool;
  return `${capitalize(severity)}, ${category || "general"}, found by ${finder}, rule `;
}

const canChangeStatus = (finding) => isAdmin() && finding.id && finding.status !== "fixed";

function statusButton(finding) {
  const dismiss = isOpen(finding);
  const change = action(async () => {
    await api.patch(`/findings/${finding.id}`, { status: dismiss ? "dismissed" : "open" });
    await refresh();
    toast(dismiss ? "Dismissed." : "Open again.");
  });
  return button(dismiss ? "Dismiss" : "Reopen", { onclick: change });
}

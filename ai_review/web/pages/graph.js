// The code graph: which code uses which, and the branch it is built from.
import { api } from "../app/api.js";
import { projectAddress } from "../app/places.js";
import { goTo, refresh } from "../app/router.js";
import { isAdmin } from "../app/state.js";
import { button, countLabel, labelled, link } from "../components/basics.js";
import { jobCard } from "../components/job-card.js";
import { calmLine, card, emptyState } from "../components/layout.js";
import { numberCell, numeric, table } from "../components/table.js";
import { codeBlock } from "../lib/code.js";
import { action, toast } from "../lib/dialogs.js";
import { fill, html } from "../lib/dom.js";
import { capitalize, dateAndTime } from "../lib/format.js";
import { icon } from "../lib/icons.js";

const SEARCH_PROMPT = "Find a function, type or macro";
const MOST_SYMBOLS = 8;
const MOST_FILES = 6;

export async function graphPage({ projectId, query }) {
  const search = query.get("q") || "";
  const graph = await api.get(`/projects/${projectId}/graph?q=${encodeURIComponent(search)}`);
  const { job } = graph;
  const isBuilt = graph.nodes > 0;
  const showSymbol = (name) =>
    goTo(`${projectAddress(projectId, "graph")}?q=${encodeURIComponent(name)}`);

  return [
    isBuilt && graphFacts(graph),
    !isBuilt &&
      !job?.active &&
      emptyState(
        "graph",
        "The code graph is not built yet",
        "It shows reviews which code a change touches. Choose a branch below to build it.",
      ),
    job && (job.active || job.error || job.state === "cancelled") && jobCard(job),
    isBuilt && searchForm(projectId, search, showSymbol),
    search ? searchResults(graph.hits, showSymbol) : symbolGroups(graph.groups, showSymbol),
    isAdmin() && branchForm(projectId, graph),
  ];
}

const graphFacts = (graph) => html`
  <div class="tiles">
    ${fact("Files and symbols", graph.nodes.toLocaleString())}
    ${fact("Links", graph.edges.toLocaleString())}
    ${fact("Branch", graph.built_from || "–")}
    ${fact("Commit", html`<code>${graph.sha || "–"}</code>`)}
  </div>
`;

const fact = (label, value) => html`
  <div class="tile">
    <span class="label">${label}</span>
    <div class="value"><b>${value}</b></div>
  </div>
`;

// ---- finding a symbol --------------------------------------------------------------------------

function searchForm(projectId, search, showSymbol) {
  const input = html`
    <input
      type="search"
      value=${search}
      placeholder=${SEARCH_PROMPT}
      aria-label=${SEARCH_PROMPT}
    />
  `;
  const submit = (event) => {
    event.preventDefault();
    showSymbol(input.value);
  };
  return html`
    <form class="tools" onsubmit=${submit}>
      <label class="searchbox big">${icon("search")}${input}</label>
      <button>Find</button>
      ${search && button("Clear", { kind: "ghost", href: projectAddress(projectId, "graph") })}
    </form>
  `;
}

function searchResults(symbols, showSymbol) {
  if (!symbols.length) return calmLine("No symbol has this in its name.");
  return symbols.map(
    (symbol) => html`
      <section class="card flow">
        ${neighbours("Used by", symbol.callers, showSymbol)}
        <div class="flow-mid">
          <span class="small">${capitalize(symbol.kind)}</span>
          <h2>${symbol.name}</h2>
          <code class="spot">${symbol.path}:${symbol.line}</code>
          ${symbol.signature && codeBlock(symbol.signature, { canCopy: false })}
        </div>
        ${neighbours("Uses", symbol.callees, showSymbol)}
      </section>
    `,
  );
}

const neighbours = (title, symbols, showSymbol) => html`
  <div class="flow-side">
    <h3>${title}${countLabel(symbols.length)}</h3>
    ${
      symbols.length
        ? symbols.map((symbol) => symbolButton(symbol, showSymbol))
        : html`<p class="small">None found</p>`
    }
  </div>
`;

function symbolButton({ name, path, line }, showSymbol) {
  const spot = `${path}:${line}`;
  return html`
    <button class="node" onclick=${() => showSymbol(name)} title=${spot}>
      <strong>${name}</strong><span class="small">${spot}</span>
    </button>
  `;
}

function symbolGroups(groups, showSymbol) {
  if (!groups.length) return null;
  const symbolPill = (name) =>
    html`<button class="pill mono" onclick=${() => showSymbol(name)}>${name}</button>`;
  return card(
    { title: "Groups of closely linked code", isFlush: true },
    table(
      ["Main symbols", "Files", numeric("Size")],
      groups.map(
        ({ symbols, files, size }) => html`
          <tr>
            <td><div class="chips">${symbols.slice(0, MOST_SYMBOLS).map(symbolPill)}</div></td>
            <td class="wrap small">${files.slice(0, MOST_FILES).join(", ")}</td>
            ${numberCell(size)}
          </tr>
        `,
      ),
    ),
  );
}

// ---- the branch --------------------------------------------------------------------------------

function branchForm(projectId, { branch, nodes, job }) {
  const picker = html`
    <select><option value=${branch}>${branch || "The repository's default branch"}</option></select>
  `;
  const note = html`
    <p class="small">Pull requests into another branch are still compared with that branch.</p>
  `;
  // The names come from the Git host, so the rest of the page does not wait for them.
  api
    .get(`/projects/${projectId}/branches`)
    .then((answer) => offerBranches(picker, answer))
    .catch((error) => (note.textContent = `The branches could not be read: ${error.message}`));

  const build = action(async () => {
    await api.put(`/projects/${projectId}/branch`, { branch: picker.value });
    await refresh();
    toast("Building the code graph.");
  });
  const lastBuild =
    job &&
    !job.active &&
    html`
      <div class="end small">
        Last built ${dateAndTime(job.finished || job.at)}.${" "}${link(`#/jobs/${job.id}`, "Log")}
      </div>
    `;
  return html`
    <form class="card" onsubmit=${build}>
      <div class="cardhead"><div><h2>Branch</h2>${note}</div>${lastBuild}</div>
      <div class="bar">
        ${labelled("Build from", picker, "grow")}
        <button disabled=${job?.active}>${nodes ? "Save and rebuild" : "Save and build"}</button>
      </div>
    </form>
  `;
}

function offerBranches(picker, { branches, default: defaultBranch }) {
  const chosen = picker.value;
  const option = (value, text) => html`<option value=${value}>${text}</option>`;
  fill(
    picker,
    option("", defaultBranch ? `Default branch (${defaultBranch})` : "Default branch"),
    chosen && !branches.includes(chosen) && option(chosen, `${chosen} (no longer there)`),
    branches.map((name) => option(name, name)),
  );
  picker.value = chosen;
}

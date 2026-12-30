// The box behind Ctrl K: type a few letters of any project, page, setting or action, then Enter.
import { projectMark } from "../components/names.js";
import { isDialogOpen, openDialog, showError } from "../lib/dialogs.js";
import { fill, html } from "../lib/dom.js";
import { icon } from "../lib/icons.js";
import { matches } from "../lib/text.js";
import { GROUP_SECTIONS, PROJECT_SECTIONS } from "../pages/settings/sections.js";
import {
  groupAddress,
  groupPages,
  projectAddress,
  projectPages,
  SERVER_PAGES,
  TOP_PAGES,
} from "./places.js";
import { startReview } from "./project-actions.js";
import { getPlace, goTo } from "./router.js";
import { isAdmin, projectById, state } from "./state.js";
import { setTheme, THEMES } from "./theme.js";

const PROMPT = "Go to a project, a page or a setting";
const MOST_SUGGESTIONS = 12; // before anything is typed
const MOST_RESULTS = 40;

export function openFinder() {
  if (isDialogOpen()) return;
  let results = [];
  let selected = 0;

  const list = html`<div class="hits" role="listbox" id="hits" aria-label="Results"></div>`;
  const input = html`
    <input
      type="text"
      placeholder=${PROMPT}
      role="combobox"
      aria-expanded="true"
      aria-controls="hits"
      aria-autocomplete="list"
      aria-label=${PROMPT}
      autocomplete="off"
      spellcheck="false"
    />
  `;

  const choose = (entry) => {
    if (!entry) return;
    dialog.close();
    if (entry.run) entry.run();
    else goTo(entry.address);
  };

  const select = (index) => {
    selected = index;
    [...list.children].forEach((row, at) => row.setAttribute("aria-selected", at === index));
    if (results.length) input.setAttribute("aria-activedescendant", `hit-${index}`);
    else input.removeAttribute("aria-activedescendant");
  };

  const drawEntry = (entry, index) => {
    const row = html`
      <div class="hit-row" role="option" id="hit-${index}">
        ${entry.sign}
        <span>${entry.names.at(-1)}</span>
        ${entry.names.length > 1 && html`<span class="small">${entry.names.slice(0, -1).join(" › ")}</span>`}
      </div>
    `;
    row.addEventListener("mousemove", () => index !== selected && select(index));
    row.addEventListener("click", () => choose(entry));
    return row;
  };

  const search = () => {
    results = find(input.value);
    fill(
      list,
      results.length ? results.map(drawEntry) : html`<p class="calm">Nothing with this name.</p>`,
    );
    if (results.length) select(0);
    else input.removeAttribute("aria-activedescendant");
  };

  const move = (step) => {
    if (!results.length) return;
    select((selected + step + results.length) % results.length);
    list.children[selected].scrollIntoView({ block: "nearest" });
  };

  const KEYS = {
    ArrowDown: () => move(1),
    ArrowUp: () => move(-1),
    Enter: () => choose(results[selected]),
  };
  input.addEventListener("input", search);
  input.addEventListener("keydown", (event) => {
    if (!KEYS[event.key]) return;
    event.preventDefault();
    KEYS[event.key]();
  });

  const dialog = openDialog(
    html`<label class="finder-input">${icon("search")}${input}<kbd>Esc</kbd></label>${list}`,
    { className: "command", label: "Find a page" },
  );
  search();
  input.focus();
}

function find(text) {
  const query = text.trim();
  return allEntries()
    .filter((entry) => matches(query, `${entry.names.join(" ")} ${entry.keywords ?? ""}`))
    .sort((a, b) => rank(a, query) - rank(b, query))
    .slice(0, query ? MOST_RESULTS : MOST_SUGGESTIONS);
}

/** Lower comes first: a match in the page's own name, then short paths, then the current project. */
function rank({ names }, query) {
  const own = names.at(-1).toLowerCase();
  const firstWord = query.toLowerCase().split(/\s+/)[0];
  const here = projectById(getPlace().projectId)?.name;
  return (
    (matches(query, own) ? 0 : 10) +
    (own.startsWith(firstWord) ? 0 : 3) +
    names.length -
    (names[0] === here ? 2 : 0)
  );
}

// ---- what can be found: `{ names, sign, address or run, keywords }`, names from outer to inner ----

function allEntries() {
  const { groups, projects } = state;
  return [
    ...TOP_PAGES.map((page) => entry([page.title], page.icon, `#/${page.path}`)),
    ...groups.flatMap(entriesOfGroup),
    ...projects.flatMap(entriesOfProject),
    ...(isAdmin() ? entriesForAdmins() : []),
    entry(["Your account"], "user", "#/account"),
    ...THEMES.map(({ value, title, icon: iconName }) => ({
      names: ["Theme", title],
      sign: icon(iconName),
      run: () => setTheme(value),
    })),
    ...(isAdmin() ? projects.map(reviewEntry) : []),
  ];
}

const entry = (names, iconName, address) => ({ names, sign: icon(iconName), address });

const entriesOfGroup = (group) =>
  groupPages(group.id).map((page) =>
    page.path
      ? entry([group.name, page.title], page.icon, groupAddress(group.id, page.path))
      : entry([group.name], "folder", groupAddress(group.id)),
  );

function entriesOfProject(project) {
  const pages = projectPages().map((page) =>
    page.path
      ? entry([project.name, page.title], page.icon, projectAddress(project.id, page.path))
      : {
          names: [project.name],
          sign: projectMark(project.name, { isOff: !project.enabled }),
          address: projectAddress(project.id),
          keywords: project.repo,
        },
  );
  if (!isAdmin()) return pages;
  const settings = PROJECT_SECTIONS.map((section) =>
    entry(
      [project.name, "Settings", section.title],
      section.icon,
      projectAddress(project.id, `settings/${section.name}`),
    ),
  );
  return [...pages, ...settings];
}

const entriesForAdmins = () => [
  ...state.groups.flatMap((group) =>
    GROUP_SECTIONS.map((section) =>
      entry(
        [group.name, "Group settings", section.title],
        section.icon,
        groupAddress(group.id, `settings/${section.name}`),
      ),
    ),
  ),
  entry(["Add project"], "plus", "#/projects/new"),
  ...SERVER_PAGES.map((page) =>
    entry(["Server settings", page.title], page.icon, `#/${page.path}`),
  ),
];

const reviewEntry = (project) => ({
  names: [project.name, "Review a pull request"],
  sign: icon("play"),
  run: () => startReview(project.id).catch(showError),
});

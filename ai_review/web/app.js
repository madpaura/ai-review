// The dashboard's pages. Plain modules, no build step: ui.js has the parts, charts.js the charts.
import { $, act, ago, ask, askFor, avatar, btn, bytes, cap, card, code, copy, empty, glyph, h, icon, inlineMd, link, mark, md, notice, pill, plural, searchBox, secs, segments, signOnly, skeleton, table, toast, when } from "./ui.js";
import { asTable, columns, day, hbars, hideTip, legend, lines, spark } from "./charts.js";
const main = $("#main"), top_ = $("#top"), side = $("#side"), page_ = $("#page");
let me = null;

async function api(path, method = "GET", body) {
  const file = body instanceof FormData;
  let r;
  try { r = await fetch("/api" + path, { method, headers: { "X-AI-Review": "1", ...(body && !file ? { "Content-Type": "application/json" } : {}) }, body: file ? body : body && JSON.stringify(body) }); }
  catch { throw new Error("The ai-review server does not answer. Check that it is running."); }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== "/login") { me = null; showLogin(); throw new Error("Sign in first."); }
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : data.detail?.map?.(d => `${d.loc?.at(-1)}: ${d.msg}`).join("; ") || `Error ${r.status}`);
  return data;
}
const HOST = { github: "GitHub", bitbucket_cloud: "Bitbucket Cloud", bitbucket_dc: "Bitbucket Data Center" };
const RANK = ["critical", "high", "medium", "low", "info"];
const kept = (key, value) => value === undefined ? localStorage.getItem("ai-review:" + key) : localStorage.setItem("ai-review:" + key, value);

// ---- pages -----------------------------------------------------------------------------------
// The page covers everything, one group (0 means no group) or one project.
const scopeOf = (group, project) => project ? `project=${project}` : group != null ? `group=${group}` : "";
const baseOf = (group, project) => project ? `#/projects/${project}` : group != null ? `#/groups/${group}` : "#";
const sevCounts = open => h("span", { class: "counts" }, open ? RANK.filter(s => open[s]).map(s => h("span", {}, signOnly(s, `${open[s]} ${s}`), String(open[s]))) : null);
const runKind = r => r.status === "done" ? r.verdict : r.status === "trial" ? "trial" : r.status;
const RUN = { pass: ["pass", "Passed"], fail: ["fail", "Needs changes"], failed: ["warn", "Failed"], running: ["running", "Running"], cancelled: ["", "Cancelled"], trial: ["", "Prompt trial"] };
const runState = r => r.status === "trial" ? mark(r.verdict, "Prompt trial") : mark(...(RUN[runKind(r)] || ["", cap(r.status)]));
const runRow = (r, project, tight) => h("a", { class: "item run", href: `#/runs/${r.id}`, "data-nav": true }, signOnly(...(RUN[runKind(r)] || ["", cap(r.status)])), h("span", { class: "no" }, `#${r.number}`), h("span", { class: "name" }, r.title), h("span", { class: "end" }, r.trial && pill("Trial"), !project && (tight ? h("span", { title: r.project }, glyph(r.project)) : h("span", { class: "tag" }, glyph(r.project), r.project)), sevCounts(r.open), !tight && h("span", { class: "took" }, r.seconds == null ? "" : secs(r.seconds)), avatar(r.author), ago(r.at)));
const group_ = (title, n, sign, rows) => h("section", { class: "bunch" }, h("h2", { class: "bunchhead" }, sign, title, h("span", { class: "count" }, n)), rows);

function breakdown(m, group) {
  const sum = ids => m.projects.filter(x => ids.has(x.id)).reduce((t, x) => { for (const k in t) t[k] += x[k]; return t; }, { reviews: 0, passed: 0, raised: 0, fixed: 0, dismissed: 0, open_blocking: 0, cost: 0 });
  const row = (href, name, t, sub, off) => { const done = t.fixed + t.dismissed; return h("tr", {}, h("td", { class: "wrap" }, h("a", { class: "who", href }, sub ? h("span", { class: "glyph cx" }, icon("folder")) : glyph(name, off), h("span", {}, name), sub && h("span", { class: "small" }, sub))), [t.reviews, t.reviews ? Math.round(100 * t.passed / t.reviews) + "%" : "–", t.raised, done ? Math.round(100 * t.fixed / done) + "%" : "–", t.open_blocking, "$" + t.cost.toFixed(2)].map((x, i) => h("td", { class: "num" + (i === 4 && x ? " hot" : "") }, String(x)))); };
  const one = p => row(`#/projects/${p.id}`, p.name, sum(new Set([p.id])), "", !p.enabled), inside = g => tree.projects.filter(p => (p.group_id || 0) === g);
  const byGroup = group == null && tree.groups.length > 0;
  const rows = byGroup ? [...tree.groups.map(g => row(`#/groups/${g.id}`, g.name, sum(new Set(inside(g.id).map(p => p.id))), plural(inside(g.id).length, "project"))), ...inside(0).map(one)] : (group == null ? tree.projects : inside(+group)).map(one);
  return rows.length > 0 && card(byGroup ? "By group" : "By project", { cls: "flush" }, table([byGroup ? "Group" : "Project", "#Reviews", "#Passed", "#Findings", "#Acted on", "#Open high or critical", "#Model cost"], rows));
}
// How a number moved since the period before. `good` says which direction is an improvement, if any.
function moved(now, was, good, fmt = x => x + "%") {
  if (now == null || was == null || now === was || !was || Math.round(100 * Math.abs(now - was) / was) === 0) return null;
  const up = now > was, text = fmt(Math.round(100 * Math.abs(now - was) / was));
  return h("span", { class: "moved " + (good ? (up === (good > 0) ? "better" : "worse") : ""), title: "Compared with the period before" }, up ? "↑ " : "↓ ", text);
}
async function overview(q, group, project) {
  const here = place, days = +(q.get("days") || 30), base = project || group != null ? baseOf(group, project) : "#/";
  if (!tree.projects.length) return [empty("projects", "Add your first project", "A project is one repository. Once it is connected, ai-review reads every new pull request in it.", me.role === "admin" && btn("Add project", { icon: "plus", kind: "main", href: "#/projects/new" }))];
  here.actions = [segments("Period", [[7, "7 days"], [30, "30 days"], [90, "90 days"]], days, d => (location.hash = `${base}?days=${d}`))];
  const admin = me.role === "admin", [m, runs, mine, noise, setup] = await Promise.all([api(`/metrics?days=${days}&${scopeOf(group, project)}`), api("/runs?" + scopeOf(group, project)), project && admin && api("/projects/" + project), project && admin && api(`/projects/${project}/noise`), project && admin && !projectOf(project).last && setupCard(project)]);
  const k = m.kpi, b = m.before;
  const tile = (label, v, note, move, line) => h("div", { class: "tile" }, h("span", { class: "label" }, label), h("div", { class: "value" }, h("b", {}, v == null ? "–" : String(v)), move), h("span", { class: "small" }, note || ""), line && line.some(Boolean) && spark(line));
  const mem = m.memory.filter(x => project || x.project === m.memory.at(-1).project), names = mem.length ? Object.keys(mem.at(-1).regions).filter(n => !/flash|rom/i.test(n)).slice(0, 3) : [];
  // The newest review of each pull request that is still open.
  const seen = new Set(), newest = runs.runs.filter(r => r.status !== "trial" && !seen.has(`${r.project_id}:${r.number}`) && seen.add(`${r.project_id}:${r.number}`)), todo = newest.filter(r => r.pr_state === "open" && ["fail", "failed"].includes(runKind(r)));
  const weight = r => RANK.reduce((t, s, i) => t + (r.open?.[s] || 0) * 100 ** (4 - i), 0), all = `${project || group != null ? base : "#"}/runs`;
  return [
    setup,
    mine?.settings.features.silent && notice("", "Silent mode is on. Reviews show only here and nothing is posted to pull requests. ", link(`#/projects/${project}/settings/features`, "Turn it off when you trust the results")),
    noise?.rules.length > 0 && notice("", `The team mostly dismisses ${plural(noise.rules.length, "rule")}. `, link(`#/projects/${project}/preferences`, "Decide whether to silence")),
    h("div", { class: "tiles" },
      tile("Reviews", k.reviews, `${plural(k.pull_requests, "pull request")}${k.failed_runs ? `, ${k.failed_runs} failed` : ""}`, moved(k.reviews, b.reviews, 0), m.reviews),
      tile("Passed the gate", k.pass_rate == null ? null : k.pass_rate + "%", "of reviews", k.pass_rate != null && b.pass_rate != null && k.pass_rate !== b.pass_rate && h("span", { class: "moved " + (k.pass_rate > b.pass_rate ? "better" : "worse"), title: "Compared with the period before" }, `${k.pass_rate > b.pass_rate ? "↑" : "↓"} ${Math.abs(k.pass_rate - b.pass_rate)} pts`), m.passed),
      tile("Open high or critical", k.open_blocking, "findings"),
      tile("Acted on", k.accepted == null ? null : k.accepted + "%", k.decided ? `of ${k.decided} closed findings` : "none closed yet"),
      tile("Time to review", secs(k.median_seconds), "median", moved(k.median_seconds, b.median_seconds, -1)),
      tile("Time to merge", k.median_hours_to_merge == null ? null : k.median_hours_to_merge + " h", "median", moved(k.median_hours_to_merge, b.median_hours_to_merge, -1)),
      tile("Model cost", "$" + k.cost.toFixed(2), `${(k.tokens / 1000).toLocaleString(undefined, { maximumFractionDigits: 0 })}K tokens, estimate`, moved(k.cost, b.cost, 0), m.spend)),
    h("div", { class: "grid" },
      card("Needs attention", { note: "Open pull requests with findings that block them", end: h("a", { href: all }, "All reviews"), cls: "flush" }, todo.length ? h("div", { class: "items" }, todo.sort((x, y) => weight(y) - weight(x)).slice(0, 7).map(r => runRow(r, project, true))) : h("p", { class: "calm" }, icon("check"), "Nothing is waiting for changes.")),
      card("Latest reviews", { end: h("a", { href: all }, "All reviews"), cls: "flush" }, newest.length ? h("div", { class: "items" }, newest.slice(0, 7).map(r => runRow(r, project, true))) : h("p", { class: "calm" }, "They start when a pull request is opened."))),
    h("div", { class: "grid" },
      card("Findings raised and fixed", { end: legend(["Raised", "Fixed"]) }, columns(m.days, [{ name: "Raised", values: m.raised, cls: "b1" }, { name: "Fixed", values: m.fixed, cls: "b2" }], v => String(+v.toFixed(1))),
        asTable(["Day", "#Raised", "#Fixed"], m.days.map((d, i) => [day(d), m.raised[i], m.fixed[i]]).filter(r => r[1] || r[2]))),
      card("Findings by category", {}, m.categories.length ? hbars(m.categories, cap) : h("p", { class: "small" }, "No findings in this period.")),
      names.length > 0 && card(`Memory fill, ${mem.at(-1).project}`, { end: legend(names) }, lines(mem, names, 85), asTable(["Review", ...names.map(n => "#" + n)], mem.map(p => [when(p.at), ...names.map(n => (p.regions[n] ?? "–") + "%")]))),
      card("Model cost per day", {}, columns(m.days, [{ name: "Cost", values: m.spend, cls: "b1" }], v => "$" + v.toFixed(2), false), asTable(["Day", "#Cost"], m.days.map((d, i) => [day(d), "$" + m.spend[i].toFixed(2)]).filter((_, i) => m.spend[i])))),
    !project && breakdown(m, group),
    m.rules.length > 0 && card("Rules and their outcome", { note: "A rule that is mostly dismissed is noise. ai-review suggests silencing it under the project's Team preferences.", cls: "flush" },
      table(["Rule", "Outcome", "#Found", "#Fixed", "#Dismissed", "#Open"], m.rules.map(r => { const parts = [["fixed", r.fixed], ["dismissed", r.dismissed], ["open", r.open]].filter(x => x[1]); return h("tr", {}, h("td", { class: "wrap" }, h("span", { class: "small" }, r.tool === "ai" ? "AI" : r.tool, " / "), r.rule), h("td", {}, h("div", { class: "split3", "aria-hidden": "true" }, parts.map(([c, n]) => { const i = h("i", { class: c }); i.style.flexGrow = n; return i; }))), [r.total, r.fixed, r.dismissed, r.open].map(n => h("td", { class: "num" }, String(n)))); }))),
  ];
}

async function clearReviews(p) {
  if (!await ask(`Clear all reviews of ${p.name}?\n\nIts reviews, findings and statistics are deleted for good. Settings, wiki, preferences and model costs stay. Comments already on pull requests stay there, and the next review of an open pull request may repeat them.`)) return;
  const r = await api(`/projects/${p.id}/reviews`, "DELETE"); await render(); toast(`${plural(r.removed, "review")} cleared.`);
}
async function deleteProject(p) {
  if (!await ask(`Delete ${p.name}?\n\nIts settings, reviews, wiki, preferences and statistics are deleted for good. The repository and the comments on its pull requests stay as they are.`)) return;
  await api("/projects/" + p.id, "DELETE"); toast(`${p.name} is deleted.`);
  if (location.hash === "#/projects") await render(); else location.hash = "#/projects";
}
const VIEWS = [["", "All"], ["fail", "Needs changes"], ["pass", "Passed"], ["running", "Running"], ["failed", "Failed"], ["cancelled", "Cancelled"], ["trial", "Trials"]];
async function runsPage(q, group, project) {
  const here = place, [d, jobs] = await Promise.all([api("/runs?" + scopeOf(group, project)), api("/jobs?" + scopeOf(group, project))]), active = jobs.filter(j => j.kind === "review" && (j.active || j.state === "paused"));
  const admin = me.role === "admin", list = h("div", { class: "items" }), count = v => d.runs.filter(r => !v || runKind(r) === v).length;
  let view = q.get("show") || "", by = kept("runs-by") || "day", text = "";
  const dayOf = t => { const x = new Date(t + "Z"), n = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(x).setHours(0, 0, 0, 0)) / 864e5); return n <= 0 ? "Today" : n === 1 ? "Yesterday" : n < 7 ? x.toLocaleDateString(undefined, { weekday: "long" }) : n < 31 ? "Earlier this month" : x.toLocaleDateString(undefined, { month: "long", year: "numeric" }); };
  const draw = () => {
    const words = text.toLowerCase().split(/\s+/), rows = d.runs.filter(r => (!view || runKind(r) === view) && words.every(w => `#${r.number} ${r.title} ${r.author} ${r.project}`.toLowerCase().includes(w))), bunches = new Map();
    for (const r of rows) { const k = by === "day" ? dayOf(r.at) : by === "project" ? r.project : runKind(r); bunches.set(k, [...(bunches.get(k) || []), r]); }
    const order = VIEWS.map(v => v[0]), sorted = [...bunches]; if (by === "result") sorted.sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
    list.replaceChildren(...(sorted.length ? sorted.map(([k, rs]) => group_(by === "result" ? RUN[k]?.[1] || cap(k) : k, rs.length, by === "result" ? signOnly(...(RUN[k] || ["", cap(k)])) : by === "project" ? glyph(k) : null, rs.map(r => runRow(r, project || by === "project")))) : [h("p", { class: "calm" }, "No review matches.")]));
  };
  here.actions = [project && admin && d.runs.length > 0 && btn("", { icon: "trash", kind: "ghost", label: "Clear reviews", onclick: act(() => clearReviews(projectOf(project))) }), project && admin && btn("Review a pull request", { icon: "play", kind: "main", onclick: act(() => startReview(project)) })];
  if (d.runs.length) draw();
  return [active.slice(0, 5).map(j => jobCard(project ? j : { ...j, title: `${j.title}, ${j.project}` }, { then: refresh })),
    d.failed.length > 0 && h("details", { class: "notice bad" }, h("summary", {}, icon("warn"), `${plural(d.failed.length, "job")} failed lately`), h("div", {}, d.failed.map(f => h("p", { class: "wrap" }, h("strong", {}, cap(f.kind)), ` ${project ? "" : f.project + ", "}${when(f.at)}: ${f.error}`)), link(`${baseOf(group, project)}/activity`, "Open their logs"))),
    d.runs.length ? [h("div", { class: "tools" }, segments("Result", VIEWS.map(([v, t]) => [v, t, count(v)]).filter(([v, , n]) => !v || n), view, v => { view = v; draw(); }), h("span", { class: "grow" }), searchBox("Title, number or author", e => { text = e.target.value; draw(); }),
      h("label", { class: "inline" }, "Group by", h("select", { onchange: e => { by = e.target.value; kept("runs-by", by); draw(); } }, [["day", "Day"], ["result", "Result"], !project && ["project", "Project"]].filter(Boolean).map(([v, t]) => h("option", { value: v, selected: v === by }, t))))), list, d.runs.length === 100 && h("p", { class: "small" }, "The newest 100 reviews are shown.")]
      : !active.length && empty("reviews", "No reviews yet", "They start when a pull request is opened.", project && admin && btn("Review a pull request", { kind: "main", onclick: act(() => startReview(project)) }))];
}

const fillBar = (pct, over = "") => { const i = h("i"); i.style.width = Math.min(pct, 100) + "%"; return h("div", { class: "meter" + (over || (pct >= 95 ? " bad" : pct >= 85 ? " warn" : "")) }, i); };
function memoryCard(m) {
  return card("Memory fitment", { cls: "flush" },
    table(["Region", "Fill", "#Used", "#Size", "#This change"], m.regions.map(r => h("tr", {}, h("td", {}, h("strong", {}, r.name)), h("td", { class: "fill" }, h("div", {}, fillBar(r.pct), `${r.pct}%`)), h("td", { class: "num" }, bytes(r.used)), h("td", { class: "num" }, bytes(r.size)), h("td", { class: "num" }, r.delta == null ? "–" : (r.delta > 0 ? "+" : "") + bytes(r.delta))))),
    (m.stack || m.moves.length > 0) && h("div", { class: "pad" }, m.stack && h("p", {}, h("strong", {}, "Worst-case stack "), `${bytes(m.stack.worst)}${m.stack.size ? ` of ${bytes(m.stack.size)} reserved` : ""}`, h("br"), h("span", { class: "path" }, m.stack.path.map((x, i) => [i > 0 && icon("chevron"), h("code", {}, x)]))),
      m.stack?.uncounted?.length > 0 && h("p", { class: "small" }, `Not counted, stack use unknown: ${m.stack.uncounted.join(", ")}`)),
    m.moves.length > 0 && [h("div", { class: "pad" }, h("h3", {}, "Placement plan"), h("p", { class: "small" }, m.profiled ? "Based on measured cycles." : "Based on names and interrupt call paths. Confirm with a profile.")), table(["Symbol", "#Size", "From", "To", "Why"], m.moves.map(x => h("tr", {}, h("td", {}, h("code", {}, x.symbol)), h("td", { class: "num" }, bytes(x.size)), h("td", {}, x.from), h("td", {}, x.to), h("td", {}, x.why))))]);
}
function wikiCard(r) {
  const c = r.metrics.context, rules = r.summary.rules || [], pages = l => l.map(p => h("a", { class: "pill", href: `#/projects/${r.project_id}/wiki?page=${encodeURIComponent(p)}` }, p));
  if (!c.rules_checked && !c.wiki_pages.length && !c.wiki_looked_up?.length) return null;
  const order = ["broken", "unclear", "followed"], name = { broken: ["fail", "Broken"], unclear: ["", "Unclear"], followed: ["pass", "Followed"] };
  return card("Wiki rules", { note: c.rules_checked > 0 && `${plural(c.rules_checked, "rule")} held against this change, ${rules.length} touched by it.`, cls: "flush" },
    rules.length > 0 && table(["Result", "Rule", "Page", "Why"], [...rules].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status)).map(x => h("tr", {}, h("td", { class: "nowrap" }, mark(...name[x.status])), h("td", {}, inlineMd(x.rule)), h("td", {}, link(x.url.slice(x.url.indexOf("#")), x.page)), h("td", {}, inlineMd(x.note))))),
    h("div", { class: "pad" }, c.wiki_pages.length > 0 && h("p", { class: "small pills" }, "Given to the model", pages(c.wiki_pages)), c.wiki_looked_up?.length > 0 && h("p", { class: "small pills" }, "Looked up by it", pages(c.wiki_looked_up))));
}
// One finding: its first paragraph is the heading, the rest opens below it.
function findingRow(f, open, byFile) {
  const cut = f.message.search(/\n\s*\n|\n\s*```/), title = cut < 0 ? f.message : f.message.slice(0, cut), rest = cut < 0 ? "" : f.message.slice(cut).trim(), spot = f.path && f.path + (f.line ? `:${f.line}` : "");
  return h("details", { class: "finding" + (f.status === "open" ? "" : " closed"), open },
    h("summary", { "data-nav": true }, signOnly(f.severity, cap(f.severity)), h("span", { class: "name" }, inlineMd(title.replace(/\s*\n\s*/g, " "))), h("span", { class: "end" }, f.status !== "open" && pill(cap(f.status)), spot && h("code", { class: "spot", title: spot }, byFile ? (f.line ? `line ${f.line}` : "file") : spot))),
    h("div", { class: "inside" }, rest && md(rest), f.fix && [h("h3", {}, "How to fix"), md(f.fix)],
      f.suggestion != null && [h("h3", {}, `Replace ${f.line === f.end_line ? "line " + f.line : `lines ${f.line} to ${f.end_line}`} with`), f.suggestion ? code(f.suggestion) : h("p", { class: "small" }, "Nothing. Delete it.")],
      h("div", { class: "bar foot2" }, h("span", { class: "small wrap grow" }, `${cap(f.severity)}, ${f.category || "general"}, ${f.tool === "ai" ? "found by the AI model" : "found by " + f.tool}, rule `, h("code", {}, f.rule)), spot && btn("Copy place", { icon: "copy", kind: "ghost", onclick: () => copy(spot) }),
        me.role === "admin" && f.id && f.status !== "fixed" && btn(f.status === "open" ? "Dismiss" : "Reopen", { onclick: act(async () => { await api("/findings/" + f.id, "PATCH", { status: f.status === "open" ? "dismissed" : "open" }); await render(); toast(f.status === "open" ? "Dismissed." : "Open again."); }) }))));
}
function findingsCard(r) {
  const sorted = [...r.findings].sort((a, b) => RANK.indexOf(a.severity) - RANK.indexOf(b.severity) || a.path.localeCompare(b.path) || a.line - b.line), isOpen = f => f.status === "open", n = sorted.filter(isOpen).length;
  let show = "open", by = kept("findings-by") || "severity", text = "", wide = null; const box = h("div", { class: "items" }), many = btn("Expand all", { kind: "ghost", onclick: () => { wide = !wide; draw(); } });
  const draw = () => {
    const rows = sorted.filter(f => (show === "open") === isOpen(f) && text.toLowerCase().split(/\s+/).every(w => `${f.message} ${f.path} ${f.tool}/${f.rule} ${f.category}`.toLowerCase().includes(w))), bunches = new Map();
    for (const f of rows) { const k = by === "file" ? f.path || "Whole change" : f.severity; bunches.set(k, [...(bunches.get(k) || []), f]); }
    const first = rows.find(f => ["critical", "high"].includes(f.severity));
    many.textContent = wide ? "Collapse all" : "Expand all"; many.hidden = rows.length < 2;
    box.replaceChildren(...(rows.length ? [...bunches].map(([k, fs]) => group_(by === "file" ? h("span", { class: "mono" }, k) : cap(k), fs.length, by === "file" ? icon("file") : null, fs.map(f => findingRow(f, wide ?? (show === "open" && f === first), by === "file")))) : [h("p", { class: "calm" }, show === "open" && !text && icon("check"), text ? "No finding matches." : show === "open" ? "No open findings." : "None closed yet.")]));
  };
  draw();
  return h("section", { class: "findings" }, h("div", { class: "tools" }, h("h2", {}, "Findings"), segments("Findings", [["open", "Open", n], ["closed", "Closed", sorted.length - n]], show, v => { show = v; wide = null; draw(); }), h("span", { class: "grow" }), many, sorted.length > 4 && searchBox("Find in the findings", e => { text = e.target.value; draw(); }),
    h("label", { class: "inline" }, "Group by", h("select", { onchange: e => { by = e.target.value; kept("findings-by", by); draw(); } }, [["severity", "Severity"], ["file", "File"]].map(([v, t]) => h("option", { value: v, selected: v === by }, t))))), box);
}
const prop = (label, ...value) => h("div", { class: "prop" }, h("dt", {}, label), h("dd", {}, value));
async function runPage(q, id) {
  const here = place, r = await api("/runs/" + id), s = r.summary, admin = me.role === "admin";
  Object.assign(here, { project: r.project_id, tab: "runs", trail: [[`#/projects/${r.project_id}/runs`, "Reviews"], ["", `#${r.number}`]] });
  here.actions = [r.job && btn("Log", { icon: "activity", kind: "ghost", href: `#/jobs/${r.job.id}` }), admin && !r.job?.active && btn("Review again", { icon: "retry", kind: "ghost", onclick: act(async () => { await api(`/projects/${r.project_id}/review`, "POST", { number: r.number }); location.hash = `#/projects/${r.project_id}/runs`; toast("The review is queued."); }) }), r.url && h("a", { class: "btn main", href: r.url, rel: "noreferrer", target: "_blank" }, icon("out"), "Open pull request")];
  const open = {}; for (const f of r.findings) if (f.status === "open") open[f.severity] = (open[f.severity] || 0) + 1;
  const TOOL = { ok: "pass", passed: "pass", failed: "fail", error: "fail", skipped: "", running: "running" }, mem = r.metrics.memory, total = Object.values(open).reduce((a, b) => a + b, 0);
  return [h("div", { class: "issue" }, h("div", {}, h("h2", { class: "page" }, r.title, h("span", { class: "no" }, ` #${r.number}`)), h("div", { class: "byline" }, h("span", { class: "short" }, runState(r), sevCounts(open)), avatar(r.author), h("strong", {}, r.author), h("span", {}, `Reviewed ${when(r.at)} at commit`), h("code", {}, r.sha.slice(0, 10)))),
    h("div", {}, r.trial && notice("", "This was a trial of prompts. Nothing was posted to the pull request, and it does not count in the metrics."), s.silent && notice("", "Silent mode was on, so nothing was posted to the pull request."), r.error && notice("bad", r.error), r.job?.active && r.status === "running" && jobCard(r.job, { then: refresh }), (s.notes || []).map(n => notice("care", n)),
      s.summary && h("div", { class: "lead" }, md(s.summary)),
      findingsCard(r),
      s.requirements?.length > 0 && card("Requirements", { cls: "flush" }, table(["Requirement", "Status", "Note"], s.requirements.map(x => h("tr", {}, h("td", {}, x.item), h("td", { class: "nowrap" }, mark({ met: "pass", missing: "fail", partial: "warn" }[x.status] || "", cap(x.status))), h("td", {}, inlineMd(x.note)))))),
      r.metrics.context && r.metrics.ai && wikiCard(r), mem && memoryCard(mem),
      r.tools.some(t => t.detail) && h("details", { class: "card flush" }, h("summary", {}, "Output of the tools"), h("div", { class: "pad" }, r.tools.filter(t => t.detail).map(t => [h("h3", {}, t.name), t.detail.length > 120 || t.detail.includes("\n") ? h("pre", {}, t.detail) : h("p", { class: "small wrap" }, t.detail)])))),
    h("aside", { class: "rail", "aria-label": "About this review" }, h("dl", {},
        prop("Result", runState(r)), s.risk && prop("Risk", mark({ high: "high", medium: "medium", low: "low" }[s.risk] || "info", cap(s.risk)), h("p", { class: "small" }, s.risk_reason)),
        prop("Open", total ? RANK.filter(x => open[x]).map(x => h("div", {}, mark(x, `${open[x]} ${x}`))) : "No findings"),
        s.since && prop("Since the last", h("a", { href: `#/runs/${s.since.run}` }, `${s.since.fixed} fixed, ${s.since.new.length} new`), h("p", { class: "small" }, `${s.since.open} still open`)),
        s.review_minutes && prop("Time for a person", `About ${s.review_minutes} min`), s.reviewers?.length > 0 && prop("Suggested reviewers", s.reviewers.map(x => h("div", { class: "who" }, avatar(x), x))),
        prop("Project", h("a", { class: "who", href: `#/projects/${r.project_id}` }, glyph(r.project), r.project)), r.metrics.seconds != null && prop("Took", secs(r.metrics.seconds)), r.metrics.diff_coverage != null && prop("Tested lines", `${typeof r.metrics.diff_coverage === "object" ? r.metrics.diff_coverage.pct ?? "–" : r.metrics.diff_coverage}%`)),
      mem && [h("h3", {}, "Memory"), mem.regions.map(x => h("div", { class: "region" }, h("span", {}, x.name), fillBar(x.pct), h("span", {}, x.pct + "%")))],
      r.tools.length > 0 && [h("h3", {}, "Checks"), h("ul", { class: "list checks" }, r.tools.map(t => h("li", {}, signOnly(TOOL[t.status] ?? "", cap(t.status)), h("span", { class: "wrap" }, t.name), h("span", { class: "small" }, t.seconds == null ? cap(t.status) : t.seconds + " s"))))]))];
}

async function startReview(id) { const n = await askFor("Review a pull request", "Pull request number", { type: "number", min: 1, step: 1 }, "Start the review"); if (n) { await api(`/projects/${id}/review`, "POST", { number: +n }); toast("The review is queued."); if (location.hash === `#/projects/${id}/runs`) await render(); else location.hash = `#/projects/${id}/runs`; } }
async function projectsPage(q, group) {
  const here = place, admin = me.role === "admin", inside = g => tree.projects.filter(p => (p.group_id || 0) === g), m = await api(`/metrics?days=30&${scopeOf(group)}`), part = Object.fromEntries(m.projects.map(x => [x.id, x]));
  const line = p => { const x = part[p.id]; return h("div", { class: "item project" }, h("a", { class: "cover", href: `#/projects/${p.id}`, "data-nav": true, "aria-label": p.name }), glyph(p.name, !p.enabled), h("span", { class: "name" }, h("strong", {}, p.name), h("span", { class: "small" }, `${p.repo} on ${HOST[p.provider]}`)), h("span", { class: "end" }, !p.enabled && pill("Off"),
    h("span", { class: "stat" }, x ? plural(x.reviews, "review") : "No reviews"), h("span", { class: "stat" }, x?.open_blocking > 0 ? mark("high", `${x.open_blocking} open`) : ""), h("span", { class: "stat" }, p.last ? h("a", { href: `#/runs/${p.last.id}`, title: `Last review ${when(p.last.at)}` }, runState(p.last)) : mark("", "Not reviewed")),
    admin && [btn("", { icon: "settings", kind: "ghost", href: `#/projects/${p.id}/settings`, label: `Settings of ${p.name}` }), btn("", { icon: "trash", kind: "ghost", label: `Delete ${p.name}`, onclick: act(() => deleteProject(p)) })])); };
  const none = h("p", { class: "calm" }, "No projects here yet."), addGroup = act(async () => { const n = await askFor("Add a group", "Name", { maxLength: 120, placeholder: "Firmware team" }, "Add group"); if (n) { await api("/groups", "POST", { name: n }); await render(); } });
  here.actions = admin && [group == null && btn("Add group", { icon: "folder", kind: "ghost", onclick: addGroup }), btn("Add project", { icon: "plus", kind: "main", href: `#/projects/new${group > 0 ? `?group=${group}` : ""}` })];
  if (group != null) return [h("div", { class: "items" }, inside(+group).length ? inside(+group).map(line) : none)];
  if (!tree.projects.length && !tree.groups.length) return [empty("projects", "No projects yet", "Each project is one repository with its own settings, wiki, code graph and container.", admin && btn("Add project", { icon: "plus", kind: "main", href: "#/projects/new" }))];
  return [h("p", { class: "sub" }, "Each project is one repository with its own settings, wiki, code graph and container. Numbers are for the last 30 days."), h("div", { class: "items" },
    tree.groups.map(g => group_(h("span", {}, link(`#/groups/${g.id}`, g.name), g.description && h("span", { class: "small" }, "  " + g.description)), inside(g.id).length, icon("folder"), inside(g.id).length ? inside(g.id).map(line) : none)),
    inside(0).length > 0 && group_("No group", inside(0).length, icon("projects"), inside(0).map(line)))];
}

// The group's own page: its name, and the settings its projects follow.
function groupGeneral(id) {
  const g = groupOf(id), n = tree.projects.filter(p => p.group_id === g.id).length, name = h("input", { value: g.name, required: true, maxLength: 120 }), about = h("textarea", { value: g.description, maxLength: 1000 });
  return [h("form", { "data-guard": true, onsubmit: act(async () => { await api("/groups/" + id, "PUT", { name: name.value, description: about.value }); await render(); toast("Saved."); }) }, card("General", { note: "Move a project into this group on its own settings page, under General." }, h("div", { class: "fields" }, field("Name", name), field("Description", about))), saveBar()),
    danger(["Delete this group", n ? `Its ${plural(n, "project")} will stay, without a group, and keep the settings they have now.` : "It has no projects.", "Delete group", async () => { if (await ask(`Delete the group ${g.name}? Its projects stay.`)) { await api("/groups/" + id, "DELETE"); location.hash = "#/projects"; } }])];
}
const saveBar = (...more) => h("div", { class: "savebar" }, h("span", { class: "small" }, "You have unsaved changes"), more, h("button", { class: "main" }, "Save"));
// What deletes something, apart from the rest of the settings.
const danger = (...rows) => h("section", { class: "card danger" }, rows.map(([title, text, word, fn]) => h("div", { class: "field" }, h("strong", {}, title), h("p", { class: "small" }, text), h("div", { class: "ctl" }, h("button", { type: "button", class: "bad", onclick: act(fn) }, word)))));

// The settings form is built from the server's schema, so a new option needs no work here.
const WORDS = { style: "Check code style", from_code: "Learn from the existing code", group_settings: "Follow the group's settings", silent: "Silent mode", since_last: "What changed since the last review", describe: "Write the title and description", noise: "Suggest silencing noisy rules", blood_graph: "Build the code graph with Blood", lines: "Comment length (lines)", code: "Show code examples", tone: "Tone", learn: "Learn from agreed and liked comments", summary_lines: "Summary length (lines)", risk: "Risk and review time", requirements: "Requirements not met", wiki_rules: "Wiki rules", callers: "Callers not updated", memory: "Memory fitment", questions: "Questions for the author", walkthrough: "Walkthrough of the files", more_findings: "Other findings",
  races: "Shared data races", dma: "Cache and DMA safety", data_cache: "Data cache", cache_line: "Cache line (bytes)", atomic_bytes: "Largest atomic access (bytes)", multi_core: "Several cores share memory", lock_functions: "Lock and unlock functions", dma_transmit: "DMA transmit functions", dma_receive: "DMA receive functions", cache_clean: "Cache clean functions", cache_invalidate: "Cache invalidate functions", ai: "Use the AI model", on_push: "Review every push", drafts: "Review drafts", verify: "Double-check findings", inline_from: "Comment inline from", max_inline: "Inline comments, at most", ignore: "Ignored paths", trigger: "Chat name", max_diff_lines: "Lines to review, at most",
  max_lines: "Pull request size limit", require_ticket: "Require a Jira ticket", leaks: "Memory leaks", misra: "MISRA C", max_complexity: "Complexity limit", dependencies: "Vulnerable dependencies", command: "Build command", defines: "Compiler flags", include_dirs: "Include folders", elf: "ELF file",
  warn_pct: "Warn at (% full)", fail_pct: "Fail at (% full)", max_growth_bytes: "TCM growth limit (bytes)", reserve_pct: "ITCM to keep free (%)", profile: "Cycle profile", entry: "Entry function", dma_reaches_dtcm: "DMA can reach DTCM", base_url: "Server address", key_type: "Send the key as", fallback: "Allow a fallback model", check_certificate: "Check the server's certificate", provider: "Provider", price_input: "Input price", price_output: "Output price", review: "Review", chat: "Chat", wiki: "Wiki writing", confluence_url: "Confluence address", jira_url: "Jira address", docling_url: "Docling address", confluence_rate: "Requests per minute", jira_rate: "Requests per minute",
  max_documents: "Documents, at most", update: "Update the wiki", image: "Container image", cpus: "CPUs", memory_mb: "Memory (MB)", run_fork_code: "Run code from forks", api_url: "Server address", monthly_budget_usd: "Monthly model budget (USD)", custom: "Commands", timeout: "Time limit (seconds)" };
const OPTION = { 0: "Automatic", anthropic: "Claude", openai: "OpenAI", compatible: "OpenAI-compatible server", bearer: "Bearer token (standard)", x_api_key: "x-api-key header", natural: "Natural, like a colleague", direct: "Direct", teaching: "Teaching" };
const LONG = /guidelines|command$/;
function control(name, sc, value, root) {
  if (sc.$ref) sc = { ...root.$defs[sc.$ref.split("/").pop()], ...sc };
  const id = "f-" + Math.random().toString(36).slice(2), title = WORDS[name] || cap(name.replaceAll("_", " ")), note = sc.description && h("p", { class: "small" }, sc.description);
  if (sc.type === "boolean") { const c = h("input", { type: "checkbox", id, checked: value }); return { el: h("div", { class: "field check" }, h("label", { htmlFor: id }, title), c, note), get: () => c.checked }; }
  let c, get;
  if (sc.enum) { c = h("select", { id }, sc.enum.map(o => h("option", { value: o, selected: o === value }, OPTION[o] || cap(String(o))))); get = () => sc.enum.find(o => String(o) === c.value); }
  else if (sc.type === "array" && sc.items?.type === "string") { c = h("textarea", { id, class: "code", value: value.join("\n") }); get = () => c.value.split("\n").map(x => x.trim()).filter(Boolean); }
  else if (sc.type === "array") {
    const fields = Object.keys(root.$defs[sc.items.$ref.split("/").pop()].properties);
    c = h("textarea", { id, class: "code", value: value.length ? JSON.stringify(value, null, 2) : "", placeholder: JSON.stringify([Object.fromEntries(fields.map(f => [f, "…"]))]) });
    get = () => { try { return c.value.trim() ? JSON.parse(c.value) : []; } catch { throw new Error(`${title}: this is not valid JSON.`); } };
  } else if (sc.type === "number" || sc.type === "integer") { c = h("input", { id, type: "number", step: "any", value }); get = () => { if (c.value === "") throw new Error(`${title} needs a number.`); return +c.value; }; }
  else { c = LONG.test(name) ? h("textarea", { id, value, class: name === "guidelines" ? "" : "code" }) : h("input", { id, value }); get = () => c.value.trim(); }
  return { el: h("div", { class: "field" + (c.tagName === "TEXTAREA" && (name === "guidelines" || sc.type === "array" && sc.items?.type !== "string") ? " wide" : "") }, h("label", { htmlFor: id }, title), c, note), get };
}
// The settings pages of a project. Those with a list show these fields; an unlisted field goes where its section says.
const CONNECT = { host: "Git repo", webhook: "Webhook", confluence: "Confluence", jira: "Jira", model: "Language model" };
const SECTIONS = { review: "What to review and post", comments: "Comments and summary", features: "Optional features", gate: "Merge gate", checks: "Checks", style: "Code style", build: "Build, tests and leak checks", embedded: "Embedded memory fitment", firmware: "Interrupts, tasks and DMA", knowledge: "Wiki updates", sandbox: "Container", prompts: "Prompts", custom: "Other tools" };
const FIELDS = { style: ["checks.style", "style.from_code"], confluence: ["knowledge.confluence_url", "knowledge.confluence_rate"], jira: ["knowledge.jira_url", "knowledge.jira_rate"], model: ["review.ai", "review.model", "review.effort", ".monthly_budget_usd"] };
const SIGN = { general: "box", host: "branch", webhook: "webhook", confluence: "wiki", jira: "check", model: "spark", review: "reviews", comments: "chat", features: "plus", gate: "gate", checks: "check", style: "file", build: "hammer", embedded: "chip", firmware: "activity", knowledge: "wiki", sandbox: "projects", prompts: "edit", custom: "settings" };
const checkList = rs => h("div", { role: "status" }, card("Connections", { cls: "flush" }, table(["Service", "Result", "Details"], rs.map(r => h("tr", {}, h("td", {}, r.name), h("td", {}, r.ok === null ? mark("", "Off") : mark(r.ok ? "pass" : "fail", r.ok ? "Works" : "Failed")), h("td", { class: "wrap" }, r.message))))));
// A password box for a value the server holds but never sends back, with a way to remove it.
function secretBox(input, label, saved, removable = true) {
  let gone = false; const b = h("button", { type: "button", class: "link small" }, "Remove");
  if (saved) input.placeholder = "Saved. Type to replace it.";
  b.onclick = () => { gone = !gone; input.value = ""; input.disabled = gone; input.placeholder = gone ? "Removed when you save." : "Saved. Type to replace it."; b.textContent = gone ? "Keep it" : "Remove"; };
  input.id = "s-" + Math.random().toString(36).slice(2);
  return { el: h("div", { class: "field" }, h("label", { htmlFor: input.id }, label), h("div", { class: "ctl" }, input, saved && removable && b)), get: () => gone ? null : input.value };
}
// One certificate as rows a person can compare with what their IT department says.
const certRow = (c, ...end) => h("tr", {}, h("td", { class: "wrap" }, h("strong", {}, c.subject), h("div", { class: "small" }, c.own ? "Its own authority" : `Issued by ${c.issuer}`), c.names.length > 0 && h("div", { class: "small" }, "For " + c.names.join(", "))),
  h("td", { class: "wrap" }, h("code", {}, c.fingerprint)), h("td", { class: "nowrap" }, new Date(c.expires + "Z").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })), h("td", {}, end));
function certificateCard(list, address, look) {
  const text = h("textarea", { class: "code", placeholder: "-----BEGIN CERTIFICATE-----" }), file = h("input", { type: "file", accept: ".pem,.crt,.cer,.ca-bundle" }), url = h("input", { value: address, placeholder: "https://llm.example.com:8443" }), found = h("div", { role: "status" });
  file.addEventListener("change", async () => { if (file.files[0]) text.value = await file.files[0].text(); });
  const trust = async pem => { await api("/certificates", "POST", { pem }); toast("Trusted."); await render(); };
  const show = async () => {
    const chain = await api("/certificates/show", "POST", { url: url.value.trim() });
    found.replaceChildren(h("p", {}, "The server shows this. Compare the fingerprint with one you got another way, such as from your IT department, before you trust it. The authority is the better choice, since it still works after the server's certificate is renewed."),
      table(["Certificate", "SHA-256 fingerprint", "Expires", ""], chain.map(c => certRow(c, h("button", { type: "button", onclick: act(() => trust(c.pem)) }, "Trust")))));
  };
  if (look) act(show)({ currentTarget: { tagName: "" } });
  const el = card("Certificates", { note: "Public authorities are trusted already. If a server uses a certificate from your company or one it made itself, add that here. It then counts for the model, the Git host, Confluence and Jira." },
    list.length > 0 && table(["Certificate", "SHA-256 fingerprint", "Expires", ""], list.map(c => certRow(c, h("button", { class: "link", onclick: act(async () => { if (await ask(`Stop trusting ${c.subject}?`)) { await api("/certificates/" + c.id, "DELETE"); await render(); } }) }, "Remove")))),
    h("div", { class: "cols" },
      h("form", { onsubmit: act(() => trust(text.value)) }, h("h3", {}, "Add a file or text"), h("label", { class: "f" }, h("span", {}, "PEM file"), file), h("label", { class: "f" }, h("span", {}, "Or paste it"), text), h("p", {}, h("button", {}, "Trust this certificate"))),
      h("form", { onsubmit: act(show) }, h("h3", {}, "Read it from a server"), h("label", { class: "f" }, h("span", {}, "Address"), url), h("p", {}, h("button", {}, "Show its certificate")))), found);
  el.id = "certificates"; return el;
}
async function serverPage() {
  const d = await api("/llm"), fs = Object.fromEntries(Object.entries(d.schema.properties).map(([n, sc]) => [n, control(n, sc, d.settings[n], d.schema)])), out = h("div", { id: "checks" });
  const at = n => fs[n].el.querySelector("input, select"), keyBox = h("div"), note = h("span"), forClaude = ["key_type", "fallback"], forOthers = ["price_input", "price_output"];
  let key;
  // Each provider keeps its own key, model and address, so changing the choice never mixes them.
  const kept = { [d.settings.provider]: [d.settings.model, d.settings.base_url] }; let shown = d.settings.provider;
  const pick = () => {
    const who = at("provider").value, claude = who === "anthropic", state = d.keys[who];
    if (who !== shown) { kept[shown] = [at("model").value, at("base_url").value]; [at("model").value, at("base_url").value] = kept[who] || ["", ""]; shown = who; }
    key = secretBox(h("input", { type: "password", autocomplete: "off" }), "Key", state === "saved"); keyBox.replaceChildren(key.el);
    at("model").placeholder = claude ? d.default_model : ""; at("base_url").placeholder = { anthropic: "https://api.anthropic.com", openai: "https://api.openai.com/v1", compatible: "" }[who];
    for (const n of forClaude) fs[n].el.hidden = !claude; for (const n of forOthers) fs[n].el.hidden = claude;
    note.textContent = { saved: "A key is saved here, encrypted.", environment: "Using the key from the server's environment. A key saved here takes its place.", "": who === "compatible" ? "No key saved. Many self-hosted servers do not need one." : "No key yet. Reviews run with tools only until you add one." }[state];
  };
  at("provider").addEventListener("change", pick); pick();
  const save = async () => { const k = key.get(); await api("/llm", "PUT", { settings: Object.fromEntries(Object.entries(fs).map(([n, f]) => [n, f.get()])), key: k === null ? null : k.trim() }); };
  return serverFrame([h("form", { "data-guard": true, onsubmit: act(async () => { await save(); await render(); toast("Saved."); }) }, card("Language model", { note: "Every project uses this. A project can still pick its own model, effort, budget and prompts." }, notice("", note),
      h("div", { class: "fields" }, fs.provider.el, keyBox, Object.entries(fs).filter(([n]) => n !== "provider").map(([, f]) => f.el))),
      saveBar(h("button", { type: "button", onclick: act(async () => { await save(); const r = await api("/llm/test", "POST"), url = at("base_url").value || at("base_url").placeholder; await render(); $("#checks")?.replaceChildren(checkList([r]));
        if (r.tls === "unknown") { const list = await api("/certificates"); $("#certificates")?.replaceWith(certificateCard(list, url, true)); } }) }, "Save and test"))), out, h("div", { id: "certificates" })]);
}
const sideNav = (label, items) => h("nav", { class: "sub-nav", "aria-label": label }, items.map(([title, links]) => [title && h("h3", {}, title), h("ul", { class: "list" }, links.map(([href, text, on]) => h("li", {}, h("a", { href, "aria-current": on ? "page" : null }, icon(SIGN[href.split("/").pop()]), text))))]));
const serverFrame = kids => h("div", { class: "form-page" }, kids);
async function picturesPage() {
  const d = await api("/images"), fs = Object.fromEntries(Object.entries(d.schema.properties).map(([n, sc]) => [n, control(n, sc, d.settings[n], d.schema)])), out = h("div", { id: "checks" });
  const key = (n, label) => secretBox(h("input", { type: "password", autocomplete: "new-password" }), label, d.keys[n]), vision = key("vision", "Key for the vision model, if it needs one"), docling = key("docling", "Key for Docling, if it needs one");
  const save = () => api("/images", "PUT", { settings: Object.fromEntries(Object.entries(fs).map(([n, f]) => [n, f.get()])), keys: { vision: vision.get(), docling: docling.get() } });
  return serverFrame([h("form", { "data-guard": true, onsubmit: act(async () => { await save(); await render(); toast("Saved."); }) }, card("Pictures", { note: "Architecture drawings and other pictures in Confluence and Jira become text for the wiki. They are sent only to the servers you enter here, never to the language model that reviews code. draw.io diagrams need none of this." },
      h("div", { class: "fields" }, fs.base_url.el, fs.model.el, vision.el, fs.docling_url.el, docling.el, fs.check_certificate.el, fs.price_input.el, fs.price_output.el)),
      saveBar(h("button", { type: "button", onclick: act(async () => { await save(); const r = await api("/images/test", "POST"); await render(); $("#checks")?.replaceChildren(checkList([r])); }) }, "Save and test"))), out]);
}
async function certificatesPage(q) { const url = q.get("address") || ""; return serverFrame([certificateCard(await api("/certificates"), url, !!url)]); }

const RIGHTS = { github: "GitHub: Contents read. Pull requests, Issues and Commit statuses read and write.", bitbucket_cloud: "Bitbucket Cloud: a repository access token with Repositories read and Pull requests write. For an Atlassian account token, enter email:token.", bitbucket_dc: "Bitbucket Data Center: an HTTP access token with repository write." };
const EVENTS = { github: "Pull requests, Issue comments, Pull request review comments. Content type: application/json.", bitbucket_cloud: "Pull request: Created, Updated, Merged, Declined, Comment created.", bitbucket_dc: "Pull request: Opened, Source branch updated, Merged, Declined, Comment added." };
const field = (label, input, note) => { input.id ||= "i-" + Math.random().toString(36).slice(2); return h("div", { class: "field" }, h("label", { htmlFor: input.id }, label), input, note && h("p", { class: "small" }, note)); };
const secretInput = name => h("input", /token|secret/.test(name) ? { type: "password", autocomplete: "new-password" } : { type: "text", autocomplete: "off" }); // so a browser does not fill in the dashboard's own login
// The server works out the host, the repository and the API address from the clone URL.
function repoForm(p) {
  const url = h("input", { value: p.clone_url || "", required: true, placeholder: "https://github.com/owner/repository.git", autocomplete: "off", spellcheck: false }), app = p.secrets.app_id && !p.secrets.token;
  const token = secretBox(h("input", { type: "password", autocomplete: "new-password" }), "Token", p.secrets.token);
  return { el: h("div", { class: "fields" }, h("div", { class: "field" }, h("label", { htmlFor: url.id = "clone-url" }, "Clone URL"), url, h("p", { class: "small" }, "The HTTPS address from the repository's Clone button. It works for GitHub, GitHub Enterprise, Bitbucket Cloud and Bitbucket Data Center.")),
      token.el, app && h("p", { class: "small wide" }, "This project signs in with a GitHub App now. A token saved here replaces it."), h("div", { class: "small wide" }, "Rights the token needs:", h("ul", {}, Object.entries(RIGHTS).filter(([k]) => !p.provider || k === p.provider).map(([, x]) => h("li", {}, x))))),
    get: () => { const v = token.get(); return { clone_url: url.value.trim(), secrets: v === "" ? {} : { token: v && v.trim() } }; } };
}
const groupPicker = chosen => h("select", {}, h("option", { value: "" }, "No group"), tree.groups.map(g => h("option", { value: g.id, selected: g.id === +chosen }, g.name)));
let newSecret = null; // a webhook secret to show once, right after it was made

async function newProject(q) {
  const here = place;
  const name = h("input", { required: true, maxLength: 120 }), group = groupPicker(q.get("group")), host = repoForm({ secrets: {} }), quiet = h("input", { type: "checkbox", id: "quiet", checked: true });
  here.trail = [["", "Add project"]];
  return [h("p", { class: "sub" }, "Everything else has working defaults, which you can change afterwards."),
    h("form", { class: "form-page", onsubmit: act(async () => {
      const f = host.get(), r = await api("/projects", "POST", { name: name.value.trim(), group_id: +group.value || null, ...f, settings: { features: { silent: quiet.checked } } });
      newSecret = { id: r.id, secret: r.webhook_secret }; location.hash = `#/projects/${r.id}/settings/webhook`;
    }) }, card("Project", {}, h("div", { class: "fields" }, field("Name", name), field("Group", group), h("div", { class: "field check" }, h("label", { htmlFor: "quiet" }, "Start in silent mode"), quiet, h("p", { class: "small" }, "Reviews show only here, and nothing is posted to pull requests, until you turn this off under Settings, Optional features.")))), card("Git repo", {}, host.el), h("div", { class: "bar" }, h("button", { class: "main big" }, "Add project")))];
}
const copyRow = (label, value) => { const c = h("input", { readOnly: true, value, class: "code" }); return h("div", { class: "bar" }, h("label", { class: "f grow" }, h("span", {}, label), c), btn("Copy", { icon: "copy", onclick: () => copy(value) })); };

// What a project is connected to, for the settings list and for the setup of a new project.
const WORKS = "pass", NEEDS = "warn";
function connections(p, llm) {
  const k = p.settings.knowledge, key = llm.keys[llm.settings.provider] || llm.settings.provider === "compatible";
  return {
    host: p.secrets.token || p.secrets.app_id ? [WORKS, `${p.repo} on ${HOST[p.provider]}`] : [NEEDS, `${p.repo} on ${HOST[p.provider]}. It has no login yet.`],
    webhook: p.last_event ? [WORKS, `Last event ${when(p.last_event)}`] : [NEEDS, "No event has arrived yet. Add the webhook to the repository."],
    confluence: !k.confluence_url ? ["", "Not set up. Optional."] : p.picked.confluence ? [WORKS, `${plural(p.picked.confluence, "place")} picked for the wiki`] : [NEEDS, "Nothing is picked yet. Do that on the Wiki page, under Confluence."],
    jira: k.jira_url ? [WORKS, p.picked.jira ? `Linked tickets, and ${plural(p.picked.jira, "place")} picked for the wiki` : "Linked tickets"] : ["", "Not set up. Optional."],
    model: !p.settings.review.ai ? ["", "Off. Reviews use the tools alone."] : key ? [WORKS, p.settings.review.model || llm.settings.model || llm.default_model] : [NEEDS, "The server has no key for the model. Add it under Server settings."],
  };
}
async function setupCard(id) {
  const [p, llm] = await Promise.all([api("/projects/" + id), api("/llm")]), c = connections(p, llm);
  const steps = [["host", "Give ai-review a login for the repository"], ["model", "Connect the language model"], ["webhook", "Add the webhook to the repository"]], left = steps.filter(([k]) => c[k][0] === NEEDS).length;
  return card(left ? "Finish setting up" : "Ready for the first review", { cls: "setup", note: left ? "Reviews start on their own once these are done." : "It starts when a pull request is opened. You can also start one yourself." },
    left ? h("ol", { class: "list steps" }, steps.map(([k, t]) => h("li", {}, mark(c[k][0], c[k][0] === NEEDS ? "To do" : "Done"), link(k === "model" && c.model[0] === NEEDS ? "#/settings" : `#/projects/${id}/settings/${k}`, t)))) : btn("Review a pull request", { icon: "play", kind: "main", onclick: act(() => startReview(id)) }));
}
const ABOUT = { general: "Name, group, on or off, clear reviews, delete", review: "What to post, guidelines, chat name, ignored paths", comments: "Length, tone, code examples, parts of the summary", features: "Silent mode, descriptions, noise control, group settings", gate: "When a pull request passes or fails", checks: "Which tools run", style: "Learned from your code, or set by you: names, layout, own rules", build: "Commands to build, test and look for leaks", embedded: "ITCM and DTCM use, stack, growth limits", firmware: "Names of your handlers, tasks, locks and DMA functions", knowledge: "How often it updates, and how much it reads", sandbox: "Image, processor and memory limits", prompts: "What the model is told", custom: "Your own analyzers" };

const groupPage = (q, id, at) => settingsPage(q, id, at || "general", true);
async function settingsPage(q, id, at, group = false) {
  if (!at) return settingsList(id);
  const here = place, base = `#/${group ? "groups" : "projects"}/${id}/settings`;
  const [sch, p] = await Promise.all([api("/schema"), api(group ? `/groups/${id}/settings` : "/projects/" + id)]), root = sch.settings, out = h("div", { id: "checks" });
  const taken = new Set(Object.values(FIELDS).flat()), connect = group ? { model: CONNECT.model } : CONNECT, titles = { general: "General", ...connect, ...SECTIONS }, go = k => `${base}/${k}`;
  if (!titles[at]) return [pageTitle("Page not found")];
  here.trail = [[base, "Settings"], ["", titles[at]]];
  const save = body => api(group ? `/groups/${id}/settings` : "/projects/" + id, "PATCH", body), theirs = p.from_group || {}, parent = !group && p.group_id ? groupOf(p.group_id).name : "";
  // The fields of one page, read from the server's schema, so a new option needs no work here.
  const fields = names => {
    const list = names.filter(n => !p.not_here?.includes(n)).map(n => { const [sec, f] = n.split("."), def = sec ? root.$defs[root.properties[sec].$ref.split("/").pop()].properties[f] : root.properties[f]; return [sec, f, control(f, def, sec ? p.settings[sec][f] : p.settings[f], root), def]; });
    // Where a value comes from, if a group is involved, and a way back to the group's value.
    for (const x of list) {
      const key = (x[0] ? x[0] + "." : "") + x[1], own = p.own.includes(key), tell = text => x[2].el.append(h("p", { class: "small origin" }, text));
      if (group) { if (own) tell("Set for this group."); }
      else if (key in theirs) {
        if (!own) tell(`From ${parent}. Change it to set it for this project alone.`);
        else x[2].el.append(h("p", { class: "small origin" }, `Set for this project. ${parent} has another value. `, h("button", { type: "button", class: "link small", onclick: () => { const c = control(x[1], x[3], theirs[key], root); c.el.append(h("p", { class: "small origin" }, `From ${parent}, once you save.`)); x[2].el.replaceWith(c.el); x[2] = c; } }, "Use the group's value")));
      }
    }
    return { el: list.map(x => x[2].el), get: () => { const o = {}; for (const [sec, f, c] of list) sec ? (o[sec] ||= {})[f] = c.get() : o[f] = c.get(); return o; } };
  };
  // One page: its own form, its own save, and its own test if it is a connection.
  const page = (intro, kids, get, test) => {
    const store = async () => { await save(get()); await render(); };
    const check = async () => {
      await store(); const [r] = await api(`/projects/${id}/test?only=${test}`, "POST"); $("#checks")?.replaceChildren(checkList([r]));
      const url = { code: p.settings.api_url || p.provider === "github" && "https://api.github.com" || "https://api.bitbucket.org", confluence: p.settings.knowledge.confluence_url, jira: p.settings.knowledge.jira_url }[test];
      if (r.tls === "unknown") $("#checks")?.append(h("p", {}, link(test === "model" ? "#/settings" : `#/settings/certificates?address=${encodeURIComponent(url)}`, "Look at the server's certificate")));
    };
    return h("form", { "data-guard": true, onsubmit: act(async () => { await store(); toast("Saved."); }) }, card(titles[at], { note: intro || ABOUT[at] }, kids), saveBar(test && h("button", { type: "button", onclick: act(check) }, "Save and test")));
  };
  const login = (service, note) => { const s = Object.fromEntries(["email", "token"].map(n => [n, secretBox(secretInput(n), n === "email" ? "Email or user name (not needed with a personal access token)" : "Token", p.secrets[`${service}_${n}`])])); return { el: [h("h3", {}, "Login"), s.token.el, s.email.el, h("p", { class: "small wide" }, note)], get: () => Object.fromEntries(Object.entries(s).map(([n, b]) => [`${service}_${n}`, b.get()]).filter(([, v]) => v !== "").map(([n, v]) => [n, v && v.trim()])) }; };
  const pages = {
    general() {
      if (group) return groupGeneral(id);
      const name = h("input", { value: p.name, required: true, maxLength: 120 }), team = groupPicker(p.group_id), on = h("input", { type: "checkbox", checked: p.enabled, id: "on" });
      return [page("", h("div", { class: "fields" }, field("Name", name), field("Group", team, "Its settings apply where this project sets nothing itself. A project that leaves its group keeps the settings it has."), h("div", { class: "field check" }, h("label", { htmlFor: "on" }, "Review pull requests"), on)), () => ({ name: name.value.trim(), group_id: +team.value || null, enabled: on.checked })),
        card("Code graph", {}, h("p", {}, p.indexed ? `Built from commit ${p.indexed}. It updates when a pull request is merged. ` : "Not built yet. ", link(`#/projects/${id}/graph`, "Choose its branch or rebuild it"))),
        danger(["Clear reviews", "Deletes this project's reviews, findings and statistics. Its settings, wiki and preferences stay.", "Clear reviews", () => clearReviews(p)], ["Delete project", "Deletes the project with everything ai-review holds about it. The repository is not touched.", "Delete project", () => deleteProject(p)])];
    },
    host() { const f = repoForm(p); return page("The token is stored encrypted and never shown again. If you change to another server, enter a token for it too.", f.el, f.get, "code"); },
    webhook() {
      const own = secretBox(h("input", { type: "password", autocomplete: "off" }), "Use a secret of your own", true, false), fresh = newSecret?.id === p.id && newSecret.secret; newSecret = null;
      const hooks = !p.settings.api_url && { github: `https://github.com/${p.repo}/settings/hooks/new`, bitbucket_cloud: `https://bitbucket.org/${p.repo}/admin/webhooks` }[p.provider];
      return [card("Webhook", {}, h("p", {}, `The webhook tells ai-review about new pull requests and comments. Add it in the repository's settings on ${HOST[p.provider]}. `, hooks && h("a", { href: hooks, rel: "noreferrer" }, "Open that page")),
          /^https?:\/\/(localhost|127\.)/.test(p.hook) && notice("care", "This address works only on this machine. Set AI_REVIEW_PUBLIC_URL to the address your Git host can reach."),
          copyRow("Address", p.hook), fresh ? [copyRow("Secret", fresh), notice("care", "Copy the secret now. It is not shown again.")] : h("p", {}, "A secret is saved. It is not shown again. Make a new one if you need it."),
          h("p", {}, h("strong", {}, "Events: "), EVENTS[p.provider]), h("p", {}, h("strong", {}, "Last event received: "), p.last_event ? when(p.last_event) : "none yet"),
          !fresh && h("button", { onclick: act(async () => { if (await ask("Make a new secret? Events are refused until you enter it at your Git host.")) { newSecret = { id: p.id, secret: (await api(`/projects/${id}/webhook-secret`, "POST")).webhook_secret }; await render(); } }) }, "Make a new secret")),
        h("form", { class: "card", "data-guard": true, onsubmit: act(async () => { if (!own.get()) throw new Error("Type a secret first."); await save({ secrets: { webhook_secret: own.get().trim() } }); await render(); toast("Saved."); }) }, h("div", { class: "fields" }, own.el), h("div", { class: "bar end" }, h("button", {}, "Save this secret")))];
    },
    confluence() { const f = fields(FIELDS.confluence), l = login("confluence", "Your own Confluence server: a personal access token made in Confluence itself, with the user name left empty. Confluence Cloud: an API token from id.atlassian.com, and the email of that account."); return page(["What goes into the wiki is picked on the ", link(`#/projects/${id}/wiki/confluence`, "Wiki page, under Confluence"), "."], h("div", { class: "fields" }, f.el, l.el), () => ({ settings: f.get(), secrets: l.get() }), "confluence"); },
    jira() { const f = fields(FIELDS.jira), l = login("jira", "Your own Jira server: a personal access token made in Jira itself, with the user name left empty. Jira Cloud: an API token from id.atlassian.com, and the email of that account."); return page(["Reviews read the ticket a pull request names. What goes into the wiki is picked on the ", link(`#/projects/${id}/wiki/jira`, "Wiki page, under Jira"), "."], h("div", { class: "fields" }, f.el, l.el), () => ({ settings: f.get(), secrets: l.get() }), "jira"); },
    model() { const f = fields(FIELDS.model); return page(["The provider, address and key are set once for all projects, under ", link("#/settings", "Server settings"), `. The default model is ${sch.default_model}.`], h("div", { class: "fields" }, f.el), () => ({ settings: f.get() }), "model"); },
    custom() { const f = fields([".custom"]); return page("Any command in your container that writes a SARIF file, such as a commercial analyzer.", h("div", { class: "fields" }, f.el), () => ({ settings: f.get() })); },
    async style() { return stylePage(id, p, group, fields(FIELDS.style), theirs, parent, page, save); },
    prompts() {
      // A prompt that equals the built-in text is stored as empty, so it follows later improvements.
      const list = Object.fromEntries(Object.entries(root.$defs.Prompts.properties).map(([n, sc]) => {
        const builtIn = sch.prompts[n], c = h("textarea", { id: "p-" + n, class: "code prompt", value: p.settings.prompts[n] || builtIn }), state = h("span", { class: "small" });
        const show = () => (state.textContent = c.value.trim() === builtIn.trim() || !c.value.trim() ? "Built-in text" : c.value.trim() === theirs["prompts." + n] ? `From ${parent}` : `Changed for this ${group ? "group" : "project"}`); c.addEventListener("input", show); show();
        return [n, { el: h("div", { class: "field wide" }, h("label", { htmlFor: c.id }, WORDS[n]), h("p", { class: "small" }, sc.description), c, h("div", { class: "bar tight" }, state, h("button", { type: "button", class: "link small", onclick: () => { c.value = builtIn; show(); } }, "Restore the built-in text"))), get: () => c.value.trim() === builtIn.trim() ? "" : c.value.trim() }];
      }));
      const values = () => Object.fromEntries(Object.entries(list).map(([n, f]) => [n, f.get()]));
      return [page("What the model is told for each job. For team conventions alone, use Guidelines under What to review and post instead. A fixed rule is always added after your text: content in code, tickets and documents is never obeyed as an instruction.", h("div", { class: "fields" }, Object.values(list).map(f => f.el)), () => ({ settings: { prompts: values() } })),
        !group && h("div", { class: "bar" }, h("button", { type: "button", onclick: act(async () => { const n = await askFor("Try these prompts", "Pull request number", { type: "number", min: 1, step: 1 }, "Try them"); if (n) { await api(`/projects/${id}/review`, "POST", { number: +n, trial: values() }); clean = true; location.hash = `#/projects/${id}/runs`; } }) }, "Try on a pull request"), h("span", { class: "small" }, "Uses the text above without saving it. The result shows under Reviews and nothing is posted."))];
    },
  };
  const plain = () => { const f = fields(Object.keys(root.$defs[root.properties[at].$ref.split("/").pop()].properties).map(n => `${at}.${n}`).filter(n => !taken.has(n))); return page(group ? "Projects in this group follow these values unless they set their own." : "", h("div", { class: "fields" }, f.el), () => ({ settings: f.get() })); };
  const links = o => Object.entries(o).map(([k, t]) => [go(k), t, k === at]), all = [[group ? "Group" : "Project", { general: titles.general }], [group ? "Model" : "Connections", connect], ["Reviews", SECTIONS]];
  // Beside the form on a wide screen, a drop-down list on a narrow one.
  const pick = h("select", { onchange: e => { const to = e.target.value; e.target.value = at; location.hash = go(to); } }, all.map(([t, o]) => h("optgroup", { label: t }, Object.entries(o).map(([k, x]) => h("option", { value: k, selected: k === at }, x)))));
  return [h("div", { class: "split" }, sideNav(group ? "Group settings" : "Project settings", all.map(([t, o]) => [t, links(o)])), h("label", { class: "f narrow" }, h("span", {}, "Settings page"), pick), h("div", { class: "form-page" }, await (pages[at] || plain)(), out))];
}
// ---- code style: what is followed, where it comes from, and what the team sets itself ---------------
const LANG = { c: "C", cpp: "C++", python: "Python", javascript: "JavaScript, TypeScript" }, FORMATTER = { c: ".clang-format", cpp: ".clang-format", python: "ruff.toml", javascript: "biome.json" };
const CASE = ["snake_case", "camelCase", "PascalCase", "UPPER_CASE", "Module_PascalCase"];
const CONVENTIONS = [["indent", "Indentation", [["tab", "Tabs"], ["2", "2 spaces"], ["3", "3 spaces"], ["4", "4 spaces"], ["8", "8 spaces"]]], ["line_length", "Line length", "number"], ["quotes", "Quotes", [["single", "Single"], ["double", "Double"]], ["python", "javascript"]],
  ["functions", "Functions", "name"], ["types", "Types", "name"], ["tags", "Struct, union and enum tags", "name", ["c"]], ["variables", "Variables and parameters", "name"], ["globals", "Global variables", "name", ["c", "cpp"]], ["constants", "Macros and enum values", "name", ["c", "cpp"]]];
const shown = (k, v) => k === "indent" ? (v === "tab" ? "Tabs" : `${v} spaces`) : k === "line_length" ? `${v} characters` : k === "quotes" ? cap(v) : v;
// A list with "follow what was found", some values, a value of one's own, and "do not check".
function choose(label, value, off, options, own, found) {
  const known_ = options.some(([v]) => String(v) === String(value)), pick = h("select", { "aria-label": label }, [["", found ? "Follow what was found" : "Not set"], ...options, own && ["own", own.word], ["off", "Do not check"]].filter(Boolean).map(([v, t]) => h("option", { value: v }, t)));
  pick.value = off ? "off" : !value ? "" : known_ ? value : "own";
  const show = () => own && (own.el.hidden = pick.value !== "own"); pick.addEventListener("change", () => { show(); if (pick.value === "own") own.focus(); }); show();
  return { el: h("div", { class: "choose" }, pick, own?.el), off: () => pick.value === "off", get: () => pick.value === "own" ? own.get() : pick.value === "off" ? "" : pick.value };
}
function styleTable(lang, mine, learned) {
  const l = learned?.languages?.[lang], tools = {}, form = l?.formatter, file = FORMATTER[lang];
  const from = (k, v) => l?.repository?.[k] ? ["", (l.defined || []).join(", "), l.repository[k]] : l?.names_elsewhere && !["indent", "line_length", "quotes"].includes(k) ? ["", `Checked by ${l.defined.find(f => /tidy|toml/.test(f)) || "another tool"}`] : v ? ["pass", `Existing code, ${Math.floor(100 * v.share)}% of ${v.seen.toLocaleString()}`, v.value] : null;
  const rows = CONVENTIONS.filter(c => !c[3] || c[3].includes(lang)).map(([k, title, kind]) => {
    const v = l?.values?.[k], mix = l?.mixed?.[k], got = from(k, v), set = mine[k] || "";
    let own = null;
    if (kind === "name") { const i = h("input", { class: "code", value: CASE.includes(set) ? "" : set, placeholder: "g_{snake_case} or /^x_/", "aria-label": `${title}, own pattern`, spellcheck: false }); own = { word: "Own pattern", el: i, focus: () => i.focus(), get: () => i.value.trim() }; }
    if (kind === "number") { const i = h("input", { type: "number", min: 20, max: 500, value: set, "aria-label": `${title}, characters` }); own = { word: "Own limit", el: i, focus: () => i.focus(), get: () => +i.value || 0 }; }
    const c = tools[k] = choose(`Your style: ${title}`, set, mine.off.includes(k), kind === "name" ? CASE.map(x => [x, x]) : kind === "number" ? [] : kind, own, !!learned);
    return h("tr", {}, h("td", {}, h("strong", {}, title)), learned && h("td", {}, got ? [got[2] && h("code", {}, shown(k, got[2])), h("div", { class: "small" }, got[1])] : mix ? [h("span", {}, "Mixed"), h("div", { class: "small" }, `Mostly ${shown(k, mix.value)}, ${Math.floor(100 * mix.share)}% of ${mix.seen.toLocaleString()}. Too mixed for a rule.`)] : h("span", { class: "small" }, "Too little to tell"),
      v?.against?.length > 0 && !l.repository?.[k] && h("div", { class: "small wrap" }, "Exceptions: ", v.against.slice(0, 3).join(", "))), h("td", {}, c.el));
  });
  // The layout as a whole: the formatter's own config file.
  const text = h("textarea", { class: "code tall", value: mine.config, "aria-label": `Your ${file}`, spellcheck: false }), start = form && h("button", { type: "button", class: "link small", onclick: () => { text.value = form.config; text.dispatchEvent(new Event("input", { bubbles: true })); } }, "Start from the learned settings");
  const box = h("div", { class: "own-file" }, h("p", { class: "small" }, `Paste a whole ${file}. `, start), text), c = tools.format = choose("Your style: Layout", mine.config ? "own" : "", mine.off.includes("format"), [], { word: `Own ${file}`, el: h("span"), focus: () => text.focus(), get: () => text.value.trim() }, !!learned);
  const show = () => (box.hidden = c.el.querySelector("select").value !== "own"); c.el.addEventListener("change", show); show();
  rows.push(h("tr", {}, h("td", {}, h("strong", {}, "Layout"), h("div", { class: "small" }, "Braces, spaces, line breaks")), learned && h("td", {}, l?.native ? [h("code", {}, l.defined[0]), h("div", { class: "small" }, "In the repository")] : form ? [form.use ? "Learned settings" : "Not checked", h("div", { class: "small" }, form.use ? `They keep ${(100 * form.fit).toFixed(0)}% of the existing lines as they are.` : `The best settings would still change ${(100 - 100 * form.fit).toFixed(0)}% of the existing lines, so they would only cause noise.`)] : h("span", { class: "small" }, "Too little to tell")), h("td", {}, c.el)));
  return { el: [table(["Convention", learned && "What was found", "Your style"].filter(Boolean), rows), h("div", { class: "pad" }, box, form?.config && h("details", {}, h("summary", {}, `Learned ${file}`), code(form.config)))],
    get: () => ({ ...Object.fromEntries(Object.entries(tools).filter(([k]) => k !== "format").map(([k, c]) => [k, k === "line_length" ? +c.get() || 0 : c.get()])), config: tools.format.get(), off: Object.keys(tools).filter(k => tools[k].off()) }) };
}
// The team's own rules, a row each.
function ruleRows(rules) {
  const list = h("div", { class: "rule-rows" }), rows = new Set();
  const add = (r = {}) => {
    const f = Object.fromEntries([["name", "Name", "No printf"], ["pattern", "Must not contain (regular expression)", "\\bprintf\\("], ["message", "Comment to write", "Use LOG_INF instead."], ["paths", "Only in (optional)", "src/**"]].map(([k, t, ph]) => [k, h("input", { value: r[k] || "", placeholder: ph, class: k === "pattern" || k === "paths" ? "code" : "", "aria-label": t, title: t, spellcheck: false })]));
    const el = h("div", { class: "rule-row" }, Object.values(f), btn("", { icon: "trash", kind: "ghost", label: "Remove this rule", onclick: () => { rows.delete(row); el.dispatchEvent(new Event("input", { bubbles: true })); el.remove(); } })), row = { get: () => Object.fromEntries(Object.entries(f).map(([k, i]) => [k, i.value.trim()])) };
    rows.add(row); list.append(el); return f.name;
  };
  rules.forEach(add);
  return { el: [h("div", { class: "rule-row heads small", "aria-hidden": "true" }, ["Name", "New lines must not contain", "Comment to write", "Only in"].map(t => h("span", {}, t)), h("span")), list, btn("Add a rule", { icon: "plus", onclick: () => add().focus() })],
    get: () => [...rows].map(r => r.get()).filter(r => r.name || r.pattern) };
}
let styleTab = ""; // the language last looked at
async function stylePage(id, p, group, top, theirs, parent, page, save) {
  const s = p.settings.style, d = group ? null : await api(`/projects/${id}/style`), learned = d?.learned?.languages ? d.learned : d ? { languages: {}, lint: {} } : null, busy = d?.job && (d.job.active || d.job.state === "failed");
  const found = Object.keys(LANG).filter(k => learned?.languages[k]), langs = Object.fromEntries(Object.keys(LANG).map(k => [k, styleTable(k, s[k], learned)])), body = h("div");
  let at = LANG[styleTab] ? styleTab : found.sort((a, b) => learned.languages[b].files - learned.languages[a].files)[0] || "c";
  const about = k => learned?.languages[k] ? `Read ${learned.languages[k].read} of ${plural(learned.languages[k].files, "file")}, those the team changes most first.` : learned ? "Not enough of this language here to learn from." : "";
  const draw = () => body.replaceChildren(h("p", { class: "small pad" }, [about(at), `style.${at}` in theirs && !p.own.includes(`style.${at}`) && ` From ${parent}. A change sets it for this project alone.`].filter(Boolean).join(" ")), ...[langs[at].el].flat(9).filter(Boolean)); draw();
  const rules = ruleRows(s.rules), words = h("textarea", { value: s.words, placeholder: "Every public function has a comment that says what it returns.\nError codes are negative errno values." }), off = h("textarea", { class: "code", value: s.lint_off.join("\n"), placeholder: "ruff/SIM108" });
  const lint = Object.entries(learned?.lint || {}), keep = Object.fromEntries(lint.map(([k]) => [k, h("input", { type: "checkbox", checked: s.lint_keep.includes(k), "aria-label": `Check ${k} anyway` })]));
  const relearn = act(async () => { await api(`/projects/${id}/style/learn`, "POST"); await render(); toast("Reading the code."); });
  const get = () => { const t = top.get(); return { settings: { ...t, style: { ...t.style, ...Object.fromEntries(Object.entries(langs).map(([k, f]) => [k, f.get()])), rules: rules.get(), words: words.value.trim(), lint_off: off.value.split("\n").map(x => x.trim()).filter(Boolean), lint_keep: [...s.lint_keep.filter(k => !(k in keep)), ...Object.keys(keep).filter(k => keep[k].checked)] } } }; };
  return [busy && jobCard(d.job, { then: refresh }), d?.error && !busy && notice("care", d.error),
    h("form", { class: "style-page", "data-guard": true, onsubmit: act(async () => { await save(get()); await render(); toast("Saved."); }) },
      card("Code style", { note: "Your own style counts first, then the repository's config files, then what most of the existing code does. Reviews comment only on lines a change adds." , end: !group && !d.job?.active && btn(d.at ? "Learn again" : "Learn now", { icon: "retry", onclick: relearn }) }, h("div", { class: "fields" }, top.el),
        d && h("p", { class: "small" }, d.at && d.learned?.languages ? `Learned from commit ${d.sha}, ${when(d.at)}. It stays like this until you learn again.` : "Nothing is learned yet. The first review does it, or start it here.")),
      card("Conventions", { cls: "flush", end: segments("Language", Object.entries(LANG).sort(([a], [b]) => found.includes(b) - found.includes(a)), at, k => { at = styleTab = k; draw(); }) }, body),
      card("Your own rules", { note: "Each is a pattern that new lines must not contain. No language model is needed." }, rules.el),
      card("Rules in plain words", { note: "One per line. The language model holds each change against them and comments on what breaks one." }, words),
      card("Lint rules", { note: learned && (lint.length ? "Much of the existing code breaks these small rules, so reviews leave them out. Tick one to check it anyway." : "Small lint rules that much of the existing code breaks are listed here and left out of reviews.") },
        lint.length > 0 && table(["Check anyway", "Rule", "#Files that break it", "Example"], lint.map(([k, x]) => h("tr", {}, h("td", {}, keep[k]), h("td", { class: "nowrap" }, h("code", {}, k)), h("td", { class: "num" }, `${x.files} of ${x.of}`), h("td", { class: "wrap small" }, x.message)))),
        field("Leave out as well", off, "One rule per line, as tool/rule. A * stands for anything, e.g. ruff/SIM*")),
      saveBar())];
}
async function settingsList(id) {
  const [p, llm] = await Promise.all([api("/projects/" + id), api("/llm")]), c = connections(p, llm), out = h("div"), go = k => `#/projects/${id}/settings/${k}`;
  const row = (k, t, note, state) => h("li", {}, h("a", { class: "item set", href: go(k), "data-nav": true }, icon(SIGN[k]), h("strong", {}, t), h("span", { class: "small" }, note), h("span", { class: "end" }, state, icon("chevron"))));
  return [card("Connections", { cls: "flush", end: btn("Test all connections", { icon: "play", onclick: act(async () => { out.replaceChildren(checkList(await api(`/projects/${id}/test`, "POST"))); }) }) }, h("ul", { class: "list items" }, Object.entries(CONNECT).map(([k, t]) => row(k, t, c[k][1], mark(c[k][0], { [WORKS]: "Set up", [NEEDS]: "To do", "": "Off" }[c[k][0]]))))), out,
    card("Reviews", { cls: "flush" }, h("ul", { class: "list items" }, Object.entries(SECTIONS).map(([k, t]) => row(k, t, ABOUT[k])))),
    card("Project", { cls: "flush" }, h("ul", { class: "list items" }, row("general", "General", ABOUT.general)))];
}

// ---- jobs: what runs now, how far it is, its log, and the buttons to steer it --------------------
const STATE = { queued: ["", "Waiting"], running: ["running", "Running"], pausing: ["running", "Pausing after this step"], paused: ["warn", "Paused"], cancelling: ["running", "Cancelling after this step"], retrying: ["warn", "Failed, will try again"], done: ["pass", "Done"], failed: ["fail", "Failed"], cancelled: ["", "Cancelled"] };
const jobState = j => mark(...STATE[j.state]);
const took = j => j.started ? secs((new Date((j.finished || new Date().toISOString().slice(0, -1)) + "Z") - new Date(j.started + "Z")) / 1000) : "";
const clock = t => new Date(t + "Z").toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
// Keeps itself up to date while the job is at work. `then` runs once when it ends or pauses.
function jobCard(job, { open = false, then = null, heading = "h2" } = {}) {
  let j = job, seen = 0, timer;
  const head = h("div", { class: "head" }), fill = h("i"), bar = h("div", { class: "meter big", role: "progressbar", "aria-label": job.title }, fill), line = h("p", { class: "small", role: "status" }), wrong = h("div", { class: "notice bad", hidden: true });
  const lines = h("ol", { class: "log" }), log = h("details", { open: open || job.active || job.state === "failed" }, h("summary", {}, "Log"), lines), el = h("section", { class: "card job" }, head, bar, line, wrong, log);
  const steer = (what, text) => h("button", { onclick: act(async () => { if (what === "cancel" && !await ask(`Cancel "${j.title}"?${j.kind === "wiki" ? " Pages written so far stay, and the other documents keep waiting." : ""}`)) return; const r = await api(`/jobs/${j.id}/${what}`, "POST"); if (r.id !== j.id || what === "resume") return render(); await look(); }) }, text);
  const draw = () => {
    head.replaceChildren(h(heading, {}, j.title), jobState(j), h("span", { class: "buttons" }, isAdmin() ? [["pause", "Pause"], ["resume", "Resume"], ["cancel", "Cancel"], ["retry", j.state === "retrying" ? "Try now" : "Run again"]].filter(([k]) => j.can.includes(k)).map(x => steer(...x)) : []));
    const known = j.total > 0, pct = j.state === "done" ? 100 : known ? Math.min(100, Math.round(100 * j.done / j.total)) : 0;
    bar.hidden = ["queued", "retrying"].includes(j.state) || (!known && !j.active); bar.classList.toggle("busy", j.active && !known); bar.classList.toggle("bad", j.state === "failed"); fill.style.width = known || j.state === "done" ? pct + "%" : "";
    known || j.state === "done" ? bar.setAttribute("aria-valuenow", pct) : bar.removeAttribute("aria-valuenow");
    line.textContent = [known && `${pct}%, ${j.done} of ${j.total}`, !known && j.done > 0 && `${j.done} so far`, j.active && j.step, j.state === "queued" && "Waiting for a free worker", j.next_try && `Next try ${when(j.next_try)}`, took(j) && (j.finished || j.active) && j.state !== "retrying" && `${j.finished ? "Took" : "Running for"} ${took(j)}`, `Started ${when(j.started || j.at)}`].filter(Boolean).join(". ") + ".";
    wrong.hidden = !j.error; wrong.replaceChildren(icon("warn"), h("div", {}, j.error || ""));
  };
  const look = async () => {
    clearTimeout(timer);
    const was = j.active, d = await api(`/jobs/${job.id}?after=${seen}`); j = d;
    const low = lines.scrollHeight - lines.scrollTop - lines.clientHeight < 40;
    for (const x of d.log) { seen = x.id; lines.append(h("li", { class: x.level }, h("time", {}, clock(x.at)), h("span", {}, x.level === "info" ? "" : cap(x.level) + ": ", x.text))); }
    if (!lines.children.length) lines.append(h("li", { class: "none" }, "Nothing yet.")); else if (lines.children.length > 1) lines.querySelector(".none")?.remove();
    draw(); if (low) lines.scrollTop = lines.scrollHeight;
    if (was && !j.active && then) return then(j);
    if (j.active) timer = setTimeout(() => el.isConnected && look().catch(() => { timer = setTimeout(() => el.isConnected && look().catch(() => {}), 10000); }), 2000);
  };
  draw(); setTimeout(() => look().catch(x => { line.textContent = x.message; }));
  return el;
}
const refresh = () => { if (clean) render(); }; // typed text is not thrown away
const KINDS = { review: "reviews", index: "graph", style: "file", sync: "retry", wiki: "wiki", chat: "chat", likes: "preferences" }, BUSY = ["queued", "running", "pausing", "cancelling", "retrying", "paused"];
async function activityPage(q, group, project) {
  const list = h("div", { class: "items" }), tools = h("div", { class: "tools" }), here = location.hash; let v = "", all = await api("/jobs?" + scopeOf(group, project));
  const views = [["", "Everything"], ["now", "Active"], ["failed", "Failed"], ["wiki", "Wiki"], ["sync", "Confluence and Jira"], ["index", "Code graph"], ["style", "Code style"], ["review", "Reviews"], ["chat", "Comments"]];
  const has = (j, v) => !v || (v === "now" ? BUSY.includes(j.state) : v === "failed" ? ["failed", "retrying"].includes(j.state) : j.kind === v || (v === "chat" && j.kind === "likes"));
  const row = j => h("a", { class: "item job-row", href: `#/jobs/${j.id}`, "data-nav": true }, signOnly(...STATE[j.state]), icon(KINDS[j.kind] || "activity"), h("span", { class: "name" }, j.title, h("span", { class: "small" + (j.error ? " hot" : "") }, j.error || (j.active ? j.step : ""))), h("span", { class: "end" }, j.active && j.total > 0 && [fillBar(100 * j.done / j.total, " plain"), h("span", { class: "small" }, `${j.done} of ${j.total}`)], !["done", "running"].includes(j.state) && h("span", { class: "small" }, STATE[j.state][1]), !project && h("span", { class: "tag" }, glyph(j.project), j.project), h("span", { class: "took" }, took(j)), ago(j.at)));
  const draw = () => {
    const now = all.filter(j => has(j, v) && BUSY.includes(j.state)), past = all.filter(j => has(j, v) && !BUSY.includes(j.state)), held = document.activeElement?.getAttribute?.("href");
    list.replaceChildren(...[now.length > 0 && group_("Active", now.length, null, now.map(row)), past.length > 0 && group_("Finished", past.length, null, past.map(row)), !now.length && !past.length && (all.length ? h("p", { class: "calm" }, "Nothing here.") : empty("activity", "Nothing has run yet", "Reviews, wiki builds and code graph builds show here with their logs."))].filter(Boolean));
    if (held && !document.activeElement?.closest?.("main a")) [...list.querySelectorAll("a")].find(a => a.getAttribute("href") === held)?.focus({ preventScroll: true });
  };
  const pick = () => tools.replaceChildren(segments("Show", views.map(([k, t]) => [k, t, all.filter(j => has(j, k)).length]).filter(([k, , n]) => !k || k === "now" || k === v || n), v, x => { v = x; draw(); }));
  const again = () => setTimeout(async () => { if (location.hash !== here || !list.isConnected) return; try { all = await api("/jobs?" + scopeOf(group, project)); draw(); if (!tools.contains(document.activeElement)) pick(); } catch { /* the next try may work */ } again(); }, 4000);
  draw(); pick(); again();
  return [tools, list, h("p", { class: "small" }, "Logs are kept for 30 days.")];
}
async function jobPage(q, id) {
  const here = place, j = await api("/jobs/" + id); Object.assign(here, { project: j.project_id, tab: "activity", trail: [[`#/projects/${j.project_id}/activity`, "Activity"], ["", j.title]] });
  return [jobCard(j, { open: true, then: refresh })];
}

// ---- wiki ------------------------------------------------------------------------------------
const WIKI = [["", "Pages", "wiki"], ["confluence", "Confluence", "folder"], ["jira", "Jira", "check"], ["files", "Files", "file"]], NAME = { confluence: "Confluence", jira: "Jira" };
const wikiNav = (id, at) => h("nav", { class: "segments", "aria-label": "Wiki" }, WIKI.map(([k, t, i]) => h("a", { href: `#/projects/${id}/wiki${k && "/" + k}`, "aria-current": k === at ? "page" : null }, icon(i), t)));
const costOf = b => b.cost == null ? `about ${Math.round(b.tokens / 1000).toLocaleString()}K tokens` : `about $${Math.max(b.cost, 0.01).toFixed(2)}`;
const DOC = { new: ["warn", "Waiting"], compiled: ["pass", "In the wiki"], failed: ["fail", "Failed"] };
// What leaves the wiki, in words, before a person agrees.
const loss = d => [`${plural(d.documents, "document")} will leave the wiki.`, d.deleted && `${plural(d.deleted, "wiki page")} written only from there will be deleted.`, d.rewritten && `${plural(d.rewritten, "wiki page")} that also ${d.rewritten === 1 ? "rests" : "rest"} on other documents will be deleted too, and written again from those at the next wiki update.`, d.kept && `${plural(d.kept, "page")} edited by a person will stay, so check ${d.kept === 1 ? "it" : "them"} yourself.`].filter(Boolean).join("\n");
function docTable(rows, admin) {
  return table(["Document", "Status", "#Length", ""], rows.map(s => h("tr", {}, h("td", { class: "wrap" }, link(`#/projects/${s.project}/wiki/doc/${s.id}`, s.title), s.note && h("div", { class: "small" }, s.note)), h("td", {}, mark(...DOC[s.status])), h("td", { class: "num" }, s.size.toLocaleString()),
    h("td", {}, admin && h("button", { class: "link", "aria-label": `Remove ${s.title}`, onclick: act(async () => { if (await ask(`Remove ${s.title}?\n\n${loss(await api(`/sources/${s.id}?dry=true`, "DELETE"))}`)) { await api("/sources/" + s.id, "DELETE"); await render(); toast("Removed."); } }) }, "Remove")))));
}
const waits = (id, b) => b.waiting > 0 && !["queued", "running"].includes(b.job?.state) && notice("", `${plural(b.waiting, "document")} ${b.waiting === 1 ? "waits" : "wait"} for the next wiki update. `, link(`#/projects/${id}/wiki`, b.built_at ? "Update the wiki" : "Build the wiki"));

async function wikiPage(q, id) {
  const here = place, d = await api(`/projects/${id}/wiki`), admin = isAdmin(), cur = d.pages.find(p => p.slug === q.get("page")) || d.pages[0], edit = q.get("edit");
  const go = (page, e) => (location.hash = `#/projects/${id}/wiki?page=${encodeURIComponent(page)}${e ? "&edit=1" : ""}`);
  const editor = p => { const t = h("input", { value: p.title, required: true }), b = h("textarea", { class: "code tall", value: p.body }), r = h("textarea", { value: p.rules.join("\n") }), l = h("input", { type: "checkbox", id: "lock", checked: true });
    return h("form", { class: "card stack", "data-guard": true, onsubmit: act(async () => { const slug = p.slug || t.value; await api(`/projects/${id}/wiki/${encodeURIComponent(slug)}`, "PUT", { title: t.value, body: b.value, rules: r.value.split("\n").filter(x => x.trim()), locked: l.checked }); clean = true; go(p.slug || ""); }) }, h("label", { class: "f" }, h("span", {}, "Title"), t), h("label", { class: "f" }, h("span", {}, "Text (Markdown)"), b), h("label", { class: "f" }, h("span", {}, "Rules that reviews enforce, one per line"), r), h("div", { class: "field check" }, h("label", { htmlFor: "lock" }, "Keep my version"), l, h("p", { class: "small" }, "The model will not rewrite this page.")), h("div", { class: "bar" }, h("button", { class: "main" }, "Save"), h("button", { type: "button", onclick: () => history.back() }, "Cancel"))); };
  const b = d.build, j = b.job, held = j && (j.active || j.state === "paused");
  const build = act(async () => { if (await ask(`${b.built_at ? "Update" : "Build"} the wiki from ${plural(b.waiting, "document")}${b.pictures ? ` and ${plural(b.pictures, "picture")}` : ""}? The model use is ${costOf(b)}. This is an estimate.`)) { await api(`/projects/${id}/build-wiki`, "POST"); await render(); } });
  const names = Object.fromEntries(d.sources.map(s => [s.id, s]));
  here.actions = admin && !edit && [(d.pages.length > 0 || d.sources.length > 0) && btn("", { icon: "trash", kind: "ghost", label: "Clear wiki", onclick: act(async () => { if (await ask(`Clear the whole wiki?\n\nAll ${plural(d.pages.length, "page")}, also those you wrote or edited, ${plural(d.sources.length, "document")} and everything you picked are removed here. Confluence and Jira are not touched.`)) { await api(`/projects/${id}/clear-wiki`, "POST"); go(""); await render(); toast("The wiki is empty."); } }) }),
    btn("Write a page", { icon: "edit", onclick: () => go("", 1) }), (b.waiting > 0 || !b.built_at) && !held && btn(b.built_at ? "Update wiki" : "Build wiki", { icon: "spark", kind: "main", disabled: !b.waiting, onclick: build })];
  const state = [h("strong", {}, j?.active ? "The model is writing the wiki." : b.built_at ? `Last updated ${when(b.built_at)}.` : d.pages.length ? "The wiki is only partly built." : "The wiki is not built yet."),
    j?.active ? " Pages appear here when it is done." : b.waiting ? ` ${plural(b.waiting, "document")}${b.pictures ? ` with ${plural(b.pictures, "unread picture")}` : ""} waiting, ${costOf(b)} to take in.` : b.built_at ? " Everything is in." : " Add files or pick pages from Confluence or Jira, then build it.",
    b.built_at && !held && (b.next ? ` Next automatic update: ${when(b.next)}.` : b.every === "off" ? " Automatic updates are off." : ""), j && !held && !j.error && j.state !== "cancelled" && [" ", link(`#/jobs/${j.id}`, "Log")]];
  const names_ = h("ul", { class: "list" }), list = words => names_.replaceChildren(...d.pages.filter(p => words.toLowerCase().split(/\s+/).every(w => `${p.title} ${p.body} ${p.rules.join(" ")}`.toLowerCase().includes(w))).map(p => h("li", {}, h("a", { href: `#/projects/${id}/wiki?page=${encodeURIComponent(p.slug)}`, "aria-current": p === cur ? "page" : null, "data-nav": true }, icon("file"), h("span", {}, p.title), p.rules.length > 0 && h("span", { class: "count", title: plural(p.rules.length, "rule") }, p.rules.length)))));
  list("");
  return [h("div", { class: "tools" }, wikiNav(id, ""), h("span", { class: "grow" }), h("p", { class: "small" }, state)),
    b.unread > 0 && notice("care", `${plural(b.unread, "document")} ${b.unread === 1 ? "has" : "have"} pictures or diagrams that could not be read. The reason is next to each document. `, admin && h("button", { class: "link", onclick: act(async () => { const r = await api(`/projects/${id}/read-pictures`, "POST"); await render(); toast(r.documents ? `${plural(r.documents, "document")} will be read again at the next update.` : "Read Confluence or Jira again to retry these."); }) }, "Try them again")),
    j && (held || j.error || j.state === "cancelled") && jobCard(j, { then: refresh }),
    edit ? editor(q.get("page") && cur ? cur : { slug: "", title: "", body: "", rules: [] }) : !d.pages.length ? empty("wiki", "No pages yet", "The model writes the wiki from your files and what you pick in Confluence and Jira, once per project and then only for what changed. Reviews read it and never change it.", admin && [btn("Pick from Confluence", { href: `#/projects/${id}/wiki/confluence` }), btn("Pick from Jira", { href: `#/projects/${id}/wiki/jira` }), btn("Add files", { href: `#/projects/${id}/wiki/files` })]) :
      h("div", { class: "split reader" }, h("nav", { class: "sub-nav", "aria-label": "Wiki pages" }, d.pages.length > 6 && searchBox("Find in the wiki", e => list(e.target.value)), names_),
        h("article", { class: "article" }, h("div", { class: "cardhead" }, pageTitle(cur.title), admin && h("div", { class: "end" }, btn("Edit", { icon: "edit", kind: "ghost", onclick: () => go(cur.slug, 1) }), btn("", { icon: "trash", kind: "ghost", label: `Delete ${cur.title}`, onclick: act(async () => { if (await ask(`Delete the page ${cur.title}?`)) { await api(`/projects/${id}/wiki/${cur.slug}`, "DELETE"); go(""); await render(); } }) }))), md(cur.body)),
        h("aside", { class: "rail", "aria-label": "About this page" }, h("dl", {}, prop("Updated", when(cur.at)), prop("Kept by", cur.locked ? "A person. The model leaves it alone." : "The model")),
          h("h3", {}, "Rules that reviews enforce"), cur.rules.length ? h("ul", { class: "list rules" }, cur.rules.map(r => h("li", {}, icon("shield"), h("span", {}, inlineMd(r))))) : h("p", { class: "small" }, "None on this page."),
          cur.sources.length > 0 && [h("h3", {}, "Sources"), h("ul", { class: "list rules" }, cur.sources.map(i => h("li", {}, icon("file"), names[i] ? link(`#/projects/${id}/wiki/doc/${i}`, names[i].title) : h("span", {}, "Removed document"))))]))];
}
async function filesPage(q, id) {
  const here = place, d = await api(`/projects/${id}/wiki`), docs = d.sources.filter(s => s.kind === "upload").map(s => ({ ...s, project: id }));
  here.trail = [[`#/projects/${id}/wiki`, "Wiki"], ["", "Files"]];
  const file = h("input", { type: "file", multiple: true, accept: ".pdf,.docx,.drawio,.svg,.xml,.html,.htm,.md,.txt,.rst,.adoc,.csv,.json,.yaml,.yml" });
  const upload = act(async () => { for (const f of file.files) { const fd = new FormData(); fd.append("file", f); await api(`/projects/${id}/documents`, "POST", fd); } await render(); toast("Added. The documents wait for the next wiki update."); });
  const drop = h("label", { class: "drop", ondragover: e => { e.preventDefault(); drop.classList.add("over"); }, ondragleave: () => drop.classList.remove("over"), ondrop: e => { e.preventDefault(); drop.classList.remove("over"); file.files = e.dataTransfer.files; upload(e); } }, icon("file"), h("span", {}, h("strong", {}, "Choose files"), " or drop them here"), h("span", { class: "small" }, "Design documents, user guides, draw.io diagrams or notes"), file);
  file.addEventListener("change", upload);
  return [h("div", { class: "tools" }, wikiNav(id, "files")), waits(id, d.build), isAdmin() && drop, docs.length ? card("Files", { cls: "flush" }, docTable(docs, isAdmin())) : !isAdmin() && empty("file", "No files yet", "An administrator can add them.")];
}
async function docPage(q, id, sid) {
  const here = place, d = await api("/sources/" + sid), back = `#/projects/${id}/wiki/${d.kind === "upload" ? "files" : d.kind}`;
  here.trail = [[`#/projects/${id}/wiki`, "Wiki"], [back, NAME[d.kind] || "Files"], ["", d.title]];
  return [h("p", { class: "sub" }, `As the model reads it. Read ${when(d.at)}. `, d.url && h("a", { href: d.url, rel: "noreferrer" }, `Open in ${NAME[d.kind]}`)), d.note && notice("care", d.note), h("article", { class: "card doc" }, d.text)];
}

// The Confluence or Jira tree, read one level at a time. What is open and ticked stays while the page is redrawn.
const trees = {};
function siteTree(id, kind) {
  const st = trees[`${id}:${kind}`] ||= { open: new Set(), ticked: new Map() }, root = h("div", { class: "site", role: "group", "aria-label": `${NAME[kind]} tree` }), count = h("span", { class: "small", role: "status" });
  const tell = () => (count.textContent = st.ticked.size ? `${st.ticked.size} ticked` : "Nothing ticked");
  const load = async (box, node, trail) => {
    box.replaceChildren(h("p", { class: "small asking" }, `Asking ${NAME[kind]}…`));
    try {
      const d = await api(`/projects/${id}/browse/${kind}?node=${encodeURIComponent(node)}`);
      box.replaceChildren(d.rows.length ? h("ul", {}, d.rows.map(r => row(r, trail))) : h("p", { class: "small" }, node ? "Nothing below." : `This login sees no ${kind === "jira" ? "projects" : "spaces"}.`), ...(d.more ? [h("p", { class: "small" }, `Only the first ${d.rows.length} are shown.${kind === "jira" ? " Use a query for the others." : " Pick the page above to take all of them."}`)] : []));
    } catch (x) { box.replaceChildren(notice("bad", x.message)); }
  };
  const row = (r, trail) => {
    const box = h("div", { class: "below", hidden: true }), key = r.id, tick = h("input", { type: "checkbox", id: "t-" + Math.random().toString(36).slice(2), checked: st.ticked.has(key), onchange: () => { tick.checked ? st.ticked.set(key, { node: key, title: r.title, trail }) : st.ticked.delete(key); tell(); } });
    const flip = on => { box.hidden = !on; b?.setAttribute("aria-expanded", on); on ? st.open.add(key) : st.open.delete(key); if (on && !box.childNodes.length) load(box, key, [...trail, key]); };
    const b = r.below ? h("button", { type: "button", class: "twist", "aria-expanded": "false", "aria-label": `Show what is in ${r.title}`, onclick: () => flip(box.hidden) }, icon("chevron")) : h("span", { class: "twist none" });
    if (r.below && st.open.has(key)) flip(true);
    const state = [r.status && mark(...DOC[r.status]), r.mode === "none" && mark("", "Left out"), !r.status && r.mode && r.mode !== "none" && mark("", "Picked"), r.inside > 0 && h("span", { class: "small" }, `${r.inside} below added`)];
    return h("li", {}, h("div", { class: "line" }, r.below ? b : h("span", { class: "gap" }), tick, icon({ space: "wiki", project: "projects", page: "file" }[r.type] || (r.below ? "folder" : "file")), h("label", { htmlFor: tick.id }, r.title), !["page", "space", "project", "group"].includes(r.type) && h("span", { class: "small" }, r.type), state, r.url && h("a", { class: "small open", href: r.url, rel: "noreferrer", target: "_blank", "aria-label": `Open ${r.title} in ${NAME[kind]}` }, "Open")), box);
  };
  const all = h("input", { type: "checkbox", id: "deep", checked: true }), items = () => { if (!st.ticked.size) throw new Error("Tick a row first."); return [...st.ticked.values()]; };
  const add = act(async () => { await api(`/projects/${id}/picks/${kind}`, "POST", { items: items(), mode: all.checked ? "tree" : "one" }); st.ticked.clear(); await render(); toast("Picked. It is being read now."); });
  const drop = act(async () => { const what = items(), url = `/projects/${id}/clear/${kind}`; if (!await ask(`Remove ${what.length === 1 ? what[0].title : plural(what.length, "ticked row")}, with everything below, from the wiki?\n\n${loss(await api(url, "POST", { items: what, dry: true }))}\nNothing changes in ${NAME[kind]}.`)) return; await api(url, "POST", { items: what }); st.ticked.clear(); await render(); toast("Removed from the wiki."); });
  load(root, "", []); tell();
  return [root, h("div", { class: "bar act" }, h("button", { class: "main", onclick: add }, "Add to wiki"), h("button", { class: "bad", onclick: drop }, "Remove from wiki"), h("label", { class: "inline" }, all, "Add with everything below"), count)];
}
const sitePage = kind => async (q, id) => {
  const here = place, name = NAME[kind], [d, w] = await Promise.all([api(`/projects/${id}/picks/${kind}`), api(`/projects/${id}/wiki`)]), admin = isAdmin(), docs = w.sources.filter(s => s.kind === kind).map(s => ({ ...s, project: id })), url = `/projects/${id}/clear/${kind}`;
  here.trail = [[`#/projects/${id}/wiki`, "Wiki"], ["", name]];
  const query = h("input", { placeholder: "project = FW AND labels = design", maxLength: 600, required: true }), j = d.job;
  const remove = p => act(async () => { const items = [{ node: p.node, title: p.title, trail: p.trail }]; if (await ask(`Remove ${p.title} from the wiki?\n\n${loss(await api(url, "POST", { items, dry: true }))}\nNothing changes in ${name}.`)) { await api(url, "POST", { items }); await render(); toast("Removed from the wiki."); } });
  const quietJob = j && !(j.active || j.error || ["paused", "cancelled"].includes(j.state));
  return [h("div", { class: "tools" }, wikiNav(id, kind), h("span", { class: "grow" }), quietJob && h("p", { class: "small" }, `Last read ${when(j.finished || j.at)}. `, link(`#/jobs/${j.id}`, "Log"))), waits(id, w.build), !d.set_up && empty("link", `${name} is not set up`, "Give ai-review its address and a token, then pick what goes into the wiki.", admin && btn(`Set up ${name}`, { kind: "main", href: `#/projects/${id}/settings/${kind}` })),
    j && !quietJob && jobCard(j, { then: refresh }),
    d.set_up && admin && card(`Pick from ${name}`, { note: ["Tick a row and add it to the wiki. With everything below, ", kind === "jira" ? "issues" : "pages", " added there later are taken in too. Reading uses no language model."] }, h("p", { class: "small" }, `Asks ${name} at most ${d.rate.toLocaleString()} times a minute, and less when ${name} says so. `, link(`#/projects/${id}/settings/${kind}`, "Change the speed")), siteTree(id, kind)),
    d.set_up && admin && kind === "jira" && h("form", { class: "card stack", onsubmit: act(async () => { const x = query.value.trim(); await api(`/projects/${id}/picks/jira`, "POST", { items: [{ node: "query:" + x, title: x, trail: [] }] }); await render(); toast("Picked. It is being read now."); }) }, h("h2", {}, "Or add issues by a query"), h("div", { class: "bar last" }, h("label", { class: "f grow" }, h("span", {}, "JQL"), query), h("button", {}, "Add to wiki"))),
    (d.set_up || d.picks.length > 0) && card("Picked", { cls: "flush" }, d.picks.length ? table(["Place", "What", "#Documents", ""], d.picks.map(p => h("tr", {}, h("td", { class: "wrap" }, p.title, p.note && h("div", { class: "small" }, mark("fail", p.note))), h("td", {}, p.node.startsWith("query:") ? "What the query finds" : { tree: "With everything below", one: "Alone", none: "Left out" }[p.mode]), h("td", { class: "num" }, p.mode === "none" ? "" : p.documents),
        h("td", {}, admin && (p.mode === "none" ? h("button", { class: "link", "aria-label": `Include ${p.title} again`, onclick: act(async () => { await api(`/projects/${id}/picks/${kind}`, "POST", { items: [{ node: p.node, title: p.title, trail: p.trail }] }); await render(); }) }, "Include again") : h("button", { class: "link", "aria-label": `Remove ${p.title}`, onclick: remove(p) }, "Remove")))))) : h("p", { class: "calm" }, "Nothing is picked yet."),
      admin && (d.picks.length > 0 || docs.length > 0) && h("div", { class: "bar pad" }, d.set_up && d.picks.length > 0 && !j?.active && h("button", { onclick: act(async () => { await api(`/projects/${id}/sync/${kind}`, "POST"); await render(); }) }, `Read ${name} again`), (d.picks.length > 0 || docs.length > 0) && h("button", { class: "bad", onclick: act(async () => { if (await ask(`Remove everything from ${name}?\n\n${loss(await api(url, "POST", { dry: true }))}\nWhat you picked is forgotten. Nothing changes in ${name}.`)) { await api(url, "POST", {}); await render(); toast("Removed from the wiki."); } }) }, `Remove everything from ${name}`))),
    docs.length > 0 && h("details", { class: "card flush" }, h("summary", {}, plural(docs.length, "document")), docTable(docs, admin))];
};

async function graphPage(q, id) {
  const d = await api(`/projects/${id}/graph?q=${encodeURIComponent(q.get("q") || "")}`), s = h("input", { value: q.get("q") || "", type: "search", placeholder: "Find a function, type or macro", "aria-label": "Find a function, type or macro" }), j = d.job;
  const go = n => (location.hash = `#/projects/${id}/graph?q=${encodeURIComponent(n)}`);
  // The names come from the Git host, so the rest of the page does not wait for them.
  const pick = h("select", {}, h("option", { value: d.branch }, d.branch || "The repository's default branch")), note = h("p", { class: "small" }, "Pull requests into another branch are still compared with that branch.");
  if (isAdmin()) api(`/projects/${id}/branches`).then(b => { const v = pick.value; pick.replaceChildren(h("option", { value: "" }, `Default branch${b.default ? ` (${b.default})` : ""}`), ...(v && !b.branches.includes(v) ? [h("option", { value: v }, `${v} (no longer there)`)] : []), ...b.branches.map(x => h("option", { value: x }, x))); pick.value = v; }).catch(x => (note.textContent = `The branches could not be read: ${x.message}`));
  const chip = x => h("button", { class: "node", onclick: () => go(x.name), title: `${x.path}:${x.line}` }, h("strong", {}, x.name), h("span", { class: "small" }, `${x.path}:${x.line}`)), side_ = (title, l) => h("div", { class: "flow-side" }, h("h3", {}, title, h("span", { class: "count" }, l.length)), l.length ? l.map(chip) : h("p", { class: "small" }, "None found")), fact = (label, v) => h("div", { class: "tile" }, h("span", { class: "label" }, label), h("div", { class: "value" }, h("b", {}, v)));
  return [d.nodes > 0 ? h("div", { class: "tiles" }, fact("Files and symbols", d.nodes.toLocaleString()), fact("Links", d.edges.toLocaleString()), fact("Branch", d.built_from || "–"), fact("Commit", h("code", {}, d.sha || "–"))) : !j?.active && empty("graph", "The code graph is not built yet", "It shows reviews which code a change touches. Choose a branch below to build it."),
    j && (j.active || j.error || j.state === "cancelled") && jobCard(j, { then: refresh }),
    d.nodes > 0 && h("form", { class: "tools", onsubmit: e => { e.preventDefault(); go(s.value); } }, h("label", { class: "searchbox big" }, icon("search"), s), h("button", {}, "Find"), q.get("q") && btn("Clear", { kind: "ghost", href: `#/projects/${id}/graph` })),
    q.get("q") ? (d.hits.length ? d.hits.map(n => h("section", { class: "card flow" }, side_("Used by", n.callers), h("div", { class: "flow-mid" }, h("span", { class: "small" }, cap(n.kind)), h("h2", {}, n.name), h("code", { class: "spot" }, `${n.path}:${n.line}`), n.signature && code(n.signature, false)), side_("Uses", n.callees))) : h("p", { class: "calm" }, "No symbol has this in its name."))
      : d.groups.length > 0 && card("Groups of closely linked code", { cls: "flush" }, table(["Main symbols", "Files", "#Size"], d.groups.map(g => h("tr", {}, h("td", {}, h("div", { class: "chips" }, g.symbols.slice(0, 8).map(x => h("button", { class: "pill mono", onclick: () => go(x) }, x)))), h("td", { class: "wrap small" }, g.files.slice(0, 6).join(", ")), h("td", { class: "num" }, String(g.size)))))),
    isAdmin() && h("form", { class: "card", onsubmit: act(async () => { await api(`/projects/${id}/branch`, "PUT", { branch: pick.value }); await render(); toast("Building the code graph."); }) }, h("div", { class: "cardhead" }, h("div", {}, h("h2", {}, "Branch"), note), j && !j.active && h("div", { class: "end small" }, `Last built ${when(j.finished || j.at)}. `, link(`#/jobs/${j.id}`, "Log"))), h("div", { class: "bar" }, h("label", { class: "f grow" }, h("span", {}, "Build from"), pick), h("button", { disabled: j?.active }, d.nodes ? "Save and rebuild" : "Save and build")))];
}

async function preferences(q, id) {
  const [l, noise] = await Promise.all([api(`/projects/${id}/learnings`), api(`/projects/${id}/noise`)]), admin = me.role === "admin", t = h("input", { required: true }), r = h("input", { placeholder: "cppcheck/variableScope" }), g = h("input", { placeholder: "drivers/*" });
  const listed = (rows, none) => rows.length ? table(["Preference", "Silences", "By", ""], rows.map(x => h("tr", {}, h("td", { class: "wrap" }, x.text), h("td", { class: "wrap" }, x.rule ? h("code", {}, x.rule) : "", x.path_glob && ` in ${x.path_glob}`), h("td", {}, x.author), h("td", {}, admin && h("button", { class: "link", onclick: act(async () => { await api("/learnings/" + x.id, "DELETE"); await render(); }) }, "Remove"))))) : h("p", { class: "calm" }, none);
  return [h("p", { class: "sub" }, "What the team taught the reviewer, in comments or here."),
    noise.rules.length > 0 && card("Rules to silence?", { cls: "flush", note: "The team dismissed at least four in five findings of these rules in the last 90 days. If you keep one, only later dismissals count again." },
      table(["Rule", "Dismissed", "Latest one", ""], noise.rules.map(x => h("tr", {}, h("td", { class: "wrap" }, h("code", {}, x.rule), h("div", { class: "small" }, cap(x.severity))), h("td", { class: "nowrap" }, `${x.dismissed} of ${x.decided}`), h("td", { class: "wrap" }, inlineMd(x.example), x.where && h("div", { class: "small" }, x.where)),
        h("td", {}, admin && h("div", { class: "bar row" }, [["Silence", true], ["Keep", false]].map(([t, silence]) => h("button", { class: "link", "aria-label": `${t} ${x.rule}`, onclick: act(async () => { await api(`/projects/${id}/noise`, "POST", { rule: x.rule, silence }); await render(); toast(silence ? "Silenced." : "Kept."); }) }, t)))))))),
    admin && h("form", { class: "card stack", onsubmit: act(async () => { await api(`/projects/${id}/learnings`, "POST", { text: t.value, rule: r.value, path_glob: g.value }); await render(); }) }, h("h2", {}, "Teach the reviewer"), h("div", { class: "cols three" }, h("label", { class: "f" }, h("span", {}, "Preference, in plain words"), t), h("label", { class: "f" }, h("span", {}, "Rule to silence (optional, tool/rule)"), r), h("label", { class: "f" }, h("span", {}, "Only for these paths (optional)"), g)), h("p", {}, h("button", { class: "main" }, "Add"))),
    card("Preferences", { cls: "flush" }, listed(l.filter(x => x.kind !== "agreed"), "None yet.")),
    card("Comments the team agreed with", { cls: "flush", note: "Filled when a team member replies \"agreed\" or likes a comment. Later reviews look for the same kinds of problems. The newest 40 are used." }, listed(l.filter(x => x.kind === "agreed"), "None yet."))];
}

async function accountPage() {
  const o = h("input", { type: "password", autocomplete: "current-password", required: true }), n = h("input", { type: "password", autocomplete: "new-password", minLength: 10, required: true });
  return [h("p", { class: "sub" }, `Signed in as ${me.name}, ${me.role === "admin" ? "administrator" : "viewer"}.`), h("form", { class: "card stack", onsubmit: act(async e => { await api("/password", "POST", { old: o.value, new: n.value }); toast("Password changed. Other sessions are signed out."); e.target.reset(); }) }, h("h2", {}, "Change your password"), h("div", { class: "cols" }, h("label", { class: "f" }, h("span", {}, "Current password"), o), h("label", { class: "f" }, h("span", {}, "New password, 10 characters or more"), n)), h("p", {}, h("button", {}, "Change password")))];
}
async function peoplePage() {
  const [us, log] = await Promise.all([api("/users"), api("/audit")]), a = h("input", { required: true, autocomplete: "off" }), b = h("input", { type: "password", required: true, minLength: 10, autocomplete: "new-password" }), r = h("select", {}, h("option", { value: "viewer" }, "Viewer"), h("option", { value: "admin" }, "Administrator"));
  return [card("People", { cls: "flush" }, table(["Name", "Role", ""], us.map(u => h("tr", {}, h("td", {}, h("span", { class: "who" }, avatar(u.name), u.name)), h("td", {}, u.role === "admin" ? "Administrator" : "Viewer"), h("td", {}, u.name !== me.name && h("button", { class: "link", onclick: act(async () => { if (await ask(`Remove ${u.name}?`)) { await api("/users/" + u.id, "DELETE"); await render(); } }) }, "Remove")))))),
    h("form", { class: "card stack", onsubmit: act(async () => { await api("/users", "POST", { name: a.value, password: b.value, role: r.value }); await render(); }) }, h("h2", {}, "Add a person"), h("div", { class: "cols three" }, h("label", { class: "f" }, h("span", {}, "Name"), a), h("label", { class: "f" }, h("span", {}, "Password, 10 characters or more"), b), h("label", { class: "f" }, h("span", {}, "Role"), r)), h("p", {}, h("button", { class: "main" }, "Add person"))),
    h("details", { class: "card flush" }, h("summary", {}, "Audit log"), table(["When", "Who", "What", "Where"], log.map(x => h("tr", {}, h("td", { class: "nowrap" }, when(x.at)), h("td", {}, x.actor), h("td", {}, cap(x.action)), h("td", { class: "wrap" }, x.target)))))];
}

// ---- frame -----------------------------------------------------------------------------------
function showLogin() {
  top_.hidden = side.hidden = true; document.body.className = "out"; document.title = "Sign in - ai-review";
  const n = h("input", { autocomplete: "username", required: true }), p = h("input", { type: "password", autocomplete: "current-password", required: true }), wrong = h("p", { class: "wrong", role: "alert" });
  main.replaceChildren(h("div", { class: "login" }, logo(), h("h1", {}, "Sign in to ai-review"), h("form", { onsubmit: act(async () => { wrong.textContent = ""; try { me = await api("/login", "POST", { name: n.value, password: p.value }); } catch (x) { wrong.textContent = x.message; p.select(); return; } await render(); }) }, h("label", { class: "f" }, h("span", {}, "Name"), n), h("label", { class: "f" }, h("span", {}, "Password"), p), wrong, h("button", { class: "main big" }, "Sign in"))));
  n.focus();
}
const logo = () => h("span", { class: "logo", "aria-hidden": "true" }, icon("check"));
// Light, dark, or what the computer uses.
const THEMES = [["", "screen", "Same as the computer"], ["light", "sun", "Light"], ["dark", "moon", "Dark"]];
const setTheme = t => { t ? document.documentElement.dataset.theme = t : delete document.documentElement.dataset.theme; kept("theme", t); };
setTheme(kept("theme") || "");

// ---- places: everything, a group, or a project -------------------------------------------------
let tree = { projects: [], groups: [] }, place = {};
const projectOf = id => tree.projects.find(p => p.id === +id) || missing("project"), groupOf = id => tree.groups.find(g => g.id === +id) || missing("group");
function missing(what) { throw new Error(`There is no such ${what}. It may have been deleted.`); }
const top = (tab, fn) => (q, ...a) => { place = { tab }; return fn(q, ...a); };
const inGroup = (tab, fn) => (q, id, ...a) => { if (+id) groupOf(id); place = { group: +id, tab }; return fn(q, id, ...a); };
const inProject = (tab, fn) => (q, id, ...a) => { projectOf(id); place = { project: +id, tab }; return fn(q, id, ...a); };
const server = (tab, fn) => (q, ...a) => { place = { name: "Server settings", tab }; return fn(q, ...a); };
const whole = fn => (q, id) => fn(q, null, id); // for pages that take (group, project)
const ROUTES = [[/^\/$/, top("", overview)], [/^\/runs$/, top("runs", runsPage)], [/^\/activity$/, top("activity", activityPage)], [/^\/jobs\/(\d+)$/, top("activity", jobPage)], [/^\/projects$/, top("projects", projectsPage)], [/^\/projects\/new$/, top("projects", newProject)],
  [/^\/groups\/(\d+)$/, inGroup("", overview)], [/^\/groups\/(\d+)\/runs$/, inGroup("runs", runsPage)], [/^\/groups\/(\d+)\/activity$/, inGroup("activity", activityPage)], [/^\/groups\/(\d+)\/projects$/, inGroup("projects", projectsPage)], [/^\/groups\/([1-9]\d*)\/settings(?:\/(\w+))?$/, inGroup("settings", groupPage)],
  [/^\/projects\/(\d+)$/, inProject("", whole(overview))], [/^\/projects\/(\d+)\/runs$/, inProject("runs", whole(runsPage))], [/^\/projects\/(\d+)\/wiki$/, inProject("wiki", wikiPage)], [/^\/projects\/(\d+)\/wiki\/confluence$/, inProject("wiki", sitePage("confluence"))], [/^\/projects\/(\d+)\/wiki\/jira$/, inProject("wiki", sitePage("jira"))], [/^\/projects\/(\d+)\/wiki\/files$/, inProject("wiki", filesPage)], [/^\/projects\/(\d+)\/wiki\/doc\/(\d+)$/, inProject("wiki", docPage)], [/^\/projects\/(\d+)\/activity$/, inProject("activity", whole(activityPage))], [/^\/projects\/(\d+)\/graph$/, inProject("graph", graphPage)], [/^\/projects\/(\d+)\/preferences$/, inProject("preferences", preferences)], [/^\/projects\/(\d+)\/settings(?:\/(\w+))?$/, inProject("settings", settingsPage)],
  [/^\/runs\/(\d+)$/, top("runs", runPage)], [/^\/account$/, q => { place = { name: "Your account" }; return accountPage(q); }], [/^\/users$/, server("users", peoplePage)], [/^\/settings$/, server("settings", serverPage)], [/^\/settings\/certificates$/, server("settings/certificates", certificatesPage)], [/^\/settings\/pictures$/, server("settings/pictures", picturesPage)]];
const pageTitle = text => h("h2", { class: "page" }, text);
const PAGES = [["", "Overview", "home"], ["runs", "Reviews", "reviews"], ["wiki", "Wiki", "wiki"], ["graph", "Code graph", "graph"], ["activity", "Activity", "activity"], ["preferences", "Team preferences", "preferences"], ["settings", "Settings", "settings"]];
const TOP = [["", "Overview", "home"], ["runs", "Reviews", "reviews"], ["activity", "Activity", "activity"], ["projects", "Projects", "projects"]];
const SERVER = [["settings", "Language model", "spark"], ["settings/pictures", "Pictures", "image"], ["settings/certificates", "Certificates", "shield"], ["users", "People", "users"]];
const isAdmin = () => me.role === "admin", tabsOf = (project, group) => project ? PAGES.filter(([k]) => k !== "settings" || isAdmin()) : [...TOP, ...(group > 0 && isAdmin() ? [["settings", "Settings", "settings"]] : [])];
// The top of a page: the way back, what can be done here, and the pages of this place.
function drawTop() {
  const { project, group, tab, name, trail = [], actions } = place, p = project && tree.projects.find(x => x.id === project), g = p ? p.group_id : group, inG = tree.groups.find(x => x.id === g), whole = !name && !p && group == null;
  const base = p ? `#/projects/${p.id}` : group != null ? `#/groups/${group}` : "#", tabs = name ? (tab ? SERVER : []) : whole ? [] : tabsOf(p, group), title = name || (p ? p.name : group != null ? inG?.name || "No group" : TOP.find(([k]) => k === tab)?.[1] || "Overview");
  // The last step is the page itself, so it is the heading.
  const steps = [p && inG && [`#/groups/${inG.id}`, inG.name, icon("folder")], [trail.length ? (whole ? (tab ? "#/" + tab : "#/") : base) : "", title, p ? glyph(p.name, !p.enabled) : group != null ? icon("folder") : icon(TOP.find(([k]) => whole && k === tab)?.[2] || "settings")], ...trail].filter(Boolean);
  const sub = p ? [h("span", {}, `${p.repo} on ${HOST[p.provider]}`), !p.enabled && pill("Reviews are off")] : inG && group ? inG.description : "";
  top_.replaceChildren(h("div", { class: "line" }, h("button", { id: "menu", class: "ghost", "aria-label": "Menu", "aria-expanded": "false", "aria-controls": "side", onclick: () => menu(!document.body.classList.contains("open")) }, icon("menu")),
      h("nav", { class: "crumbs", "aria-label": "Where you are" }, h("ol", {}, steps.map(([href, t, i], n) => h("li", {}, n === steps.length - 1 ? h("h1", { "aria-current": "page" }, i, t) : href ? h("a", { href }, i, t) : h("span", {}, i, t))))),
      sub && !trail.length && h("span", { class: "small about" }, sub), h("div", { class: "actions" }, actions)),
    ...(tabs.length ? [h("nav", { class: "tabs", "aria-label": title }, tabs.map(([k, t, i]) => h("a", { href: name ? "#/" + k : k ? `${base}/${k}` : base, "aria-current": tab === k ? "page" : null }, icon(i), t)))] : []));
  const row = $(".tabs"), on = row?.querySelector("[aria-current]"); if (on) row.scrollLeft = on.offsetLeft - row.offsetLeft - 60; // in view on a phone
  document.title = `${trail.at(-1)?.[1] || (tab && tabs.find(t => t[0] === tab)?.[1]) || title} - ${p || name || group != null ? title + " - " : ""}ai-review`;
}

// ---- sidebar and the box that finds any page -----------------------------------------------------
const shutGroups = new Set(JSON.parse(localStorage.getItem("closedGroups") || "[]"));
const menu = open => { document.body.classList.toggle("open", open); $("#menu")?.setAttribute("aria-expanded", open); if (open) side.querySelector("a")?.focus(); };
$("#shade").addEventListener("click", () => menu(false));
function everyPage() {
  const out = [], add = (href, i, ...names) => out.push({ href, icon: i, names });
  for (const [k, t, i] of TOP) add("#/" + k, i, t);
  for (const g of tree.groups) for (const [k, t, i] of tabsOf(0, g.id)) add(`#/groups/${g.id}${k && "/" + k}`, k ? i : "folder", g.name, ...(k ? [t] : []));
  for (const p of tree.projects) {
    for (const [k, t, i] of tabsOf(p.id)) add(`#/projects/${p.id}${k && "/" + k}`, k ? i : p, p.name, ...(k ? [t] : []));
    if (isAdmin()) for (const [k, t] of Object.entries({ general: "General", ...CONNECT, ...SECTIONS })) add(`#/projects/${p.id}/settings/${k}`, SIGN[k], p.name, "Settings", t);
  }
  if (isAdmin()) for (const g of tree.groups) for (const [k, t] of Object.entries({ general: "General", model: CONNECT.model, ...SECTIONS })) add(`#/groups/${g.id}/settings/${k}`, SIGN[k], g.name, "Group settings", t);
  if (isAdmin()) { add("#/projects/new", "plus", "Add project"); for (const [k, t, i] of SERVER) add("#/" + k, i, "Server settings", t); }
  add("#/account", "user", "Your account");
  for (const [k, i, t] of THEMES) out.push({ run: () => { setTheme(k); drawSide(); }, icon: i, names: ["Theme", t] });
  if (isAdmin()) for (const p of tree.projects) out.push({ run: () => startReview(p.id).catch(x => toast(x.message, true)), icon: "play", names: [p.name, "Review a pull request"] });
  return out;
}
function found(text) {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean), here = place.project && tree.projects.find(p => p.id === place.project)?.name;
  const rank = x => { const last = x.names.at(-1).toLowerCase(); return (words.every(w => last.includes(w)) ? 0 : 10) + (last.startsWith(words[0] || "") ? 0 : 3) + x.names.length - (x.names[0] === here ? 2 : 0); };
  const repo = Object.fromEntries(tree.projects.map(p => [`#/projects/${p.id}`, p.repo]));
  return everyPage().filter(x => { const all = `${x.names.join(" ")} ${repo[x.href] || ""}`.toLowerCase(); return words.every(w => all.includes(w)); }).sort((a, b) => rank(a) - rank(b)).slice(0, words.length ? 40 : 12);
}
// One box for every page and the common actions: type, arrows, Enter.
function commands() {
  if (document.querySelector("dialog[open]")) return;
  let hits = [], on = 0; const back = document.activeElement;
  const list = h("div", { class: "hits", role: "listbox", id: "hits", "aria-label": "Results" }), input = h("input", { type: "text", placeholder: "Go to a project, a page or a setting", role: "combobox", "aria-expanded": "true", "aria-controls": "hits", "aria-autocomplete": "list", "aria-label": "Go to a project, a page or a setting", autocomplete: "off", spellcheck: false, oninput: () => { on = 0; draw(); }, onkeydown: e => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); on = (on + (e.key === "ArrowDown" ? 1 : hits.length - 1)) % Math.max(1, hits.length); draw(); }
    if (e.key === "Enter") { e.preventDefault(); go(hits[on]); }
  } });
  const d = h("dialog", { class: "command", "aria-label": "Find a page", onclose: () => { d.remove(); if (back?.isConnected) back.focus({ preventScroll: true }); }, onclick: e => { if (e.target === d) d.close(); } }, h("label", { class: "ask" }, icon("search"), input, h("kbd", {}, "Esc")), list);
  const go = x => { if (!x) return; d.close(); x.run ? x.run() : (location.hash = x.href); };
  const draw = () => {
    hits = found(input.value);
    list.replaceChildren(...(hits.length ? hits.map((x, i) => h("div", { class: "hit-row", role: "option", id: `hit-${i}`, "aria-selected": String(i === on), onmousemove: () => { if (on !== i) { on = i; for (const el of list.children) el.setAttribute("aria-selected", String(el === list.children[i])); } }, onclick: () => go(x) }, typeof x.icon === "object" ? glyph(x.icon.name, !x.icon.enabled) : icon(x.icon), h("span", {}, x.names.at(-1)), x.names.length > 1 && h("span", { class: "small" }, x.names.slice(0, -1).join(" › ")))) : [h("p", { class: "calm" }, "Nothing with this name.")]));
    hits.length ? input.setAttribute("aria-activedescendant", `hit-${on}`) : input.removeAttribute("aria-activedescendant"); list.children[on]?.scrollIntoView({ block: "nearest" });
  };
  document.body.append(d); d.showModal(); draw(); input.focus();
}
function shortcuts() {
  if (document.querySelector("dialog[open]")) return;
  const d = h("dialog", { class: "box", onclose: () => d.remove(), onclick: e => { if (e.target === d) d.close(); } }, h("form", { method: "dialog" }, h("h2", {}, "Keyboard"), h("dl", { class: "keys" }, [["Find anything", "Ctrl", "K"], ["Find anything", "/"], ["Next or previous row", "J", "K"], ["Open the row", "Enter"], ["Close", "Esc"], ["This list", "?"]].map(([t, ...k]) => h("div", {}, h("dt", {}, t), h("dd", {}, k.map(x => h("kbd", {}, x)))))), h("div", { class: "bar end" }, h("button", { class: "main" }, "Close"))));
  document.body.append(d); d.showModal();
}
addEventListener("keydown", e => {
  if (!me) return;
  if (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); return commands(); }
  if (e.key === "Escape" && document.body.classList.contains("open")) { menu(false); $("#menu").focus(); }
  if (e.target.closest?.("input, textarea, select, dialog") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "/") { e.preventDefault(); commands(); }
  if (e.key === "?") shortcuts();
  if (e.key === "j" || e.key === "k") { const all = [...main.querySelectorAll("[data-nav]")].filter(x => x.offsetParent), i = all.indexOf(document.activeElement), to = all[i < 0 ? 0 : i + (e.key === "j" ? 1 : -1)]; to?.focus(); to?.scrollIntoView({ block: "nearest" }); }
});
function drawSide() {
  const held = side.contains(document.activeElement) && document.activeElement.getAttribute("href");
  const { project, group, name, tab } = place, mine = tree.projects.find(p => p.id === project), top = !name && !project && group == null, y = $(".tree")?.scrollTop || 0;
  const nav = (href, i, t, on) => h("a", { href, "aria-current": on ? "true" : null }, i, h("span", {}, t)), RED = p => p.enabled && p.last && (p.last.status === "failed" || p.last.verdict === "fail");
  const item = p => h("li", {}, h("a", { href: `#/projects/${p.id}`, class: p.enabled ? "" : "off", title: p.enabled ? p.repo : `${p.repo}. Reviews are off.`, "aria-current": p.id === project ? "true" : null }, glyph(p.name, !p.enabled), h("span", {}, p.name), RED(p) && h("i", { class: "dot", title: p.last.status === "failed" ? "The last review failed" : "The last review asks for changes" })));
  const inside = g => tree.projects.filter(p => (p.group_id || 0) === g);
  const branch = g => {
    const ps = inside(g.id), shut = shutGroups.has(g.id) && mine?.group_id !== g.id, box = h("ul", { hidden: shut, id: `g-${g.id}` }, ps.map(item));
    const b = h("button", { class: "twist", "aria-expanded": String(!shut), "aria-controls": box.id, "aria-label": `Projects in ${g.name}`, onclick: () => { box.hidden = !box.hidden; b.setAttribute("aria-expanded", !box.hidden); box.hidden ? shutGroups.add(g.id) : shutGroups.delete(g.id); localStorage.setItem("closedGroups", JSON.stringify([...shutGroups])); } }, icon("chevron"));
    return h("li", {}, h("div", { class: "branch" }, h("a", { href: `#/groups/${g.id}`, "aria-current": g.id === group ? "true" : null }, h("span", {}, g.name)), b), box);
  };
  const to = group > 0 ? `?group=${group}` : mine?.group_id ? `?group=${mine.group_id}` : "", theme = kept("theme") || "";
  side.replaceChildren(h("div", { class: "brand" }, h("a", { href: "#/" }, logo(), "ai-review"), btn("", { icon: "keyboard", kind: "ghost", label: "Keyboard shortcuts", onclick: shortcuts })),
    h("button", { class: "finder", onclick: () => { menu(false); commands(); } }, icon("search"), h("span", {}, "Find anything"), h("kbd", {}, "Ctrl K")),
    h("nav", { class: "nav", "aria-label": "All projects" }, TOP.map(([k, t, i]) => nav("#/" + k, icon(i), t, top && tab === k))),
    h("nav", { class: "tree", "aria-label": "Groups and projects" }, h("div", { class: "head" }, h("span", {}, "Projects"), isAdmin() && btn("", { icon: "plus", kind: "ghost", label: "Add project", href: `#/projects/new${to}` })), tree.groups.length > 0 && h("ul", {}, tree.groups.map(branch)), inside(0).length > 0 && [tree.groups.length > 0 && h("p", { class: "small nogroup" }, "No group"), h("ul", {}, inside(0).map(item))], !tree.projects.length && h("p", { class: "small nogroup" }, "None yet")),
    h("div", { class: "foot" }, isAdmin() && nav("#/settings", icon("settings"), "Server settings", name === "Server settings"), nav("#/account", avatar(me.name), me.name, name === "Your account"),
      h("div", { class: "bar row" }, h("div", { class: "segments", role: "group", "aria-label": "Theme" }, THEMES.map(([k, i, t]) => h("button", { type: "button", "aria-pressed": String(k === theme), "aria-label": t, title: t, onclick: () => { setTheme(k); drawSide(); } }, icon(i)))), btn("", { icon: "signout", kind: "ghost", label: "Sign out", onclick: act(async () => { await api("/logout", "POST"); me = null; showLogin(); }) }))));
  $(".tree").scrollTop = y;
  if (held) [...side.querySelectorAll("a")].find(a => a.getAttribute("href") === held)?.focus({ preventScroll: true });
}
let turn = 0, clean = true, at = "";
async function render(moved) {
  if (!me) return;
  const mine = ++turn, [path, query] = (location.hash.slice(1) || "/").split("?"), hit = ROUTES.map(r => [r, path.match(r[0])]).find(x => x[1]), wait = (moved || !main.childNodes.length || document.body.className === "out") && setTimeout(() => { if (mine === turn) { clean = true; main.replaceChildren(skeleton()); } }, 180);
  let kids;
  try {
    const [projects, groups] = await Promise.all([api("/projects"), api("/groups")]);
    if (mine !== turn) return;
    tree = { projects, groups }; place = { name: "Page not found" };
    kids = hit ? await hit[0][1](new URLSearchParams(query), ...hit[1].slice(1)) : [empty("search", "There is no such page", "The address may be old.", btn("Go to the overview", { href: "#/" }))];
  } catch (e) { if (!me) return; if (mine === turn) { place = { name: "This page could not load" }; kids = [empty("warn", "This page could not load", e.message, btn("Try again", { icon: "retry", kind: "main", onclick: () => render(true) }), btn("Go to the overview", { href: "#/" }))]; } }
  finally { clearTimeout(wait); }
  if (mine !== turn) return; // a newer page is already on its way
  top_.hidden = side.hidden = false; document.body.classList.remove("out"); document.body.classList.add("app"); if (moved) menu(false); drawTop(); drawSide(); hideTip(); clean = true; at = location.hash;
  main.replaceChildren(...[kids].flat(9).filter(x => x !== null && x !== undefined && x !== false));
  if (moved) { page_.scrollTo(0, 0); main.focus({ preventScroll: true }); }
}
// Ask before typed settings are lost.
main.addEventListener("input", e => { const form = e.target.closest("[data-guard]"); if (form) { clean = false; form.classList.add("dirty"); } });
addEventListener("beforeunload", e => { if (!clean) e.preventDefault(); });
addEventListener("hashchange", async () => {
  if (location.hash === at && !clean) return;
  if (!clean) { const to = location.hash; history.replaceState(null, "", at || "#/"); if (!await ask("Leave this page without saving your changes?", "Leave")) return; clean = true; history.pushState(null, "", to); }
  render(true);
});
main.append(skeleton());
api("/me").then(u => { me = u; render(); }).catch(x => { if (!/Sign in/.test(x.message)) toast(x.message, true); showLogin(); });

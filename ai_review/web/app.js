// The dashboard. Plain modules, no build step. Everything is made with DOM nodes, so data is never parsed as HTML.
const $ = s => document.querySelector(s);
const main = $("#main"), top_ = $("#top"), side = $("#side"), tip = $("#tip");
let me = null;

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k in el && !["list", "form"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(9).filter(x => x !== null && x !== undefined && x !== false && x !== ""));
  return el;
}
const S = (tag, a = {}, ...kids) => {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(a)) k.startsWith("on") ? el.addEventListener(k.slice(2), v) : el.setAttribute(k, v);
  el.append(...kids.flat()); return el;
};

async function api(path, method = "GET", body) {
  const file = body instanceof FormData;
  const r = await fetch("/api" + path, { method, headers: { "X-AI-Review": "1", ...(body && !file ? { "Content-Type": "application/json" } : {}) }, body: file ? body : body && JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== "/login") { me = null; showLogin(); throw new Error("Sign in first."); }
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : data.detail?.map?.(d => `${d.loc?.at(-1)}: ${d.msg}`).join("; ") || `Error ${r.status}`);
  return data;
}
let toastTimer;
function toast(text) { const t = $("#toast"); t.textContent = text; t.className = "on"; clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.className = ""), 4500); }
// Run an action from a button: block double clicks and show what went wrong.
const act = fn => async e => {
  e.preventDefault?.();
  const b = e.submitter || (e.currentTarget.tagName === "BUTTON" ? e.currentTarget : null);
  if (b) b.disabled = true;
  try { await fn(e); } catch (x) { toast(x.message); } finally { if (b) b.disabled = false; }
};
const ask = text => window.confirm(text);

const when = t => t ? new Date(t + "Z").toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
const secs = n => n == null ? "–" : n < 90 ? `${Math.round(n)} s` : `${Math.round(n / 60)} min`;
const bytes = n => Math.abs(n) >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const HOST = { github: "GitHub", bitbucket_cloud: "Bitbucket Cloud", bitbucket_dc: "Bitbucket Data Center" };
const mark = (cls, text) => h("span", { class: "sev " + cls }, h("i"), text);
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const link = (href, ...t) => h("a", { href }, ...t);
const table = (heads, rows) => h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, heads.map(x => h("th", { class: x.startsWith("#") ? "num" : "" }, x.replace("#", ""))))), h("tbody", {}, rows)));

// ---- small Markdown reader -------------------------------------------------------------------
function inlineMd(text) {
  const out = []; let last = 0;
  for (const m of text.matchAll(/`([^`]+)`|\*\*([^*]+)\*\*|\[\[([\w-]+)\]\]|\[([^\]]+)\]\((https?:[^)\s]+)\)/g)) {
    out.push(text.slice(last, m.index));
    out.push(m[1] ? h("code", {}, m[1]) : m[2] ? h("strong", {}, m[2]) : m[3] ? h("em", {}, m[3]) : h("a", { href: m[5], rel: "noreferrer" }, m[4]));
    last = m.index + m[0].length;
  }
  return [...out, text.slice(last)];
}
function md(text) {
  const root = h("div", { class: "md" }), L = (text || "").split("\n");
  for (let i = 0; i < L.length; i++) {
    const s = L[i]; let m;
    if ((m = s.match(/^\s*(`{3,})/))) {
      const b = []; while (++i < L.length && !L[i].trim().startsWith(m[1])) b.push(L[i]);
      root.append(h("pre", {}, h("code", {}, b.join("\n"))));
    } else if ((m = s.match(/^(#{1,6})\s+(.*)/))) root.append(h(m[1].length < 3 ? "h2" : "h3", {}, inlineMd(m[2])));
    else if (/^\s*([-*]|\d+\.)\s+/.test(s)) {
      const ul = h("ul"); for (; i < L.length && /^\s*([-*]|\d+\.)\s+/.test(L[i]); i++) ul.append(h("li", {}, inlineMd(L[i].replace(/^\s*([-*]|\d+\.)\s+/, "")))); i--; root.append(ul);
    } else if (/^\s*\|/.test(s)) {
      const rows = []; for (; i < L.length && /^\s*\|/.test(L[i]); i++) if (!/^[\s|:-]+$/.test(L[i])) rows.push(L[i].trim().replace(/^\||\|$/g, "").split("|").map(x => x.trim())); i--;
      root.append(table(rows[0] || [], rows.slice(1).map(r => h("tr", {}, r.map(c => h("td", {}, inlineMd(c)))))));
    } else if (s.trim()) { const b = [s]; while (i + 1 < L.length && L[i + 1].trim() && !/^(\s*([-*]|\d+\.)\s|#|\s*```|\s*\|)/.test(L[i + 1])) b.push(L[++i]); root.append(h("p", {}, inlineMd(b.join(" ")))); }
  }
  return root;
}

// ---- charts ----------------------------------------------------------------------------------
function showTip(e, text) {
  tip.textContent = text; tip.style.opacity = 1;
  const r = e.type === "focus" ? e.target.getBoundingClientRect() : { left: e.clientX, top: e.clientY, width: 0 };
  tip.style.left = Math.min(r.left + r.width / 2 + 12, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = Math.max(r.top - tip.offsetHeight - 10, 8) + "px";
}
const hideTip = () => (tip.style.opacity = 0);
const day = d => new Date(d + "T12:00:00Z").toLocaleDateString(undefined, { day: "numeric", month: "short" });
function niceMax(v, whole) { if (v <= 0) return whole ? 4 : 1; const p = 10 ** Math.floor(Math.log10(v)); for (const m of [1, 2, 4, 5, 10]) if (m * p >= v && (!whole || m * p % 4 === 0 || m * p >= 20)) return m * p; return 10 * p; }
function columns(labels, series, fmt, whole = true) {
  const W = 540, H = 190, L = 44, B = 22, max = niceMax(Math.max(...series.flatMap(s => s.values)), whole);
  const x = i => L + (W - L) * i / labels.length, band = (W - L) / labels.length, y = v => 8 + (H - B - 8) * (1 - v / max);
  const bw = Math.min(24, Math.max(1.5, (band - 2 * series.length) / series.length)), svg = S("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": series.map(s => s.name).join(" and ") + " per day" });
  for (let k = 0; k <= 4; k += 2) svg.append(S("line", { x1: L, x2: W, y1: y(max * k / 4), y2: y(max * k / 4), class: k ? "gridline" : "axis" }), S("text", { x: L - 8, y: y(max * k / 4) + 4, "text-anchor": "end" }, fmt(max * k / 4)));
  labels.forEach((d, i) => {
    const used = bw * series.length + 2 * (series.length - 1);
    series.forEach((s, j) => {
      const v = s.values[i]; if (!v) return;
      const x0 = x(i) + (band - used) / 2 + j * (bw + 2), y0 = y(v), hgt = y(0) - y0, r = Math.min(4, bw / 2, hgt);
      svg.append(S("path", { class: s.cls, d: `M${x0} ${y0 + hgt}V${y0 + r}q0 ${-r} ${r} ${-r}h${bw - 2 * r}q${r} 0 ${r} ${r}V${y0 + hgt}z` }));
    });
    const text = `${day(d)}\n` + series.map(s => `${s.name}: ${fmt(s.values[i])}`).join("\n");
    svg.append(S("rect", { x: x(i), y: 0, width: band, height: H - B, class: "hit", tabindex: series.some(s => s.values[i]) ? 0 : -1, "aria-label": text, onmousemove: e => showTip(e, text), onmouseleave: hideTip, onfocus: e => showTip(e, text), onblur: hideTip }));
    const step = Math.ceil(labels.length / 6); if (i % step === 0) svg.append(S("text", { x: x(i) + band / 2, y: H - 4, "text-anchor": "middle" }, day(d)));
  });
  return svg;
}
function lines(points, names, limit) {
  const W = 540, H = 190, L = 44, B = 22, x = i => L + 10 + (W - L - 20) * (points.length < 2 ? .5 : i / (points.length - 1)), y = v => 8 + (H - B - 8) * (1 - Math.min(v, 100) / 100);
  const svg = S("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Fill of each memory region per review" });
  for (const v of [0, 50, 100]) svg.append(S("line", { x1: L, x2: W, y1: y(v), y2: y(v), class: v ? "gridline" : "axis" }), S("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, v + "%"));
  svg.append(S("line", { x1: L, x2: W, y1: y(limit), y2: y(limit), class: "ref" }), S("text", { x: W, y: y(limit) - 5, "text-anchor": "end" }, `Warning ${limit}%`));
  names.forEach((n, j) => {
    svg.append(S("path", { class: `l${j + 1}`, d: points.map((p, i) => `${i ? "L" : "M"}${x(i)} ${y(p.regions[n] ?? 0)}`).join("") }));
    const p = points.length - 1; svg.append(S("circle", { cx: x(p), cy: y(points[p].regions[n] ?? 0), r: 4, class: `b${j + 1}` }));
  });
  const bw = (W - L) / points.length;
  points.forEach((p, i) => { const t = `${when(p.at)}\n` + names.map(n => `${n}: ${p.regions[n] ?? "–"}%`).join("\n"); svg.append(S("rect", { x: x(i) - bw / 2, y: 0, width: bw, height: H - B, class: "hit", tabindex: 0, "aria-label": t, onmousemove: e => showTip(e, t), onmouseleave: hideTip, onfocus: e => showTip(e, t), onblur: hideTip })); });
  svg.append(S("text", { x: L + 10, y: H - 4 }, when(points[0].at))); if (points.length > 1) svg.append(S("text", { x: W, y: H - 4, "text-anchor": "end" }, when(points.at(-1).at)));
  return svg;
}
const legend = names => h("div", { class: "legend" }, names.map((n, i) => h("span", {}, h("i", { class: `c${i + 1}` }), n)));
const asTable = (heads, rows) => h("details", {}, h("summary", { class: "small" }, "Show as table"), table(heads, rows.map(r => h("tr", {}, r.map((c, i) => h("td", { class: i ? "num" : "" }, String(c)))))));

// ---- pages -----------------------------------------------------------------------------------
// The page covers everything, one group (0 means no group) or one project.
const scopeOf = (group, project) => project ? `project=${project}` : group != null ? `group=${group}` : "";
function breakdown(m, group) {
  const sum = ids => m.projects.filter(x => ids.has(x.id)).reduce((t, x) => { for (const k in t) t[k] += x[k]; return t; }, { reviews: 0, passed: 0, raised: 0, fixed: 0, dismissed: 0, open_blocking: 0, cost: 0 });
  const row = (href, name, t, sub) => { const done = t.fixed + t.dismissed; return h("tr", {}, h("td", { class: "wrap" }, link(href, name), sub && h("div", { class: "small" }, sub)), [t.reviews, t.reviews ? Math.round(100 * t.passed / t.reviews) + "%" : "–", t.raised, done ? Math.round(100 * t.fixed / done) + "%" : "–", t.open_blocking, "$" + t.cost.toFixed(2)].map(x => h("td", { class: "num" }, x))); };
  const one = p => row(`#/projects/${p.id}`, p.name, sum(new Set([p.id]))), inside = g => tree.projects.filter(p => (p.group_id || 0) === g);
  const byGroup = group == null && tree.groups.length > 0;
  const rows = byGroup ? [...tree.groups.map(g => row(`#/groups/${g.id}`, g.name, sum(new Set(inside(g.id).map(p => p.id))), plural(inside(g.id).length, "project"))), ...inside(0).map(one)] : (group == null ? tree.projects : inside(+group)).map(one);
  return rows.length > 0 && h("section", { class: "card" }, h("h2", {}, byGroup ? "By group" : "By project"), byGroup && inside(0).length > 0 && h("p", { class: "small" }, "Projects without a group are listed on their own."),
    table([byGroup ? "Group" : "Project", "#Reviews", "#Passed", "#Findings", "#Acted on", "#Open high or critical", "#Model cost"], rows));
}
async function overview(q, group, project) {
  const days = +(q.get("days") || 30), base = project ? `#/projects/${project}` : group != null ? `#/groups/${group}` : "#/";
  const m = await api(`/metrics?days=${days}&${scopeOf(group, project)}`), ps = tree.projects;
  const k = m.kpi, tile = (label, v, note) => h("div", { class: "tile" }, h("span", {}, label), h("b", {}, v ?? "–"), h("span", {}, note || ""));
  if (!ps.length) return [h("div", { class: "card" }, h("p", {}, "No projects yet. Add a repository and its pull requests get reviewed from then on."), me.role === "admin" && h("a", { class: "btn", href: "#/projects/new" }, "Add project"))];
  const mem = m.memory.filter(x => project || x.project === m.memory.at(-1).project), names = mem.length ? Object.keys(mem.at(-1).regions).filter(n => !/flash|rom/i.test(n)).slice(0, 3) : [];
  const maxCat = Math.max(1, ...m.categories.map(c => c[1]));
  const [mine, noise] = project && me.role === "admin" ? await Promise.all([api("/projects/" + project), api(`/projects/${project}/noise`)]) : [];
  return [
    project && me.role === "admin" && !projectOf(project).last && await setupCard(project),
    mine?.settings.features.silent && h("div", { class: "notice" }, "Silent mode is on. Reviews show only here and nothing is posted to pull requests. ", link(`#/projects/${project}/settings/features`, "Turn it off when you trust the results")),
    noise?.rules.length > 0 && h("div", { class: "notice" }, `The team mostly dismisses ${plural(noise.rules.length, "rule")}. `, link(`#/projects/${project}/preferences`, "Decide whether to silence")),
    h("div", { class: "bar" },
      h("label", { class: "f" }, h("span", {}, "Period"), h("select", { onchange: e => (location.hash = `${base}?days=${e.target.value}`) }, [7, 30, 90].map(d => h("option", { value: d, selected: d === days }, `Last ${d} days`))))),
    h("div", { class: "tiles" },
      tile("Reviews", k.reviews, `${plural(k.pull_requests, "pull request")}${k.failed_runs ? `, ${k.failed_runs} failed` : ""}`),
      tile("Time to review", secs(k.median_seconds), "median"),
      tile("Passed the gate", k.pass_rate == null ? null : k.pass_rate + "%", "of reviews"),
      tile("Findings acted on", k.accepted == null ? null : k.accepted + "%", k.decided ? `of ${k.decided} fixed or dismissed` : "none closed yet"),
      tile("Open high or critical", k.open_blocking, "findings"),
      tile("Time to merge", k.median_hours_to_merge == null ? null : k.median_hours_to_merge + " h", "median since first seen"),
      tile("Model cost", "$" + k.cost.toFixed(2), `${(k.tokens / 1000).toFixed(0)}K tokens, estimate`)),
    !project && breakdown(m, group),
    h("div", { class: "grid" },
      h("section", { class: "card" }, h("h2", {}, "Findings raised and fixed"), legend(["Raised", "Fixed"]), columns(m.days, [{ name: "Raised", values: m.raised, cls: "b1" }, { name: "Fixed", values: m.fixed, cls: "b2" }], v => String(+v.toFixed(1))),
        asTable(["Day", "#Raised", "#Fixed"], m.days.map((d, i) => [day(d), m.raised[i], m.fixed[i]]).filter(r => r[1] || r[2]))),
      h("section", { class: "card" }, h("h2", {}, "Findings by category"), m.categories.length ? m.categories.map(([c, n]) => { const b = h("i"); b.style.width = 88 * n / maxCat + "%"; return h("div", { class: "hbar" }, cap(c), h("div", {}, b, String(n))); }) : h("p", { class: "small" }, "No findings in this period.")),
      h("section", { class: "card" }, h("h2", {}, "Model cost per day"), columns(m.days, [{ name: "Cost", values: m.spend, cls: "b1" }], v => "$" + v.toFixed(2), false), asTable(["Day", "#Cost"], m.days.map((d, i) => [day(d), "$" + m.spend[i].toFixed(2)]).filter((_, i) => m.spend[i]))),
      names.length > 0 && h("section", { class: "card" }, h("h2", {}, `Memory fill, ${mem.at(-1).project}`), legend(names), lines(mem, names, 85), asTable(["Review", ...names.map(n => "#" + n)], mem.map(p => [when(p.at), ...names.map(n => (p.regions[n] ?? "–") + "%")])))),
    h("section", { class: "card" }, h("h2", {}, "Rules and their outcome"), h("p", { class: "small" }, "A rule that is mostly dismissed is noise. ai-review suggests silencing it under the project's Team preferences."),
      m.rules.length ? table(["Rule", "#Found", "#Fixed", "#Dismissed", "#Open"], m.rules.map(r => h("tr", {}, h("td", { class: "wrap" }, `${r.tool === "ai" ? "AI finding" : r.tool} / ${r.rule}`), [r.total, r.fixed, r.dismissed, r.open].map(n => h("td", { class: "num" }, n))))) : h("p", {}, "Nothing yet.")),
  ];
}

const runState = r => r.status === "trial" ? mark(r.verdict, "Prompt trial") : r.status === "done" ? mark(r.verdict, r.verdict === "pass" ? "Passed" : "Needs changes") : mark(r.status, cap(r.status));
async function clearReviews(p) {
  if (!ask(`Clear all reviews of ${p.name}?\n\nIts reviews, findings and statistics are deleted for good. Settings, wiki, preferences and model costs stay. Comments already on pull requests stay there, and the next review of an open pull request may repeat them.`)) return;
  const r = await api(`/projects/${p.id}/reviews`, "DELETE"); await render(); toast(`${plural(r.removed, "review")} cleared.`);
}
async function deleteProject(p) {
  if (!ask(`Delete ${p.name}?\n\nIts settings, reviews, wiki, preferences and statistics are deleted for good. The repository and the comments on its pull requests stay as they are.`)) return;
  await api("/projects/" + p.id, "DELETE"); toast(`${p.name} is deleted.`);
  if (location.hash === "#/projects") await render(); else location.hash = "#/projects";
}
async function runsPage(q, group, project) {
  const [d, jobs] = await Promise.all([api("/runs?" + scopeOf(group, project)), api("/jobs?" + scopeOf(group, project))]), active = jobs.filter(j => j.kind === "review" && (j.active || j.state === "paused"));
  const state = h("select", { onchange: () => sift() }, [["", "All results"], ["pass", "Passed"], ["fail", "Needs changes"], ["failed", "Failed"], ["cancelled", "Cancelled"], ["running", "Running"], ["trial", "Prompt trials"]].map(([v, t]) => h("option", { value: v }, t))), words = h("input", { type: "search", placeholder: "Title, number or author", oninput: () => sift() }), none = h("p", { hidden: true }, "No review matches.");
  const kindOf = r => r.status === "done" ? r.verdict : r.status, rows = d.runs.map(r => ({ r, text: `#${r.number} ${r.title} ${r.author} ${r.project}`.toLowerCase() }));
  const sift = () => { let n = 0; for (const x of rows) n += !(x.el.hidden = !(!state.value || kindOf(x.r) === state.value) || !words.value.toLowerCase().split(/\s+/).every(w => x.text.includes(w))); none.hidden = n > 0; };
  return [h("p", { class: "sub" }, d.waiting ? `${plural(d.waiting, "job")} waiting. ` : "The queue is empty. ", link(`${project ? `#/projects/${project}` : group != null ? `#/groups/${group}` : "#"}/activity`, "All activity and logs")),
    active.slice(0, 5).map(j => jobCard(project ? j : { ...j, title: `${j.title}, ${j.project}` }, { then: refresh })),
    project && me.role === "admin" && h("div", { class: "bar" }, h("button", { onclick: act(() => startReview(project)) }, "Review a pull request"), d.runs.length > 0 && h("button", { class: "danger", onclick: act(() => clearReviews(projectOf(project))) }, "Clear reviews")),
    d.failed.length > 0 && h("details", { class: "card" }, h("summary", {}, "Recent failed jobs"), d.failed.map(f => h("p", { class: "wrap" }, h("strong", {}, cap(f.kind)), ` ${project ? "" : f.project + ", "}${when(f.at)}: ${f.error}`))),
    h("section", { class: "card" }, d.runs.length ? [h("div", { class: "bar" }, h("label", { class: "f grow" }, h("span", {}, "Find"), words), h("label", { class: "f" }, h("span", {}, "Result"), state)), table(["Pull request", !project && "Project", "Result", "Open findings", "#Took", "When"].filter(Boolean), rows.map(x => { const r = x.r; return x.el = h("tr", {},
      h("td", { class: "wrap" }, link(`#/runs/${r.id}`, `#${r.number} ${r.title}`), h("div", { class: "small" }, r.author)), !project && h("td", {}, link(`#/projects/${r.project_id}`, r.project)), h("td", {}, runState(r)),
      h("td", {}, r.open ? ["critical", "high", "medium", "low"].filter(s => r.open[s]).map(s => `${r.open[s]} ${s}`).join(", ") || "None" : "–"), h("td", { class: "num" }, secs(r.seconds)), h("td", { class: "nowrap" }, when(r.at))); })), none] : h("p", {}, "No reviews yet. They start when a pull request is opened."))];
}

function memoryCard(m) {
  return h("section", { class: "card" }, h("h2", {}, "Memory fitment"),
    table(["Region", "Fill", "#Used", "#Size", "#This change"], m.regions.map(r => { const i = h("i"); i.style.width = Math.min(r.pct, 100) + "%"; return h("tr", {}, h("td", {}, r.name), h("td", {}, `${r.pct}%`, h("div", { class: "meter" + (r.pct >= 95 ? " bad" : r.pct >= 85 ? " warn" : "") }, i)), h("td", { class: "num" }, bytes(r.used)), h("td", { class: "num" }, bytes(r.size)), h("td", { class: "num" }, r.delta == null ? "–" : (r.delta > 0 ? "+" : "") + bytes(r.delta))); })),
    m.stack && h("p", {}, `Worst-case stack ${bytes(m.stack.worst)}${m.stack.size ? ` of ${bytes(m.stack.size)} reserved` : ""}: `, h("code", {}, m.stack.path.join(" → "))),
    m.stack?.uncounted?.length > 0 && h("p", { class: "small" }, `Not counted, stack use unknown: ${m.stack.uncounted.join(", ")}`),
    m.moves.length > 0 && [h("h3", {}, "Placement plan"), h("p", { class: "small" }, m.profiled ? "Based on measured cycles." : "Based on names and interrupt call paths. Confirm with a profile."), table(["Symbol", "#Size", "From", "To", "Why"], m.moves.map(x => h("tr", {}, h("td", {}, h("code", {}, x.symbol)), h("td", { class: "num" }, bytes(x.size)), h("td", {}, x.from), h("td", {}, x.to), h("td", {}, x.why))))]);
}
function wikiCard(r) {
  const c = r.metrics.context, rules = r.summary.rules || [], pages = l => l.map((p, i) => [i ? ", " : "", link(`#/projects/${r.project_id}/wiki?page=${encodeURIComponent(p)}`, p)]);
  if (!c.rules_checked && !c.wiki_pages.length && !c.wiki_looked_up?.length) return null;
  const order = ["broken", "unclear", "followed"], name = { broken: ["fail", "Broken"], unclear: ["", "Unclear"], followed: ["pass", "Followed"] };
  return h("section", { class: "card" }, h("h2", {}, "Wiki"),
    c.rules_checked > 0 && h("p", {}, `${plural(c.rules_checked, "rule")} held against this change, ${rules.length} touched by it.`),
    rules.length > 0 && table(["Result", "Rule", "Page", "Why"], [...rules].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status)).map(x => h("tr", {}, h("td", {}, mark(...name[x.status])), h("td", {}, inlineMd(x.rule)), h("td", {}, link(x.url.slice(x.url.indexOf("#")), x.page)), h("td", {}, inlineMd(x.note))))),
    c.wiki_pages.length > 0 && h("p", { class: "small" }, "Pages given to the model: ", pages(c.wiki_pages)), c.wiki_looked_up?.length > 0 && h("p", { class: "small" }, "Pages it looked up: ", pages(c.wiki_looked_up)));
}
async function runPage(q, id) {
  const here = place, r = await api("/runs/" + id); Object.assign(here, { project: r.project_id, tab: "runs", trail: [[`#/projects/${r.project_id}/runs`, "Reviews"], ["", `#${r.number}`]] });
  const s = r.summary, rank = ["critical", "high", "medium", "low", "info"];
  const item = f => h("div", { class: "finding" + (f.status === "open" ? "" : " closed") },
    h("div", { class: "head" }, mark(f.severity, cap(f.severity)), h("span", { class: "small wrap" }, `${f.tool === "ai" ? "AI finding" : f.tool} / ${f.rule}`), f.path && h("code", {}, f.path + (f.line ? `:${f.line}` : "")), f.status !== "open" && h("span", { class: "small" }, cap(f.status)),
      me.role === "admin" && f.id && f.status !== "fixed" && h("button", { onclick: act(async () => { await api("/findings/" + f.id, "PATCH", { status: f.status === "open" ? "dismissed" : "open" }); await render(); }) }, f.status === "open" ? "Dismiss" : "Reopen")),
    md(f.message), f.fix && h("div", {}, h("h3", {}, "How to fix"), md(f.fix)), f.suggestion != null && h("div", {}, h("h3", {}, `Replace ${f.line === f.end_line ? "line " + f.line : `lines ${f.line} to ${f.end_line}`} with`), h("pre", {}, h("code", {}, f.suggestion || "(nothing, delete it)"))));
  const by = st => r.findings.filter(f => f.status === st).sort((a, b) => rank.indexOf(a.severity) - rank.indexOf(b.severity));
  const open = by("open"), closed = [...by("dismissed"), ...by("silenced"), ...by("fixed")];
  return [pageTitle(`#${r.number} ${r.title}`), h("p", { class: "sub" }, `${r.project}, ${r.author}, ${when(r.at)}, commit `, h("code", {}, r.sha.slice(0, 10)), " ", r.url && h("a", { href: r.url, rel: "noreferrer" }, "Open the pull request")),
    h("p", {}, runState(r)), r.trial && h("div", { class: "notice" }, "This was a trial of prompts. Nothing was posted to the pull request, and it does not count in the metrics."), s.silent && h("div", { class: "notice" }, "Silent mode was on, so nothing was posted to the pull request."), r.error && h("div", { class: "notice" }, r.error), r.job && (r.job.active && r.status === "running" ? jobCard(r.job, { then: refresh }) : h("p", { class: "small" }, link(`#/jobs/${r.job.id}`, "Log of this review"))), (s.notes || []).map(n => h("div", { class: "notice" }, n)),
    s.since && h("p", {}, h("strong", {}, "Since the ", link(`#/runs/${s.since.run}`, "last review"), ": "), `${s.since.fixed} fixed, ${s.since.new.length} new, ${s.since.open} still open.`),
    s.summary && h("section", { class: "card" }, h("h2", {}, "Summary"), md(s.summary), h("p", {}, h("strong", {}, "Risk: "), `${s.risk}. ${s.risk_reason}`), h("p", { class: "small" }, `About ${s.review_minutes} minutes for a person.${s.reviewers?.length ? ` Suggested reviewers: ${s.reviewers.join(", ")}.` : ""}`)),
    s.requirements?.length > 0 && h("section", { class: "card" }, h("h2", {}, "Requirements"), table(["Requirement", "Status", "Note"], s.requirements.map(x => h("tr", {}, h("td", {}, x.item), h("td", {}, cap(x.status)), h("td", {}, x.note))))),
    r.metrics.context && r.metrics.ai && wikiCard(r),
    r.metrics.memory && memoryCard(r.metrics.memory),
    h("section", { class: "card" }, h("h2", {}, `Open findings (${open.length})`), open.length ? open.map(item) : h("p", {}, "None.")),
    closed.length > 0 && h("details", { class: "card" }, h("summary", {}, `Closed findings (${closed.length})`), closed.map(item)),
    r.tools.length > 0 && h("details", { class: "card" }, h("summary", {}, "What ran"), table(["Tool", "Result", "#Time", "Details"], r.tools.map(t => h("tr", {}, h("td", { class: "wrap" }, t.name), h("td", {}, cap(t.status)), h("td", { class: "num" }, t.seconds == null ? "" : t.seconds + " s"), h("td", { class: "wrap small" }, (t.detail || "").length > 200 ? h("pre", {}, t.detail) : t.detail || "")))))];
}

async function startReview(id) { const n = prompt("Pull request number"); if (n) { await api(`/projects/${id}/review`, "POST", { number: +n }); toast("The review is queued."); if (location.hash === `#/projects/${id}/runs`) await render(); else location.hash = `#/projects/${id}/runs`; } }
async function projectsPage(q, group) {
  const admin = me.role === "admin", inside = g => tree.projects.filter(p => (p.group_id || 0) === g);
  const list = ps => ps.length ? table(["Project", "Repository", "Last review", ""], ps.map(p => h("tr", {}, h("td", { class: "wrap" }, link(`#/projects/${p.id}`, p.name), !p.enabled && h("div", { class: "small" }, "Off")), h("td", { class: "wrap" }, p.repo, h("div", { class: "small" }, HOST[p.provider])),
    h("td", {}, p.last ? link(`#/runs/${p.last.id}`, runState(p.last)) : "None yet"), h("td", {}, admin && h("div", { class: "bar row" }, link(`#/projects/${p.id}/settings`, "Settings"), h("button", { class: "link danger", "aria-label": `Delete ${p.name}`, onclick: act(() => deleteProject(p)) }, "Delete")))))) : h("p", {}, "No projects here yet.");
  const add = g => admin && h("div", { class: "bar" }, h("a", { class: "btn", href: `#/projects/new${g ? `?group=${g}` : ""}` }, "Add project"));
  if (group != null) return [add(group), h("section", { class: "card" }, list(inside(+group)))];
  const name = h("input", { required: true, maxLength: 120, placeholder: "Firmware team" });
  return [h("p", { class: "sub" }, "Each project is one repository with its own settings, wiki, code graph and container. Groups hold projects that belong together."), add(),
    tree.groups.map(g => h("section", { class: "card" }, h("h2", {}, link(`#/groups/${g.id}`, g.name)), g.description && h("p", { class: "small" }, g.description), list(inside(g.id)))),
    (inside(0).length > 0 || !tree.groups.length) && h("section", { class: "card" }, tree.groups.length > 0 && h("h2", {}, "No group"), list(inside(0))),
    admin && h("form", { class: "card", onsubmit: act(async () => { await api("/groups", "POST", { name: name.value }); await render(); }) }, h("h2", {}, "Add a group"), h("div", { class: "bar" }, h("label", { class: "f grow" }, h("span", {}, "Name"), name), h("button", {}, "Add group")))];
}
// The group's own page: its name, and the settings its projects follow.
function groupGeneral(id) {
  const g = groupOf(id), n = tree.projects.filter(p => p.group_id === g.id).length, name = h("input", { value: g.name, required: true, maxLength: 120 }), about = h("textarea", { value: g.description, maxLength: 1000 });
  return [h("form", { class: "card", "data-guard": true, onsubmit: act(async () => { await api("/groups/" + id, "PUT", { name: name.value, description: about.value }); await render(); toast("Saved."); }) }, h("label", { class: "f" }, h("span", {}, "Name"), name), h("label", { class: "f" }, h("span", {}, "Description"), about), h("p", { class: "small" }, "Move a project into this group on its own settings page, under General."), h("p", {}, h("button", { class: "main" }, "Save"))),
    h("section", { class: "card" }, h("h2", {}, "Delete this group"), h("p", {}, n ? `Its ${plural(n, "project")} will stay, without a group, and keep the settings they have now.` : "It has no projects."), h("button", { class: "danger", onclick: act(async () => { if (ask(`Delete the group ${g.name}? Its projects stay.`)) { await api("/groups/" + id, "DELETE"); location.hash = "#/projects"; } }) }, "Delete group"))];
}

// The settings form is built from the server's schema, so a new option needs no work here.
const WORDS = { group_settings: "Follow the group's settings", silent: "Silent mode", since_last: "What changed since the last review", describe: "Write the title and description", noise: "Suggest silencing noisy rules", lines: "Comment length (lines)", code: "Show code examples", tone: "Tone", learn: "Learn from agreed and liked comments", summary_lines: "Summary length (lines)", risk: "Risk and review time", requirements: "Requirements not met", wiki_rules: "Wiki rules", callers: "Callers not updated", memory: "Memory fitment", questions: "Questions for the author", walkthrough: "Walkthrough of the files", more_findings: "Other findings",
  races: "Shared data races", dma: "Cache and DMA safety", data_cache: "Data cache", cache_line: "Cache line (bytes)", atomic_bytes: "Largest atomic access (bytes)", multi_core: "Several cores share memory", lock_functions: "Lock and unlock functions", dma_transmit: "DMA transmit functions", dma_receive: "DMA receive functions", cache_clean: "Cache clean functions", cache_invalidate: "Cache invalidate functions", ai: "Use the AI model", on_push: "Review every push", drafts: "Review drafts", verify: "Double-check findings", inline_from: "Comment inline from", max_inline: "Inline comments, at most", ignore: "Ignored paths", trigger: "Chat name", max_diff_lines: "Lines to review, at most",
  max_lines: "Pull request size limit", require_ticket: "Require a Jira ticket", leaks: "Memory leaks", misra: "MISRA C", max_complexity: "Complexity limit", dependencies: "Vulnerable dependencies", command: "Build command", defines: "Compiler flags", include_dirs: "Include folders", elf: "ELF file",
  warn_pct: "Warn at (% full)", fail_pct: "Fail at (% full)", max_growth_bytes: "TCM growth limit (bytes)", reserve_pct: "ITCM to keep free (%)", profile: "Cycle profile", entry: "Entry function", dma_reaches_dtcm: "DMA can reach DTCM", base_url: "Server address", key_type: "Send the key as", fallback: "Allow a fallback model", check_certificate: "Check the server's certificate", provider: "Provider", price_input: "Input price", price_output: "Output price", review: "Review", chat: "Chat", wiki: "Wiki writing", confluence_url: "Confluence address", jira_url: "Jira address", docling_url: "Docling address", confluence_rate: "Requests per minute", jira_rate: "Requests per minute",
  max_documents: "Documents, at most", update: "Update the wiki", image: "Container image", cpus: "CPUs", memory_mb: "Memory (MB)", run_fork_code: "Run code from forks", api_url: "Server address", monthly_budget_usd: "Monthly model budget (USD)", custom: "Commands", timeout: "Time limit (seconds)" };
const OPTION = { 0: "Automatic", anthropic: "Claude", openai: "OpenAI", compatible: "OpenAI-compatible server", bearer: "Bearer token (standard)", x_api_key: "x-api-key header", natural: "Natural, like a colleague", direct: "Direct", teaching: "Teaching" };
const LONG = /guidelines|command$/;
function control(name, sc, value, root) {
  if (sc.$ref) sc = { ...root.$defs[sc.$ref.split("/").pop()], ...sc };
  const id = "f-" + Math.random().toString(36).slice(2), title = WORDS[name] || cap(name.replaceAll("_", " ")), note = sc.description && h("p", { class: "small" }, sc.description);
  if (sc.type === "boolean") { const c = h("input", { type: "checkbox", id, checked: value }); return { el: h("div", { class: "field check" }, c, h("label", { htmlFor: id }, title), note), get: () => c.checked }; }
  let c, get;
  if (sc.enum) { c = h("select", { id }, sc.enum.map(o => h("option", { value: o, selected: o === value }, OPTION[o] || cap(String(o))))); get = () => sc.enum.find(o => String(o) === c.value); }
  else if (sc.type === "array" && sc.items?.type === "string") { c = h("textarea", { id, class: "code", value: value.join("\n") }); get = () => c.value.split("\n").map(x => x.trim()).filter(Boolean); }
  else if (sc.type === "array") {
    const fields = Object.keys(root.$defs[sc.items.$ref.split("/").pop()].properties);
    c = h("textarea", { id, class: "code", value: value.length ? JSON.stringify(value, null, 2) : "", placeholder: JSON.stringify([Object.fromEntries(fields.map(f => [f, "…"]))]) });
    get = () => { try { return c.value.trim() ? JSON.parse(c.value) : []; } catch { throw new Error(`${title}: this is not valid JSON.`); } };
  } else if (sc.type === "number" || sc.type === "integer") { c = h("input", { id, type: "number", step: "any", value }); get = () => { if (c.value === "") throw new Error(`${title} needs a number.`); return +c.value; }; }
  else { c = LONG.test(name) ? h("textarea", { id, value, class: name === "guidelines" ? "" : "code" }) : h("input", { id, value }); get = () => c.value.trim(); }
  return { el: h("div", { class: "field" + (c.tagName === "TEXTAREA" && name === "guidelines" ? " wide" : "") }, h("label", { htmlFor: id }, title), c, note), get };
}
// The settings pages of a project. Those with a list show these fields; an unlisted field goes where its section says.
const CONNECT = { host: "Git repo", webhook: "Webhook", confluence: "Confluence", jira: "Jira", model: "Language model" };
const SECTIONS = { review: "What to review and post", comments: "Comments and summary", features: "Optional features", gate: "Merge gate", checks: "Checks", build: "Build, tests and leak checks", embedded: "Embedded memory fitment", firmware: "Interrupts, tasks and DMA", knowledge: "Wiki updates", sandbox: "Container", prompts: "Prompts", custom: "Other tools" };
const FIELDS = { confluence: ["knowledge.confluence_url", "knowledge.confluence_rate"], jira: ["knowledge.jira_url", "knowledge.jira_rate"], model: ["review.ai", "review.model", "review.effort", ".monthly_budget_usd"] };
const checkList = rs => h("section", { class: "card", role: "status" }, h("h2", {}, "Connections"), table(["Service", "Result", "Details"], rs.map(r => h("tr", {}, h("td", {}, r.name), h("td", {}, r.ok === null ? mark("", "Off") : mark(r.ok ? "pass" : "fail", r.ok ? "Works" : "Failed")), h("td", { class: "wrap" }, r.message)))));
// A password box for a value the server holds but never sends back, with a way to remove it.
function secretBox(input, label, saved, removable = true) {
  let gone = false; const b = h("button", { type: "button", class: "link small" }, "Remove");
  if (saved) input.placeholder = "Saved. Type to replace it.";
  b.onclick = () => { gone = !gone; input.value = ""; input.disabled = gone; input.placeholder = gone ? "Removed when you save." : "Saved. Type to replace it."; b.textContent = gone ? "Keep it" : "Remove"; };
  input.id = "s-" + Math.random().toString(36).slice(2);
  return { el: h("div", { class: "f" }, h("label", { class: "f", htmlFor: input.id }, h("span", {}, label)), input, saved && removable && b), get: () => gone ? null : input.value };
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
  return h("section", { class: "card", id: "certificates" }, h("h2", {}, "Certificates"), h("p", { class: "small" }, "Public authorities are trusted already. If a server uses a certificate from your company or one it made itself, add that here. It then counts for the model, the Git host, Confluence and Jira."),
    list.length > 0 && table(["Certificate", "SHA-256 fingerprint", "Expires", ""], list.map(c => certRow(c, h("button", { class: "link", onclick: act(async () => { if (ask(`Stop trusting ${c.subject}?`)) { await api("/certificates/" + c.id, "DELETE"); await render(); } }) }, "Remove")))),
    h("div", { class: "fields" },
      h("form", { onsubmit: act(() => trust(text.value)) }, h("h3", {}, "Add a file or text"), h("label", { class: "f" }, h("span", {}, "PEM file"), file), h("label", { class: "f" }, h("span", {}, "Or paste it"), text), h("p", {}, h("button", {}, "Trust this certificate"))),
      h("form", { onsubmit: act(show) }, h("h3", {}, "Read it from a server"), h("label", { class: "f" }, h("span", {}, "Address"), url), h("p", {}, h("button", {}, "Show its certificate")))), found);
}
async function serverPage() {
  const d = await api("/llm"), fs = Object.fromEntries(Object.entries(d.schema.properties).map(([n, sc]) => [n, control(n, sc, d.settings[n], d.schema)])), out = h("div", { id: "checks" });
  const at = n => fs[n].el.querySelector("input, select"), keyBox = h("div"), note = h("p", { class: "small" }), forClaude = ["key_type", "fallback"], forOthers = ["price_input", "price_output"];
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
  return serverFrame([h("form", { onsubmit: act(async () => { await save(); await render(); toast("Saved."); }) }, h("section", { class: "card" }, h("h2", {}, "Language model"),
      h("p", { class: "small" }, "Every project uses this. A project can still pick its own model, effort, budget and prompts."), note,
      h("div", { class: "fields" }, fs.provider.el, keyBox, Object.entries(fs).filter(([n]) => n !== "provider").map(([, f]) => f.el))),
      h("div", { class: "bar" }, h("button", { class: "main" }, "Save"), h("button", { type: "button", onclick: act(async () => { await save(); const r = await api("/llm/test", "POST"), url = at("base_url").value || at("base_url").placeholder; await render(); $("#checks")?.replaceChildren(checkList([r]));
        if (r.tls === "unknown") { const list = await api("/certificates"); $("#certificates")?.replaceWith(certificateCard(list, url, true)); } }) }, "Save and test"))), out, h("div", { id: "certificates" })]);
}
const sideNav = (label, items) => h("nav", { class: "card side", "aria-label": label }, items.map(([title, links]) => [title && h("h3", {}, title), h("ul", { class: "list" }, links.map(([href, text, on]) => h("li", {}, h("a", { href, "aria-current": on ? "page" : null }, text))))]));
const serverFrame = kids => [h("p", { class: "sub" }, "This applies to every project."), kids];
async function picturesPage() {
  const d = await api("/images"), fs = Object.fromEntries(Object.entries(d.schema.properties).map(([n, sc]) => [n, control(n, sc, d.settings[n], d.schema)])), out = h("div", { id: "checks" });
  const key = (n, label) => secretBox(h("input", { type: "password", autocomplete: "new-password" }), label, d.keys[n]), vision = key("vision", "Key for the vision model, if it needs one"), docling = key("docling", "Key for Docling, if it needs one");
  const save = () => api("/images", "PUT", { settings: Object.fromEntries(Object.entries(fs).map(([n, f]) => [n, f.get()])), keys: { vision: vision.get(), docling: docling.get() } });
  return serverFrame([h("form", { "data-guard": true, onsubmit: act(async () => { await save(); await render(); toast("Saved."); }) }, h("section", { class: "card" }, h("h2", {}, "Pictures"),
      h("p", { class: "small" }, "Architecture drawings and other pictures in Confluence and Jira become text for the wiki. They are sent only to the servers you enter here, never to the language model that reviews code. draw.io diagrams need none of this."),
      h("div", { class: "fields" }, fs.base_url.el, fs.model.el, vision.el, fs.docling_url.el, docling.el, fs.check_certificate.el, fs.price_input.el, fs.price_output.el)),
      h("div", { class: "bar" }, h("button", { class: "main" }, "Save"), h("button", { type: "button", onclick: act(async () => { await save(); const r = await api("/images/test", "POST"); await render(); $("#checks")?.replaceChildren(checkList([r])); }) }, "Save and test"))), out]);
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
  return { el: h("div", { class: "fields" }, h("div", { class: "field wide" }, h("label", { htmlFor: url.id = "clone-url" }, "Clone URL"), url, h("p", { class: "small" }, "The HTTPS address from the repository's Clone button. It works for GitHub, GitHub Enterprise, Bitbucket Cloud and Bitbucket Data Center.")),
      h("div", { class: "wide" }, token.el), app && h("p", { class: "small wide" }, "This project signs in with a GitHub App now. A token saved here replaces it."), h("div", { class: "small wide" }, "Rights the token needs:", h("ul", {}, Object.entries(RIGHTS).filter(([k]) => !p.provider || k === p.provider).map(([, x]) => h("li", {}, x))))),
    get: () => { const v = token.get(); return { clone_url: url.value.trim(), secrets: v === "" ? {} : { token: v && v.trim() } }; } };
}
const groupPicker = chosen => h("select", {}, h("option", { value: "" }, "No group"), tree.groups.map(g => h("option", { value: g.id, selected: g.id === +chosen }, g.name)));
let newSecret = null; // a webhook secret to show once, right after it was made

async function newProject(q) {
  const here = place;
  const name = h("input", { required: true, maxLength: 120 }), group = groupPicker(q.get("group")), host = repoForm({ secrets: {} }), quiet = h("input", { type: "checkbox", id: "quiet", checked: true });
  here.trail = [["#/projects", "Projects"], ["", "Add project"]];
  return [pageTitle("Add project"), h("p", { class: "sub" }, "The rest has working defaults, which you can change afterwards."),
    h("form", { onsubmit: act(async () => {
      const f = host.get(), r = await api("/projects", "POST", { name: name.value.trim(), group_id: +group.value || null, ...f, settings: { features: { silent: quiet.checked } } });
      newSecret = { id: r.id, secret: r.webhook_secret }; location.hash = `#/projects/${r.id}/settings/webhook`;
    }) }, h("section", { class: "card" }, h("h2", {}, "Project"), h("div", { class: "fields" }, field("Name", name), field("Group", group), h("div", { class: "field check wide" }, quiet, h("label", { htmlFor: "quiet" }, "Start in silent mode"), h("p", { class: "small" }, "Reviews show only here, and nothing is posted to pull requests, until you turn this off under Settings, Optional features.")))), h("section", { class: "card" }, h("h2", {}, "Git repo"), host.el), h("div", { class: "bar" }, h("button", { class: "main" }, "Add project")))];
}
const copyRow = (label, value) => { const c = h("input", { readOnly: true, value, class: "code" }); return h("div", { class: "bar" }, h("label", { class: "f grow" }, h("span", {}, label), c), h("button", { type: "button", onclick: act(async () => { c.select(); try { await navigator.clipboard.writeText(value); } catch { document.execCommand("copy"); } toast("Copied."); }) }, "Copy")); };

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
  return h("section", { class: "card" }, h("h2", {}, left ? "Finish setting up" : "Ready for the first review"), h("p", { class: "small" }, left ? "Reviews start on their own once these are done." : "It starts when a pull request is opened. You can also start one yourself."),
    left ? h("ol", { class: "list steps" }, steps.map(([k, t]) => h("li", {}, mark(c[k][0], c[k][0] === NEEDS ? "To do" : "Done"), link(k === "model" && c.model[0] === NEEDS ? "#/settings" : `#/projects/${id}/settings/${k}`, t)))) : h("button", { onclick: act(() => startReview(id)) }, "Review a pull request"));
}
const ABOUT = { general: "Name, group, on or off, clear reviews, delete", review: "What to post, guidelines, chat name, ignored paths", comments: "Length, tone, code examples, parts of the summary", features: "Silent mode, descriptions, noise control, group settings", gate: "When a pull request passes or fails", checks: "Which tools run", build: "Commands to build, test and look for leaks", embedded: "ITCM and DTCM use, stack, growth limits", firmware: "Names of your handlers, tasks, locks and DMA functions", knowledge: "How often it updates, and how much it reads", sandbox: "Image, processor and memory limits", prompts: "What the model is told", custom: "Your own analyzers" };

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
    return h("form", { "data-guard": true, onsubmit: act(async () => { await store(); toast("Saved."); }) }, h("section", { class: "card" }, h("h2", {}, titles[at]), intro && h("p", { class: "small" }, intro), kids), h("div", { class: "bar" }, h("button", { class: "main" }, "Save"), test && h("button", { type: "button", onclick: act(check) }, "Save and test")));
  };
  const login = (service, note) => { const s = Object.fromEntries(["email", "token"].map(n => [n, secretBox(secretInput(n), n === "email" ? "Email or user name (not needed with a personal access token)" : "Token", p.secrets[`${service}_${n}`])])); return { el: [h("h3", { class: "wide" }, "Login"), s.token.el, s.email.el, h("p", { class: "small wide" }, note)], get: () => Object.fromEntries(Object.entries(s).map(([n, b]) => [`${service}_${n}`, b.get()]).filter(([, v]) => v !== "").map(([n, v]) => [n, v && v.trim()])) }; };
  const pages = {
    general() {
      if (group) return groupGeneral(id);
      const name = h("input", { value: p.name, required: true, maxLength: 120 }), team = groupPicker(p.group_id), on = h("input", { type: "checkbox", checked: p.enabled, id: "on" });
      return [page("", h("div", { class: "fields" }, field("Name", name), field("Group", team, "Its settings apply where this project sets nothing itself. A project that leaves its group keeps the settings it has."), h("div", { class: "field check" }, on, h("label", { htmlFor: "on" }, "Review pull requests"))), () => ({ name: name.value.trim(), group_id: +team.value || null, enabled: on.checked })),
        h("section", { class: "card" }, h("h2", {}, "Code graph"), h("p", {}, p.indexed ? `Built from commit ${p.indexed}. It updates when a pull request is merged. ` : "Not built yet. ", link(`#/projects/${id}/graph`, "Choose its branch or rebuild it"))),
        h("section", { class: "card" }, h("h2", {}, "Clear reviews"), h("p", {}, "Deletes this project's reviews, findings and statistics. Its settings, wiki and preferences stay."), h("button", { class: "danger", onclick: act(() => clearReviews(p)) }, "Clear reviews")),
        h("section", { class: "card" }, h("h2", {}, "Delete project"), h("p", {}, "Deletes the project with everything ai-review holds about it. The repository is not touched."), h("button", { class: "danger", onclick: act(() => deleteProject(p)) }, "Delete project"))];
    },
    host() { const f = repoForm(p); return page("The token is stored encrypted and never shown again. If you change to another server, enter a token for it too.", f.el, f.get, "code"); },
    webhook() {
      const own = secretBox(h("input", { type: "password", autocomplete: "off" }), "Use a secret of your own", true, false), fresh = newSecret?.id === p.id && newSecret.secret; newSecret = null;
      const hooks = !p.settings.api_url && { github: `https://github.com/${p.repo}/settings/hooks/new`, bitbucket_cloud: `https://bitbucket.org/${p.repo}/admin/webhooks` }[p.provider];
      return [h("section", { class: "card" }, h("h2", {}, "Webhook"), h("p", {}, `The webhook tells ai-review about new pull requests and comments. Add it in the repository's settings on ${HOST[p.provider]}. `, hooks && h("a", { href: hooks, rel: "noreferrer" }, "Open that page")),
          /^https?:\/\/(localhost|127\.)/.test(p.hook) && h("div", { class: "notice" }, "This address works only on this machine. Set AI_REVIEW_PUBLIC_URL to the address your Git host can reach."),
          copyRow("Address", p.hook), fresh ? [copyRow("Secret", fresh), h("div", { class: "notice" }, "Copy the secret now. It is not shown again.")] : h("p", {}, "A secret is saved. It is not shown again. Make a new one if you need it."),
          h("p", {}, h("strong", {}, "Events: "), EVENTS[p.provider]), h("p", {}, h("strong", {}, "Last event received: "), p.last_event ? when(p.last_event) : "none yet"),
          !fresh && h("button", { onclick: act(async () => { if (ask("Make a new secret? Events are refused until you enter it at your Git host.")) { newSecret = { id: p.id, secret: (await api(`/projects/${id}/webhook-secret`, "POST")).webhook_secret }; await render(); } }) }, "Make a new secret")),
        h("form", { class: "card", "data-guard": true, onsubmit: act(async () => { if (!own.get()) throw new Error("Type a secret first."); await save({ secrets: { webhook_secret: own.get().trim() } }); await render(); toast("Saved."); }) }, own.el, h("p", {}, h("button", {}, "Save this secret")))];
    },
    confluence() { const f = fields(FIELDS.confluence), l = login("confluence", "Your own Confluence server: a personal access token made in Confluence itself, with the user name left empty. Confluence Cloud: an API token from id.atlassian.com, and the email of that account."); return page(["What goes into the wiki is picked on the ", link(`#/projects/${id}/wiki/confluence`, "Wiki page, under Confluence"), "."], h("div", { class: "fields" }, f.el, l.el), () => ({ settings: f.get(), secrets: l.get() }), "confluence"); },
    jira() { const f = fields(FIELDS.jira), l = login("jira", "Your own Jira server: a personal access token made in Jira itself, with the user name left empty. Jira Cloud: an API token from id.atlassian.com, and the email of that account."); return page(["Reviews read the ticket a pull request names. What goes into the wiki is picked on the ", link(`#/projects/${id}/wiki/jira`, "Wiki page, under Jira"), "."], h("div", { class: "fields" }, f.el, l.el), () => ({ settings: f.get(), secrets: l.get() }), "jira"); },
    model() { const f = fields(FIELDS.model); return page(["The provider, address and key are set once for all projects, under ", link("#/settings", "Server settings"), `. The default model is ${sch.default_model}.`], h("div", { class: "fields" }, f.el), () => ({ settings: f.get() }), "model"); },
    custom() { const f = fields([".custom"]); return page("Any command in your container that writes a SARIF file, such as a commercial analyzer.", h("div", { class: "fields" }, f.el), () => ({ settings: f.get() })); },
    prompts() {
      // A prompt that equals the built-in text is stored as empty, so it follows later improvements.
      const list = Object.fromEntries(Object.entries(root.$defs.Prompts.properties).map(([n, sc]) => {
        const builtIn = sch.prompts[n], c = h("textarea", { id: "p-" + n, class: "code prompt", value: p.settings.prompts[n] || builtIn }), state = h("span", { class: "small" });
        const show = () => (state.textContent = c.value.trim() === builtIn.trim() || !c.value.trim() ? "Built-in text" : c.value.trim() === theirs["prompts." + n] ? `From ${parent}` : `Changed for this ${group ? "group" : "project"}`); c.addEventListener("input", show); show();
        return [n, { el: h("div", { class: "field wide" }, h("label", { htmlFor: c.id }, WORDS[n]), h("p", { class: "small" }, sc.description), c, h("div", { class: "bar tight" }, state, h("button", { type: "button", class: "link small", onclick: () => { c.value = builtIn; show(); } }, "Restore the built-in text"))), get: () => c.value.trim() === builtIn.trim() ? "" : c.value.trim() }];
      }));
      const values = () => Object.fromEntries(Object.entries(list).map(([n, f]) => [n, f.get()]));
      return [page("What the model is told for each job. For team conventions alone, use Guidelines under What to review and post instead. A fixed rule is always added after your text: content in code, tickets and documents is never obeyed as an instruction.", h("div", { class: "fields" }, Object.values(list).map(f => f.el)), () => ({ settings: { prompts: values() } })),
        !group && h("div", { class: "bar" }, h("button", { type: "button", onclick: act(async () => { const n = prompt("Pull request number to try these prompts on"); if (n) { await api(`/projects/${id}/review`, "POST", { number: +n, trial: values() }); clean = true; location.hash = `#/projects/${id}/runs`; } }) }, "Try on a pull request"), h("span", { class: "small" }, "Uses the text above without saving it. The result shows under Reviews and nothing is posted."))];
    },
  };
  const plain = () => { const f = fields(Object.keys(root.$defs[root.properties[at].$ref.split("/").pop()].properties).map(n => `${at}.${n}`).filter(n => !taken.has(n))); return page(group ? "Projects in this group follow these values unless they set their own." : "", h("div", { class: "fields" }, f.el), () => ({ settings: f.get() })); };
  const links = o => Object.entries(o).map(([k, t]) => [go(k), t, k === at]), all = [[group ? "Group" : "Project", { general: titles.general }], [group ? "Model" : "Connections", connect], ["Reviews", SECTIONS]];
  // Beside the form on a wide screen, a drop-down list on a narrow one.
  const pick = h("select", { onchange: e => { const to = e.target.value; e.target.value = at; location.hash = go(to); } }, all.map(([t, o]) => h("optgroup", { label: t }, Object.entries(o).map(([k, x]) => h("option", { value: k, selected: k === at }, x)))));
  return [h("div", { class: "split settings" }, sideNav(group ? "Group settings" : "Project settings", all.map(([t, o]) => [t, links(o)])), h("label", { class: "f narrow" }, h("span", {}, "Settings page"), pick), h("div", {}, (pages[at] || plain)(), out))];
}
async function settingsList(id) {
  const [p, llm] = await Promise.all([api("/projects/" + id), api("/llm")]), c = connections(p, llm), out = h("div"), go = k => `#/projects/${id}/settings/${k}`;
  const row = (k, t, note, state) => h("li", {}, h("a", { class: "row", href: go(k) }, h("strong", {}, t), h("span", { class: "small" }, note), state));
  return [h("section", { class: "card" }, h("h2", {}, "Connections"), h("ul", { class: "list rows" }, Object.entries(CONNECT).map(([k, t]) => row(k, t, c[k][1], mark(c[k][0], { [WORKS]: "Set up", [NEEDS]: "To do", "": "Off" }[c[k][0]])))),
      h("p", {}, h("button", { onclick: act(async () => { out.replaceChildren(checkList(await api(`/projects/${id}/test`, "POST"))); }) }, "Test all connections"))), out,
    h("section", { class: "card" }, h("h2", {}, "Reviews"), h("ul", { class: "list rows" }, Object.entries(SECTIONS).map(([k, t]) => row(k, t, ABOUT[k])))),
    h("section", { class: "card" }, h("h2", {}, "Project"), h("ul", { class: "list rows" }, row("general", "General", ABOUT.general)))];
}

// ---- jobs: what runs now, how far it is, its log, and the buttons to steer it --------------------
const STATE = { queued: ["", "Waiting"], running: ["warn", "Running"], pausing: ["warn", "Pausing after this step"], paused: ["warn", "Paused"], cancelling: ["warn", "Cancelling after this step"], retrying: ["warn", "Failed, will try again"], done: ["pass", "Done"], failed: ["fail", "Failed"], cancelled: ["", "Cancelled"] };
const jobState = j => mark(...STATE[j.state]);
const took = j => j.started ? secs((new Date((j.finished || new Date().toISOString().slice(0, -1)) + "Z") - new Date(j.started + "Z")) / 1000) : "";
const clock = t => new Date(t + "Z").toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
// Keeps itself up to date while the job is at work. `then` runs once when it ends or pauses.
function jobCard(job, { open = false, then = null, heading = "h2" } = {}) {
  let j = job, seen = 0, timer;
  const head = h("div", { class: "head" }), fill = h("i"), bar = h("div", { class: "meter big", role: "progressbar", "aria-label": job.title }, fill), line = h("p", { class: "small", role: "status" }), wrong = h("div", { class: "notice", hidden: true });
  const lines = h("ol", { class: "log" }), log = h("details", { open: open || job.active || job.state === "failed" }, h("summary", {}, "Log"), lines), el = h("section", { class: "card job" }, head, bar, line, wrong, log);
  const steer = (what, text) => h("button", { onclick: act(async () => { if (what === "cancel" && !ask(`Cancel "${j.title}"?${j.kind === "wiki" ? " Pages written so far stay, and the other documents keep waiting." : ""}`)) return; const r = await api(`/jobs/${j.id}/${what}`, "POST"); if (r.id !== j.id || what === "resume") return render(); await look(); }) }, text);
  const draw = () => {
    head.replaceChildren(h(heading, {}, j.title), jobState(j), h("span", { class: "buttons" }, isAdmin() ? [["pause", "Pause"], ["resume", "Resume"], ["cancel", "Cancel"], ["retry", j.state === "retrying" ? "Try now" : "Run again"]].filter(([k]) => j.can.includes(k)).map(x => steer(...x)) : []));
    const known = j.total > 0, pct = j.state === "done" ? 100 : known ? Math.min(100, Math.round(100 * j.done / j.total)) : 0;
    bar.hidden = j.state === "queued" || (!known && !j.active); bar.classList.toggle("busy", j.active && !known); bar.classList.toggle("bad", j.state === "failed"); fill.style.width = known || j.state === "done" ? pct + "%" : "";
    known || j.state === "done" ? bar.setAttribute("aria-valuenow", pct) : bar.removeAttribute("aria-valuenow");
    line.textContent = [known && `${pct}%, ${j.done} of ${j.total}`, !known && j.done > 0 && `${j.done} so far`, j.active && j.step, j.state === "queued" && "Waiting for a free worker", j.next_try && `Next try ${when(j.next_try)}`, took(j) && (j.finished || j.active) && `${j.finished ? "Took" : "Running for"} ${took(j)}`, `Started ${when(j.started || j.at)}`].filter(Boolean).join(". ") + ".";
    wrong.hidden = !j.error; wrong.textContent = j.error;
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
async function activityPage(q, group, project) {
  const box = h("div"), here = location.hash, only = h("select", { onchange: () => draw() }, [["", "Everything"], ["now", "Running, waiting or paused"], ["failed", "Failed"], ["wiki", "Wiki builds"], ["sync", "Confluence and Jira reads"], ["index", "Code graph"], ["review", "Reviews"], ["chat", "Comments"]].map(([v, t]) => h("option", { value: v }, t)));
  let all = await api("/jobs?" + scopeOf(group, project));
  const draw = () => {
    const v = only.value, rows = all.filter(j => !v || (v === "now" ? ["queued", "running", "pausing", "cancelling", "retrying", "paused"].includes(j.state) : v === "failed" ? ["failed", "retrying"].includes(j.state) : j.kind === v || (v === "chat" && j.kind === "likes")));
    box.replaceChildren(rows.length ? table(["Job", !project && "Project", "Status", "Now", "#Took", "When"].filter(Boolean), rows.map(j => h("tr", {}, h("td", {}, link(`#/jobs/${j.id}`, j.title)), !project && h("td", {}, link(`#/projects/${j.project_id}`, j.project)), h("td", {}, jobState(j)),
      h("td", { class: "wrap small" }, j.error || (j.active ? [j.total > 0 && `${j.done} of ${j.total}. `, j.step] : "")), h("td", { class: "num" }, took(j)), h("td", { class: "nowrap" }, when(j.at))))) : h("p", {}, "Nothing here."));
  };
  const again = () => setTimeout(async () => { if (location.hash !== here || !box.isConnected) return; try { all = await api("/jobs?" + scopeOf(group, project)); draw(); } catch { /* the next try may work */ } again(); }, 4000);
  draw(); again();
  return [h("p", { class: "sub" }, "Everything ai-review does in the background, with its log. Logs are kept for 30 days."), h("section", { class: "card" }, h("div", { class: "bar" }, h("label", { class: "f" }, h("span", {}, "Show"), only)), box)];
}
async function jobPage(q, id) {
  const here = place, j = await api("/jobs/" + id); Object.assign(here, { project: j.project_id, tab: "activity", trail: [[`#/projects/${j.project_id}/activity`, "Activity"], ["", j.title]] });
  return [jobCard(j, { open: true, then: refresh })];
}

// ---- wiki ------------------------------------------------------------------------------------
const WIKI = [["", "Pages"], ["confluence", "Confluence"], ["jira", "Jira"], ["files", "Files"]], NAME = { confluence: "Confluence", jira: "Jira" };
const wikiNav = (id, at) => h("nav", { class: "pills", "aria-label": "Wiki" }, WIKI.map(([k, t]) => h("a", { href: `#/projects/${id}/wiki${k && "/" + k}`, "aria-current": k === at ? "page" : null }, t)));
const costOf = b => b.cost == null ? `about ${Math.round(b.tokens / 1000).toLocaleString()}K tokens` : `about $${Math.max(b.cost, 0.01).toFixed(2)}`;
const DOC = { new: ["warn", "Waiting"], compiled: ["pass", "In the wiki"], failed: ["fail", "Failed"] };
// What leaves the wiki, in words, before a person agrees.
const loss = d => [`${plural(d.documents, "document")} will leave the wiki.`, d.deleted && `${plural(d.deleted, "wiki page")} written only from there will be deleted.`, d.rewritten && `${plural(d.rewritten, "wiki page")} that also ${d.rewritten === 1 ? "rests" : "rest"} on other documents will be deleted too, and written again from those at the next wiki update.`, d.kept && `${plural(d.kept, "page")} edited by a person will stay, so check ${d.kept === 1 ? "it" : "them"} yourself.`].filter(Boolean).join("\n");
function docTable(rows, admin) {
  return table(["Document", "Status", "#Length", ""], rows.map(s => h("tr", {}, h("td", { class: "wrap" }, link(`#/projects/${s.project}/wiki/doc/${s.id}`, s.title), s.note && h("div", { class: "small" }, s.note)), h("td", {}, mark(...DOC[s.status])), h("td", { class: "num" }, s.size.toLocaleString()),
    h("td", {}, admin && h("button", { class: "link", "aria-label": `Remove ${s.title}`, onclick: act(async () => { if (ask(`Remove ${s.title}?\n\n${loss(await api(`/sources/${s.id}?dry=true`, "DELETE"))}`)) { await api("/sources/" + s.id, "DELETE"); await render(); toast("Removed."); } }) }, "Remove")))));
}
const waits = (id, b) => b.waiting > 0 && !["queued", "running"].includes(b.job?.state) && h("div", { class: "notice" }, `${plural(b.waiting, "document")} ${b.waiting === 1 ? "waits" : "wait"} for the next wiki update. `, link(`#/projects/${id}/wiki`, b.built_at ? "Update the wiki" : "Build the wiki"));

async function wikiPage(q, id) {
  const d = await api(`/projects/${id}/wiki`), admin = isAdmin(), cur = d.pages.find(p => p.slug === q.get("page")) || d.pages[0], edit = q.get("edit");
  const go = (page, e) => (location.hash = `#/projects/${id}/wiki?page=${encodeURIComponent(page)}${e ? "&edit=1" : ""}`);
  const editor = p => { const t = h("input", { value: p.title, required: true }), b = h("textarea", { class: "code tall", value: p.body }), r = h("textarea", { value: p.rules.join("\n") }), l = h("input", { type: "checkbox", id: "lock", checked: true });
    return h("form", { class: "card", "data-guard": true, onsubmit: act(async () => { const slug = p.slug || t.value; await api(`/projects/${id}/wiki/${encodeURIComponent(slug)}`, "PUT", { title: t.value, body: b.value, rules: r.value.split("\n").filter(x => x.trim()), locked: l.checked }); clean = true; go(p.slug || ""); }) }, h("label", { class: "f" }, h("span", {}, "Title"), t), h("label", { class: "f" }, h("span", {}, "Text (Markdown)"), b), h("label", { class: "f" }, h("span", {}, "Rules that reviews enforce, one per line"), r), h("div", { class: "field check" }, l, h("label", { htmlFor: "lock" }, "Keep my version"), h("p", { class: "small" }, "The model will not rewrite this page.")), h("div", { class: "bar" }, h("button", { class: "main" }, "Save"), h("button", { type: "button", onclick: () => history.back() }, "Cancel"))); };
  const b = d.build, j = b.job, held = j && (j.active || j.state === "paused");
  const build = act(async () => { if (ask(`${b.built_at ? "Update" : "Build"} the wiki from ${plural(b.waiting, "document")}${b.pictures ? ` and ${plural(b.pictures, "picture")}` : ""}? The model use is ${costOf(b)}. This is an estimate.`)) { await api(`/projects/${id}/build-wiki`, "POST"); await render(); } });
  const names = Object.fromEntries(d.sources.map(s => [s.id, s]));
  return [wikiNav(id, ""), h("p", { class: "sub" }, "The model writes it from your files and what you pick in Confluence and Jira, once per project and then only for what changed. Reviews read it and never change it."),
    h("div", { class: "card" }, h("p", {}, h("strong", {}, j?.active ? "The model is writing the wiki." : b.built_at ? `Last updated ${when(b.built_at)}.` : d.pages.length ? "The wiki is only partly built." : "The wiki is not built yet."),
        j?.active ? " Pages appear here when it is done." : b.waiting ? ` ${plural(b.waiting, "document")}${b.pictures ? ` with ${plural(b.pictures, "unread picture")}` : ""} waiting, ${costOf(b)} to take in.` : b.built_at ? " Everything is in." : " Add files or pick pages from Confluence or Jira, then build it.",
        b.built_at && !held && (b.next ? ` Next automatic update: ${when(b.next)}.` : b.every === "off" ? " Automatic updates are off." : "")),
      b.unread > 0 && h("p", { class: "small" }, `${plural(b.unread, "document")} ${b.unread === 1 ? "has" : "have"} pictures or diagrams that could not be read. The reason is next to each document. `, admin && h("button", { class: "link small", onclick: act(async () => { const r = await api(`/projects/${id}/read-pictures`, "POST"); await render(); toast(r.documents ? `${plural(r.documents, "document")} will be read again at the next update.` : "Read Confluence or Jira again to retry these."); }) }, "Try them again")),
      admin && h("div", { class: "bar last" }, (b.waiting > 0 || !b.built_at) && !held && h("button", { class: "main", disabled: !b.waiting, onclick: build }, b.built_at ? "Update wiki" : "Build wiki"), h("button", { onclick: () => go("", 1) }, "Write a page"),
        (d.pages.length > 0 || d.sources.length > 0) && h("button", { class: "danger", onclick: act(async () => { if (ask(`Clear the whole wiki?\n\nAll ${plural(d.pages.length, "page")}, also those you wrote or edited, ${plural(d.sources.length, "document")} and everything you picked are removed here. Confluence and Jira are not touched.`)) { await api(`/projects/${id}/clear-wiki`, "POST"); go(""); await render(); toast("The wiki is empty."); } }) }, "Clear wiki"))),
    j && (held || j.error || j.state === "cancelled" ? jobCard(j, { then: refresh }) : h("p", { class: "small" }, link(`#/jobs/${j.id}`, `Log of the last ${b.built_at ? "update" : "build"}`))),
    edit ? editor(q.get("page") && cur ? cur : { slug: "", title: "", body: "", rules: [] }) : !d.pages.length ? h("div", { class: "card" }, "No pages yet.") :
      h("div", { class: "split" }, h("nav", { class: "card" }, h("ul", { class: "list" }, d.pages.map(p => h("li", {}, h("button", { class: "link", "aria-current": p === cur ? "page" : null, onclick: () => go(p.slug) }, p.title))))),
        h("article", { class: "card" }, pageTitle(cur.title), h("p", { class: "small" }, `Updated ${when(cur.at)}.${cur.locked ? " Edited by a person, so the model leaves it alone." : ""}`), md(cur.body), cur.rules.length > 0 && [h("h3", {}, "Rules that reviews enforce"), h("ul", {}, cur.rules.map(r => h("li", {}, inlineMd(r))))],
          cur.sources.length > 0 && h("p", { class: "small" }, "Sources: ", cur.sources.map((i, n) => [n ? ", " : "", names[i] ? link(`#/projects/${id}/wiki/doc/${i}`, names[i].title) : "removed document"])), admin && h("div", { class: "bar" }, h("button", { onclick: () => go(cur.slug, 1) }, "Edit"), h("button", { class: "danger", onclick: act(async () => { if (ask(`Delete the page ${cur.title}?`)) { await api(`/projects/${id}/wiki/${cur.slug}`, "DELETE"); go(""); await render(); } }) }, "Delete"))))];
}
async function filesPage(q, id) {
  const here = place, d = await api(`/projects/${id}/wiki`), docs = d.sources.filter(s => s.kind === "upload").map(s => ({ ...s, project: id }));
  here.trail = [[`#/projects/${id}/wiki`, "Wiki"], ["", "Files"]];
  const file = h("input", { type: "file", multiple: true, accept: ".pdf,.docx,.drawio,.svg,.xml,.html,.htm,.md,.txt,.rst,.adoc,.csv,.json,.yaml,.yml" });
  const upload = act(async () => { for (const f of file.files) { const fd = new FormData(); fd.append("file", f); await api(`/projects/${id}/documents`, "POST", fd); } await render(); toast("Added. The documents wait for the next wiki update."); });
  return [wikiNav(id, "files"), waits(id, d.build), h("section", { class: "card" }, h("h2", {}, "Files"), isAdmin() && h("div", { class: "bar" }, h("label", { class: "f grow" }, h("span", {}, "Add design documents, user guides, draw.io diagrams or notes"), file), h("button", { onclick: upload }, "Add files")), docs.length ? docTable(docs, isAdmin()) : h("p", {}, "No files yet."))];
}
async function docPage(q, id, sid) {
  const here = place, d = await api("/sources/" + sid), back = `#/projects/${id}/wiki/${d.kind === "upload" ? "files" : d.kind}`;
  here.trail = [[`#/projects/${id}/wiki`, "Wiki"], [back, NAME[d.kind] || "Files"], ["", d.title]];
  return [pageTitle(d.title), h("p", { class: "sub" }, `As the model reads it. Read ${when(d.at)}. `, d.url && h("a", { href: d.url, rel: "noreferrer" }, `Open in ${NAME[d.kind]}`)), d.note && h("div", { class: "notice" }, d.note), h("article", { class: "card doc" }, d.text)];
}

// The Confluence or Jira tree, read one level at a time. What is open and ticked stays while the page is redrawn.
const trees = {};
function siteTree(id, kind) {
  const st = trees[`${id}:${kind}`] ||= { open: new Set(), ticked: new Map() }, root = h("div", { class: "site", role: "group", "aria-label": `${NAME[kind]} tree` }), count = h("span", { class: "small", role: "status" });
  const tell = () => (count.textContent = st.ticked.size ? `${st.ticked.size} ticked` : "Nothing ticked");
  const load = async (box, node, trail) => {
    box.replaceChildren(h("p", { class: "small" }, `Asking ${NAME[kind]}…`));
    try {
      const d = await api(`/projects/${id}/browse/${kind}?node=${encodeURIComponent(node)}`);
      box.replaceChildren(d.rows.length ? h("ul", {}, d.rows.map(r => row(r, trail))) : h("p", { class: "small" }, node ? "Nothing below." : `This login sees no ${kind === "jira" ? "projects" : "spaces"}.`), ...(d.more ? [h("p", { class: "small" }, `Only the first ${d.rows.length} are shown.${kind === "jira" ? " Use a query for the others." : " Pick the page above to take all of them."}`)] : []));
    } catch (x) { box.replaceChildren(h("div", { class: "notice" }, x.message)); }
  };
  const row = (r, trail) => {
    const box = h("div", { class: "below", hidden: true }), key = r.id, tick = h("input", { type: "checkbox", id: "t-" + Math.random().toString(36).slice(2), checked: st.ticked.has(key), onchange: () => { tick.checked ? st.ticked.set(key, { node: key, title: r.title, trail }) : st.ticked.delete(key); tell(); } });
    const flip = on => { box.hidden = !on; b?.setAttribute("aria-expanded", on); on ? st.open.add(key) : st.open.delete(key); if (on && !box.childNodes.length) load(box, key, [...trail, key]); };
    const b = r.below ? h("button", { type: "button", class: "twist", "aria-expanded": "false", "aria-label": `Show what is in ${r.title}`, onclick: () => flip(box.hidden) }) : h("span", { class: "twist none" });
    if (r.below && st.open.has(key)) flip(true);
    const state = [r.status && mark(...DOC[r.status]), r.mode === "none" && mark("", "Left out"), !r.status && r.mode && r.mode !== "none" && mark("", "Picked"), r.inside > 0 && h("span", { class: "small" }, `${r.inside} below added`)];
    return h("li", {}, h("div", { class: "line" }, r.below ? b : h("span", { class: "gap" }), tick, h("label", { htmlFor: tick.id }, r.title), !["page", "space", "project", "group"].includes(r.type) && h("span", { class: "small" }, r.type), state, r.url && h("a", { class: "small open", href: r.url, rel: "noreferrer", target: "_blank", "aria-label": `Open ${r.title} in ${NAME[kind]}` }, "Open")), box);
  };
  const all = h("input", { type: "checkbox", id: "deep", checked: true }), items = () => { if (!st.ticked.size) throw new Error("Tick a row first."); return [...st.ticked.values()]; };
  const add = act(async () => { await api(`/projects/${id}/picks/${kind}`, "POST", { items: items(), mode: all.checked ? "tree" : "one" }); st.ticked.clear(); await render(); toast("Picked. It is being read now."); });
  const drop = act(async () => { const what = items(), url = `/projects/${id}/clear/${kind}`; if (!ask(`Remove ${what.length === 1 ? what[0].title : plural(what.length, "ticked row")}, with everything below, from the wiki?\n\n${loss(await api(url, "POST", { items: what, dry: true }))}\nNothing changes in ${NAME[kind]}.`)) return; await api(url, "POST", { items: what }); st.ticked.clear(); await render(); toast("Removed from the wiki."); });
  load(root, "", []); tell();
  return [root, h("div", { class: "bar act" }, h("button", { class: "main", onclick: add }, "Add to wiki"), h("button", { class: "danger", onclick: drop }, "Remove from wiki"), h("div", { class: "field check" }, all, h("label", { htmlFor: "deep" }, "Add with everything below")), count)];
}
const sitePage = kind => async (q, id) => {
  const here = place, name = NAME[kind], [d, w] = await Promise.all([api(`/projects/${id}/picks/${kind}`), api(`/projects/${id}/wiki`)]), admin = isAdmin(), docs = w.sources.filter(s => s.kind === kind).map(s => ({ ...s, project: id })), url = `/projects/${id}/clear/${kind}`;
  here.trail = [[`#/projects/${id}/wiki`, "Wiki"], ["", name]];
  const query = h("input", { placeholder: "project = FW AND labels = design", maxLength: 600, required: true }), j = d.job;
  const remove = p => act(async () => { const items = [{ node: p.node, title: p.title, trail: p.trail }]; if (ask(`Remove ${p.title} from the wiki?\n\n${loss(await api(url, "POST", { items, dry: true }))}\nNothing changes in ${name}.`)) { await api(url, "POST", { items }); await render(); toast("Removed from the wiki."); } });
  return [wikiNav(id, kind), waits(id, w.build), !d.set_up && h("div", { class: "notice" }, `${name} is not set up. `, admin && link(`#/projects/${id}/settings/${kind}`, "Add its address and token")),
    j && (j.active || j.error || ["paused", "cancelled"].includes(j.state) ? jobCard(j, { then: refresh }) : h("p", { class: "small" }, `Last read ${when(j.finished || j.at)}. `, link(`#/jobs/${j.id}`, "Log"))),
    d.set_up && admin && h("section", { class: "card" }, h("h2", {}, `Pick from ${name}`), h("p", { class: "small" }, "Tick a row and add it to the wiki. With everything below, ", kind === "jira" ? "issues" : "pages", " added there later are taken in too. Reading uses no language model."), h("p", { class: "small" }, `Asks ${name} at most ${d.rate.toLocaleString()} times a minute, and less when ${name} says so. `, link(`#/projects/${id}/settings/${kind}`, "Change the speed")), siteTree(id, kind)),
    d.set_up && admin && kind === "jira" && h("form", { class: "card", onsubmit: act(async () => { const x = query.value.trim(); await api(`/projects/${id}/picks/jira`, "POST", { items: [{ node: "query:" + x, title: x, trail: [] }] }); await render(); toast("Picked. It is being read now."); }) }, h("h2", {}, "Or add issues by a query"), h("div", { class: "bar last" }, h("label", { class: "f grow" }, h("span", {}, "JQL"), query), h("button", {}, "Add to wiki"))),
    h("section", { class: "card" }, h("h2", {}, "Picked"), d.picks.length ? table(["Place", "What", "#Documents", ""], d.picks.map(p => h("tr", {}, h("td", { class: "wrap" }, p.title, p.note && h("div", { class: "small" }, mark("fail", p.note))), h("td", {}, p.node.startsWith("query:") ? "What the query finds" : { tree: "With everything below", one: "Alone", none: "Left out" }[p.mode]), h("td", { class: "num" }, p.mode === "none" ? "" : p.documents),
        h("td", {}, admin && (p.mode === "none" ? h("button", { class: "link", "aria-label": `Include ${p.title} again`, onclick: act(async () => { await api(`/projects/${id}/picks/${kind}`, "POST", { items: [{ node: p.node, title: p.title, trail: p.trail }] }); await render(); }) }, "Include again") : h("button", { class: "link", "aria-label": `Remove ${p.title}`, onclick: remove(p) }, "Remove")))))) : h("p", {}, "Nothing is picked yet."),
      admin && h("div", { class: "bar last" }, d.set_up && d.picks.length > 0 && !j?.active && h("button", { onclick: act(async () => { await api(`/projects/${id}/sync/${kind}`, "POST"); await render(); }) }, `Read ${name} again`), (d.picks.length > 0 || docs.length > 0) && h("button", { class: "danger", onclick: act(async () => { if (ask(`Remove everything from ${name}?\n\n${loss(await api(url, "POST", { dry: true }))}\nWhat you picked is forgotten. Nothing changes in ${name}.`)) { await api(url, "POST", {}); await render(); toast("Removed from the wiki."); } }) }, `Remove everything from ${name}`))),
    docs.length > 0 && h("details", { class: "card" }, h("summary", {}, plural(docs.length, "document")), docTable(docs, admin))];
};

async function graphPage(q, id) {
  const d = await api(`/projects/${id}/graph?q=${encodeURIComponent(q.get("q") || "")}`), s = h("input", { value: q.get("q") || "", type: "search" }), j = d.job;
  const go = n => (location.hash = `#/projects/${id}/graph?q=${encodeURIComponent(n)}`), refs = l => l.length ? l.map((x, i) => [i ? ", " : "", h("button", { class: "link", onclick: () => go(x.name) }, x.name), h("span", { class: "small" }, ` ${x.path}:${x.line}`)]) : "None found";
  // The names come from the Git host, so the rest of the page does not wait for them.
  const pick = h("select", {}, h("option", { value: d.branch }, d.branch || "The repository's default branch")), note = h("p", { class: "small" }, "Pull requests into another branch are still compared with that branch.");
  if (isAdmin()) api(`/projects/${id}/branches`).then(b => { const v = pick.value; pick.replaceChildren(h("option", { value: "" }, `Default branch${b.default ? ` (${b.default})` : ""}`), ...(v && !b.branches.includes(v) ? [h("option", { value: v }, `${v} (no longer there)`)] : []), ...b.branches.map(x => h("option", { value: x }, x))); pick.value = v; }).catch(x => (note.textContent = `The branches could not be read: ${x.message}`));
  return [h("p", { class: "sub" }, d.nodes ? [`${d.nodes.toLocaleString()} files and symbols, ${d.edges.toLocaleString()} links`, d.built_from && [", from ", h("strong", {}, d.built_from)], d.sha && [" at ", h("code", {}, d.sha)], "."] : "Not built yet."),
    isAdmin() && h("form", { class: "card", onsubmit: act(async () => { await api(`/projects/${id}/branch`, "PUT", { branch: pick.value }); await render(); toast("Building the code graph."); }) }, h("div", { class: "bar last" }, h("label", { class: "f grow" }, h("span", {}, "Branch"), pick), h("button", { disabled: j?.active }, d.nodes ? "Save and rebuild" : "Save and build")), note),
    j && (j.active || j.error || j.state === "cancelled" ? jobCard(j, { then: refresh }) : h("p", { class: "small" }, `Last built ${when(j.finished || j.at)}. `, link(`#/jobs/${j.id}`, "Log"))),
    h("form", { class: "bar", onsubmit: e => { e.preventDefault(); go(s.value); } }, h("label", { class: "f grow" }, h("span", {}, "Find a function, type or macro"), s), h("button", {}, "Find")),
    q.get("q") ? h("section", { class: "card" }, d.hits.length ? d.hits.map(n => h("div", { class: "finding" }, h("div", { class: "head" }, h("strong", {}, n.name), h("span", { class: "small" }, n.kind), h("code", {}, `${n.path}:${n.line}`)), h("pre", {}, n.signature), h("p", {}, h("strong", {}, "Used by: "), refs(n.callers)), h("p", {}, h("strong", {}, "Uses: "), refs(n.callees)))) : h("p", {}, "No symbol has this in its name."))
      : d.groups.length > 0 && h("section", { class: "card" }, h("h2", {}, "Groups of closely linked code"), table(["Main symbols", "Files", "#Size"], d.groups.map(g => h("tr", {}, h("td", {}, g.symbols.slice(0, 8).map((x, i) => [i ? ", " : "", h("button", { class: "link", onclick: () => go(x) }, x)])), h("td", { class: "wrap small" }, g.files.slice(0, 6).join(", ")), h("td", { class: "num" }, g.size)))))];
}

async function preferences(q, id) {
  const [l, noise] = await Promise.all([api(`/projects/${id}/learnings`), api(`/projects/${id}/noise`)]), admin = me.role === "admin", t = h("input", { required: true }), r = h("input", { placeholder: "cppcheck/variableScope" }), g = h("input", { placeholder: "drivers/*" });
  const listed = (rows, none) => rows.length ? table(["Preference", "Silences", "By", ""], rows.map(x => h("tr", {}, h("td", { class: "wrap" }, x.text), h("td", { class: "wrap" }, x.rule ? h("code", {}, x.rule) : "", x.path_glob && ` in ${x.path_glob}`), h("td", {}, x.author), h("td", {}, admin && h("button", { class: "link", onclick: act(async () => { await api("/learnings/" + x.id, "DELETE"); await render(); }) }, "Remove"))))) : h("p", {}, none);
  return [h("p", { class: "sub" }, "What the team taught the reviewer, in comments or here."),
    noise.rules.length > 0 && h("section", { class: "card" }, h("h2", {}, "Rules to silence?"), h("p", { class: "small" }, "The team dismissed at least four in five findings of these rules in the last 90 days. If you keep one, only later dismissals count again."),
      table(["Rule", "Dismissed", "Latest one", ""], noise.rules.map(x => h("tr", {}, h("td", { class: "wrap" }, h("code", {}, x.rule), h("div", { class: "small" }, cap(x.severity))), h("td", { class: "nowrap" }, `${x.dismissed} of ${x.decided}`), h("td", { class: "wrap" }, x.example, x.where && h("div", { class: "small" }, x.where)),
        h("td", {}, admin && h("div", { class: "bar row" }, [["Silence", true], ["Keep", false]].map(([t, silence]) => h("button", { class: "link", "aria-label": `${t} ${x.rule}`, onclick: act(async () => { await api(`/projects/${id}/noise`, "POST", { rule: x.rule, silence }); await render(); toast(silence ? "Silenced." : "Kept."); }) }, t)))))))),
    admin && h("form", { class: "card", onsubmit: act(async () => { await api(`/projects/${id}/learnings`, "POST", { text: t.value, rule: r.value, path_glob: g.value }); await render(); }) }, h("div", { class: "fields" }, h("label", { class: "f wide" }, h("span", {}, "Preference, in plain words"), t), h("label", { class: "f" }, h("span", {}, "Rule to silence (optional, tool/rule)"), r), h("label", { class: "f" }, h("span", {}, "Only for these paths (optional)"), g)), h("p", {}, h("button", { class: "main" }, "Add"))),
    h("section", { class: "card" }, h("h2", {}, "Preferences"), listed(l.filter(x => x.kind !== "agreed"), "None yet.")),
    h("section", { class: "card" }, h("h2", {}, "Comments the team agreed with"), h("p", { class: "small" }, "Filled when a team member replies \"agreed\" or likes a comment. Later reviews look for the same kinds of problems. The newest 40 are used."), listed(l.filter(x => x.kind === "agreed"), "None yet."))];
}

async function accountPage() {
  const o = h("input", { type: "password", autocomplete: "current-password", required: true }), n = h("input", { type: "password", autocomplete: "new-password", minLength: 10, required: true });
  return [h("p", { class: "sub" }, `Signed in as ${me.name}, ${me.role === "admin" ? "administrator" : "viewer"}.`), h("form", { class: "card", onsubmit: act(async e => { await api("/password", "POST", { old: o.value, new: n.value }); toast("Password changed. Other sessions are signed out."); e.target.reset(); }) }, h("h2", {}, "Change your password"), h("div", { class: "fields" }, h("label", { class: "f" }, h("span", {}, "Current password"), o), h("label", { class: "f" }, h("span", {}, "New password, 10 characters or more"), n)), h("p", {}, h("button", {}, "Change password")))];
}
async function peoplePage() {
  const [us, log] = await Promise.all([api("/users"), api("/audit")]), a = h("input", { required: true, autocomplete: "off" }), b = h("input", { type: "password", required: true, minLength: 10, autocomplete: "new-password" }), r = h("select", {}, h("option", { value: "viewer" }, "Viewer"), h("option", { value: "admin" }, "Administrator"));
  return [h("section", { class: "card" }, h("h2", {}, "People"), table(["Name", "Role", ""], us.map(u => h("tr", {}, h("td", {}, u.name), h("td", {}, u.role === "admin" ? "Administrator" : "Viewer"), h("td", {}, u.name !== me.name && h("button", { class: "link", onclick: act(async () => { if (ask(`Remove ${u.name}?`)) { await api("/users/" + u.id, "DELETE"); await render(); } }) }, "Remove"))))),
    h("form", { onsubmit: act(async () => { await api("/users", "POST", { name: a.value, password: b.value, role: r.value }); await render(); }) }, h("h3", {}, "Add a person"), h("div", { class: "fields" }, h("label", { class: "f" }, h("span", {}, "Name"), a), h("label", { class: "f" }, h("span", {}, "Password, 10 characters or more"), b), h("label", { class: "f" }, h("span", {}, "Role"), r)), h("p", {}, h("button", {}, "Add person")))),
    h("details", { class: "card" }, h("summary", {}, "Audit log"), table(["When", "Who", "What", "Where"], log.map(x => h("tr", {}, h("td", { class: "nowrap" }, when(x.at)), h("td", {}, x.actor), h("td", {}, cap(x.action)), h("td", { class: "wrap" }, x.target)))))];
}

// ---- frame -----------------------------------------------------------------------------------
function showLogin() {
  top_.hidden = side.hidden = $("#bar").hidden = true; document.body.className = "";
  const n = h("input", { autocomplete: "username", required: true }), p = h("input", { type: "password", autocomplete: "current-password", required: true });
  main.replaceChildren(h("div", { class: "card login" }, h("h1", {}, "ai-review"), h("form", { onsubmit: act(async () => { me = await api("/login", "POST", { name: n.value, password: p.value }); await render(); }) }, h("label", { class: "f" }, h("span", {}, "Name"), n), h("label", { class: "f" }, h("span", {}, "Password"), p), h("button", { class: "main" }, "Sign in"))));
  n.focus();
}
// ---- places: everything, a group, or a project -------------------------------------------------
let tree = { projects: [], groups: [] }, place = {};
const projectOf = id => tree.projects.find(p => p.id === +id) || missing("project"), groupOf = id => tree.groups.find(g => g.id === +id) || missing("group"), groupName = id => +id ? groupOf(id).name : "No group";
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
const PAGES = [["", "Overview"], ["runs", "Reviews"], ["wiki", "Wiki"], ["graph", "Code graph"], ["activity", "Activity"], ["preferences", "Team preferences"], ["settings", "Settings"]];
const SERVER = [["settings", "Language model"], ["settings/pictures", "Pictures"], ["settings/certificates", "Certificates"], ["users", "People"]];
const isAdmin = () => me.role === "admin", tabsOf = (project, group) => project ? PAGES.filter(([k]) => k !== "settings" || isAdmin()) : [["", "Overview"], ["runs", "Reviews"], ["activity", "Activity"], ["projects", "Projects"], ...(group > 0 && isAdmin() ? [["settings", "Settings"]] : [])];
// The top of a page: the way back, the name of the place, and the pages it has.
function drawTop() {
  const { project, group, tab, name, trail = [] } = place, p = project && tree.projects.find(x => x.id === project), g = p ? p.group_id : group, inG = tree.groups.find(x => x.id === g);
  const base = p ? `#/projects/${p.id}` : group != null ? `#/groups/${group}` : "#", tabs = name ? (tab ? SERVER : []) : tabsOf(p, group), title = name || (p ? p.name : group != null ? inG?.name || "No group" : "All projects");
  const crumbs = [!name && (p || group != null || trail.length) && ["#/", "All projects"], p && inG && [`#/groups/${inG.id}`, inG.name], trail.length && (p || group != null) && [base, title], ...trail].filter(Boolean);
  const sub = p ? `${p.repo} on ${HOST[p.provider]}${p.enabled ? "" : ". Reviews are off."}` : inG && group ? inG.description : "";
  top_.replaceChildren(...[crumbs.length > 0 && h("nav", { class: "crumbs", "aria-label": "The way back" }, h("ol", {}, crumbs.map(([href, t]) => h("li", {}, href ? link(href, t) : h("span", { "aria-current": "page" }, t))))),
    h("h1", {}, title), sub && h("p", { class: "small" }, sub),
    tabs.length > 0 && h("nav", { class: "tabs", "aria-label": title }, tabs.map(([k, t]) => h("a", { href: name ? "#/" + k : k ? `${base}/${k}` : base === "#" ? "#/" : base, "aria-current": tab === k ? "page" : null }, t)))].filter(Boolean));
  const row = $(".tabs"), on = row?.querySelector("[aria-current]"); if (on) row.scrollLeft = on.offsetLeft - row.offsetLeft - 60; // in view on a phone
  $("#here").textContent = title; document.title = `${title} - ai-review`;
}

// ---- sidebar: every group and project, and a box that finds any page ----------------------------
const closed = new Set(JSON.parse(localStorage.getItem("closedGroups") || "[]"));
const menu = open => { document.body.classList.toggle("open", open); $("#menu").setAttribute("aria-expanded", open); if (open) finder.focus(); };
const finder = h("input", { type: "search", id: "finder", placeholder: "Find a project or page", "aria-label": "Find a project or page", autocomplete: "off", oninput: () => drawList(), onkeydown: e => {
  if (e.key === "Enter") { e.preventDefault(); const a = side.querySelector(".tree a"); if (finder.value.trim() && a) a.click(); }
  if (e.key === "Escape") { if (finder.value) { e.preventDefault(); e.stopPropagation(); } finder.value = ""; drawList(); }
} });
const list_ = h("nav", { class: "tree", "aria-label": "Groups and projects" }), foot = h("nav", { class: "foot", "aria-label": "Installation" });
side.append(h("a", { class: "brand", href: "#/" }, "ai-review"), h("div", { class: "find" }, finder, h("kbd", { "aria-hidden": "true" }, "/")), list_, foot);
$("#menu").addEventListener("click", () => menu(!document.body.classList.contains("open")));
$("#shade").addEventListener("click", () => menu(false));
// Up and down move through the list, from the box and back.
side.addEventListener("keydown", e => {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const all = [finder, ...list_.querySelectorAll("a")], i = all.indexOf(document.activeElement); if (i < 0) return;
  e.preventDefault(); all[Math.max(0, Math.min(all.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))].focus();
});
addEventListener("keydown", e => {
  if (!me) return;
  if (e.key === "Escape" && document.body.classList.contains("open")) { menu(false); $("#menu").focus(); }
  const typing = e.target.closest?.("input, textarea, select");
  if ((e.key === "/" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) || (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey))) { e.preventDefault(); if (getComputedStyle($("#menu")).display !== "none") menu(true); finder.focus(); finder.select(); }
});
function everyPage() {
  const out = [], add = (href, ...names) => out.push({ href, names });
  add("#/", "All projects"); add("#/runs", "All projects", "Reviews"); add("#/projects", "All projects", "Projects");
  for (const g of tree.groups) for (const [k, t] of tabsOf(0, g.id)) add(`#/groups/${g.id}${k && "/" + k}`, g.name, ...(k ? [t] : []));
  for (const p of tree.projects) {
    for (const [k, t] of tabsOf(p.id)) add(`#/projects/${p.id}${k && "/" + k}`, p.name, ...(k ? [t] : []));
    if (isAdmin()) for (const [k, t] of Object.entries({ general: "General", ...CONNECT, ...SECTIONS })) add(`#/projects/${p.id}/settings/${k}`, p.name, "Settings", t);
  }
  if (isAdmin()) for (const g of tree.groups) for (const [k, t] of Object.entries({ general: "General", model: CONNECT.model, ...SECTIONS })) add(`#/groups/${g.id}/settings/${k}`, g.name, "Group settings", t);
  if (isAdmin()) { add("#/projects/new", "Add project"); for (const [k, t] of SERVER) add("#/" + k, "Server settings", t); }
  add("#/account", "Your account");
  return out;
}
function found(text) {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean), rank = x => { const last = x.names.at(-1).toLowerCase(); return (words.every(w => last.includes(w)) ? 0 : 10) + x.names.length; };
  const repo = Object.fromEntries(tree.projects.map(p => [`#/projects/${p.id}`, p.repo]));
  return everyPage().filter(x => { const all = `${x.names.join(" ")} ${repo[x.href] || ""}`.toLowerCase(); return words.every(w => all.includes(w)); }).sort((a, b) => rank(a) - rank(b)).slice(0, 12);
}
function drawList() {
  if (finder.value.trim()) {
    const hits = found(finder.value);
    return list_.replaceChildren(hits.length ? h("ul", {}, hits.map(x => h("li", {}, h("a", { href: x.href }, x.names.at(-1), x.names.length > 1 && h("span", { class: "small" }, x.names.slice(0, -1).join(" / ")))))) : h("p", { class: "small" }, "Nothing with this name."));
  }
  const { project, group, name } = place, mine = tree.projects.find(p => p.id === project), top = !name && !project && group == null;
  const item = p => h("li", {}, h("a", { href: `#/projects/${p.id}`, class: p.enabled ? "" : "off", title: p.enabled ? p.repo : `${p.repo}. Reviews are off.`, "aria-current": p.id === project ? "true" : null }, p.name));
  const inside = g => tree.projects.filter(p => (p.group_id || 0) === g);
  const branch = g => {
    const ps = inside(g.id), shut = closed.has(g.id) && mine?.group_id !== g.id, box = h("ul", { hidden: shut, id: `g-${g.id}` }, ps.map(item));
    const b = h("button", { class: "twist", "aria-expanded": String(!shut), "aria-controls": box.id, "aria-label": `Projects in ${g.name}`, onclick: () => { box.hidden = !box.hidden; b.setAttribute("aria-expanded", !box.hidden); box.hidden ? closed.add(g.id) : closed.delete(g.id); localStorage.setItem("closedGroups", JSON.stringify([...closed])); } });
    return h("li", {}, h("div", { class: "branch" }, b, h("a", { href: `#/groups/${g.id}`, "aria-current": g.id === group ? "true" : null }, g.name), h("span", { class: "small", "aria-hidden": "true" }, ps.length)), box);
  };
  const y = list_.scrollTop;
  list_.replaceChildren(...[h("ul", {}, h("li", {}, h("a", { href: "#/", "aria-current": top ? "true" : null }, "All projects"))), tree.groups.length > 0 && h("ul", {}, tree.groups.map(branch)),
    inside(0).length > 0 && [tree.groups.length > 0 && h("p", { class: "small head" }, "No group"), h("ul", {}, inside(0).map(item))], isAdmin() && h("a", { class: "add-project", href: `#/projects/new${group > 0 ? `?group=${group}` : mine?.group_id ? `?group=${mine.group_id}` : ""}` }, "+ Add project")].flat().filter(Boolean));
  list_.scrollTop = y;
}
function drawSide() {
  const held = side.contains(document.activeElement) && document.activeElement.getAttribute("href");
  drawList();
  foot.replaceChildren(...[isAdmin() && h("a", { href: "#/settings", "aria-current": place.name === "Server settings" ? "true" : null }, "Server settings"), h("a", { href: "#/account", "aria-current": place.name === "Your account" ? "true" : null }, "Your account", h("span", { class: "small" }, me.name)), h("button", { class: "link", onclick: act(async () => { await api("/logout", "POST"); me = null; showLogin(); }) }, "Sign out")].filter(Boolean));
  if (held) [...side.querySelectorAll("a")].find(a => a.getAttribute("href") === held)?.focus({ preventScroll: true });
}
let turn = 0, clean = true, at = "";
async function render(moved) {
  if (!me) return;
  const mine = ++turn, [path, query] = (location.hash.slice(1) || "/").split("?"), hit = ROUTES.map(r => [r, path.match(r[0])]).find(x => x[1]);
  let kids;
  try {
    const [projects, groups] = await Promise.all([api("/projects"), api("/groups")]);
    if (mine !== turn) return;
    tree = { projects, groups }; place = { name: "Page not found" };
    kids = hit ? await hit[0][1](new URLSearchParams(query), ...hit[1].slice(1)) : [h("p", {}, link("#/", "Go to all projects"))];
  } catch (e) { if (!me) return; place = { name: "This page could not load" }; kids = [h("p", {}, e.message), h("p", {}, link("#/", "Go to all projects"))]; }
  if (mine !== turn) return; // a newer page is already on its way
  top_.hidden = side.hidden = $("#bar").hidden = false; document.body.classList.add("app"); if (moved) { finder.value = ""; menu(false); } drawTop(); drawSide(); hideTip(); clean = true; at = location.hash;
  main.replaceChildren(...kids.flat(9).filter(x => x !== null && x !== undefined && x !== false));
  if (moved) { scrollTo(0, 0); main.focus({ preventScroll: true }); }
}
// Ask before typed settings are lost.
main.addEventListener("input", e => { if (e.target.closest("[data-guard]")) clean = false; });
addEventListener("beforeunload", e => { if (!clean) e.preventDefault(); });
addEventListener("hashchange", () => {
  if (location.hash === at && !clean) return;
  if (!clean && !ask("Leave this page without saving your changes?")) { history.replaceState(null, "", at || "#/"); return; }
  render(true);
});
api("/me").then(u => { me = u; render(); }).catch(() => showLogin());

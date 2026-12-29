// The dashboard. Plain modules, no build step. Everything is made with DOM nodes, so data is never parsed as HTML.
const $ = s => document.querySelector(s);
const main = $("#main"), top_ = $("#top"), tip = $("#tip");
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
async function overview(q) {
  const project = q.get("project") || "", days = +(q.get("days") || 30);
  const [ps, m] = await Promise.all([api("/projects"), api(`/metrics?days=${days}${project ? `&project=${project}` : ""}`)]);
  const go = (k, v) => { q.set(k, v); if (!v) q.delete(k); location.hash = "#/?" + q; };
  const k = m.kpi, tile = (label, v, note) => h("div", { class: "tile" }, h("span", {}, label), h("b", {}, v ?? "–"), h("span", {}, note || ""));
  if (!ps.length) return [h("h1", {}, "Overview"), h("div", { class: "card" }, h("p", {}, "No projects yet. Add a repository and its pull requests get reviewed from then on."), me.role === "admin" && h("a", { class: "btn", href: "#/projects/new" }, "Add project"))];
  const mem = m.memory.filter(x => project || x.project === m.memory.at(-1).project), names = mem.length ? Object.keys(mem.at(-1).regions).filter(n => !/flash|rom/i.test(n)).slice(0, 3) : [];
  const maxCat = Math.max(1, ...m.categories.map(c => c[1]));
  return [
    h("h1", {}, "Overview"), h("p", { class: "sub" }, "What the reviews found and what came of it."),
    h("div", { class: "bar" },
      h("label", { class: "f" }, h("span", {}, "Project"), h("select", { onchange: e => go("project", e.target.value) }, h("option", { value: "" }, "All projects"), ps.map(p => h("option", { value: p.id, selected: String(p.id) === project }, p.name)))),
      h("label", { class: "f" }, h("span", {}, "Period"), h("select", { onchange: e => go("days", e.target.value) }, [7, 30, 90].map(d => h("option", { value: d, selected: d === days }, `Last ${d} days`))))),
    h("div", { class: "tiles" },
      tile("Reviews", k.reviews, `${plural(k.pull_requests, "pull request")}${k.failed_runs ? `, ${k.failed_runs} failed` : ""}`),
      tile("Time to review", secs(k.median_seconds), "median"),
      tile("Passed the gate", k.pass_rate == null ? null : k.pass_rate + "%", "of reviews"),
      tile("Findings acted on", k.accepted == null ? null : k.accepted + "%", k.decided ? `of ${k.decided} fixed or dismissed` : "none closed yet"),
      tile("Open high or critical", k.open_blocking, "findings"),
      tile("Time to merge", k.median_hours_to_merge == null ? null : k.median_hours_to_merge + " h", "median since first seen"),
      tile("Model cost", "$" + k.cost.toFixed(2), `${(k.tokens / 1000).toFixed(0)}K tokens, estimate`)),
    h("div", { class: "grid" },
      h("section", { class: "card" }, h("h2", {}, "Findings raised and fixed"), legend(["Raised", "Fixed"]), columns(m.days, [{ name: "Raised", values: m.raised, cls: "b1" }, { name: "Fixed", values: m.fixed, cls: "b2" }], v => String(+v.toFixed(1))),
        asTable(["Day", "#Raised", "#Fixed"], m.days.map((d, i) => [day(d), m.raised[i], m.fixed[i]]).filter(r => r[1] || r[2]))),
      h("section", { class: "card" }, h("h2", {}, "Findings by category"), m.categories.length ? m.categories.map(([c, n]) => { const b = h("i"); b.style.width = 88 * n / maxCat + "%"; return h("div", { class: "hbar" }, cap(c), h("div", {}, b, String(n))); }) : h("p", { class: "small" }, "No findings in this period.")),
      h("section", { class: "card" }, h("h2", {}, "Model cost per day"), columns(m.days, [{ name: "Cost", values: m.spend, cls: "b1" }], v => "$" + v.toFixed(2), false), asTable(["Day", "#Cost"], m.days.map((d, i) => [day(d), "$" + m.spend[i].toFixed(2)]).filter((_, i) => m.spend[i]))),
      names.length && h("section", { class: "card" }, h("h2", {}, `Memory fill, ${mem.at(-1).project}`), legend(names), lines(mem, names, 85), asTable(["Review", ...names.map(n => "#" + n)], mem.map(p => [when(p.at), ...names.map(n => (p.regions[n] ?? "–") + "%")])))),
    h("section", { class: "card" }, h("h2", {}, "Rules and their outcome"), h("p", { class: "small" }, "A rule that is mostly dismissed is noise. Silence it under the project's Preferences."),
      m.rules.length ? table(["Rule", "#Found", "#Fixed", "#Dismissed", "#Open"], m.rules.map(r => h("tr", {}, h("td", { class: "wrap" }, `${r.tool === "ai" ? "AI finding" : r.tool} / ${r.rule}`), [r.total, r.fixed, r.dismissed, r.open].map(n => h("td", { class: "num" }, n))))) : h("p", {}, "Nothing yet.")),
  ];
}

const runState = r => r.status === "trial" ? mark(r.verdict, "Prompt trial") : r.status === "done" ? mark(r.verdict, r.verdict === "pass" ? "Passed" : "Needs changes") : mark(r.status, cap(r.status));
async function runsPage(q) {
  const d = await api("/runs" + (q.get("project") ? `?project=${q.get("project")}` : ""));
  return [h("h1", {}, "Reviews"), h("p", { class: "sub" }, d.waiting ? `${plural(d.waiting, "job")} waiting.` : "The queue is empty."),
    d.failed.length > 0 && h("details", { class: "card" }, h("summary", {}, "Recent failed jobs"), d.failed.map(f => h("p", { class: "wrap" }, h("strong", {}, cap(f.kind)), ` ${when(f.at)}: ${f.error}`))),
    h("section", { class: "card" }, d.runs.length ? table(["Pull request", "Project", "Result", "Open findings", "#Took", "When"], d.runs.map(r => h("tr", {},
      h("td", { class: "wrap" }, link(`#/runs/${r.id}`, `#${r.number} ${r.title}`), h("div", { class: "small" }, r.author)), h("td", {}, r.project), h("td", {}, runState(r)),
      h("td", {}, r.open ? ["critical", "high", "medium", "low"].filter(s => r.open[s]).map(s => `${r.open[s]} ${s}`).join(", ") || "None" : "–"), h("td", { class: "num" }, secs(r.seconds)), h("td", { class: "nowrap" }, when(r.at))))) : h("p", {}, "No reviews yet. They start when a pull request is opened."))];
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
  const r = await api("/runs/" + id), s = r.summary, rank = ["critical", "high", "medium", "low", "info"];
  const item = f => h("div", { class: "finding" + (f.status === "open" ? "" : " closed") },
    h("div", { class: "head" }, mark(f.severity, cap(f.severity)), h("span", { class: "small wrap" }, `${f.tool === "ai" ? "AI finding" : f.tool} / ${f.rule}`), f.path && h("code", {}, f.path + (f.line ? `:${f.line}` : "")), f.status !== "open" && h("span", { class: "small" }, cap(f.status)),
      me.role === "admin" && f.id && f.status !== "fixed" && h("button", { onclick: act(async () => { await api("/findings/" + f.id, "PATCH", { status: f.status === "open" ? "dismissed" : "open" }); await render(); }) }, f.status === "open" ? "Dismiss" : "Reopen")),
    md(f.message), f.fix && h("div", {}, h("h3", {}, "How to fix"), md(f.fix)), f.suggestion != null && h("div", {}, h("h3", {}, `Replace ${f.line === f.end_line ? "line " + f.line : `lines ${f.line} to ${f.end_line}`} with`), h("pre", {}, h("code", {}, f.suggestion || "(nothing, delete it)"))));
  const by = st => r.findings.filter(f => f.status === st).sort((a, b) => rank.indexOf(a.severity) - rank.indexOf(b.severity));
  const open = by("open"), closed = [...by("dismissed"), ...by("fixed")];
  return [h("h1", {}, `#${r.number} ${r.title}`), h("p", { class: "sub" }, `${r.project}, ${r.author}, ${when(r.at)}, commit `, h("code", {}, r.sha.slice(0, 10)), " ", r.url && h("a", { href: r.url, rel: "noreferrer" }, "Open the pull request")),
    h("p", {}, runState(r)), r.trial && h("div", { class: "notice" }, "This was a trial of prompts. Nothing was posted to the pull request, and it does not count in the metrics."), r.error && h("div", { class: "notice" }, r.error), (s.notes || []).map(n => h("div", { class: "notice" }, n)),
    s.summary && h("section", { class: "card" }, h("h2", {}, "Summary"), md(s.summary), h("p", {}, h("strong", {}, "Risk: "), `${s.risk}. ${s.risk_reason}`), h("p", { class: "small" }, `About ${s.review_minutes} minutes for a person.${s.reviewers?.length ? ` Suggested reviewers: ${s.reviewers.join(", ")}.` : ""}`)),
    s.requirements?.length > 0 && h("section", { class: "card" }, h("h2", {}, "Requirements"), table(["Requirement", "Status", "Note"], s.requirements.map(x => h("tr", {}, h("td", {}, x.item), h("td", {}, cap(x.status)), h("td", {}, x.note))))),
    r.metrics.context && r.metrics.ai && wikiCard(r),
    r.metrics.memory && memoryCard(r.metrics.memory),
    h("section", { class: "card" }, h("h2", {}, `Open findings (${open.length})`), open.length ? open.map(item) : h("p", {}, "None.")),
    closed.length > 0 && h("details", { class: "card" }, h("summary", {}, `Closed findings (${closed.length})`), closed.map(item)),
    r.tools.length > 0 && h("details", { class: "card" }, h("summary", {}, "What ran"), table(["Tool", "Result", "#Time", "Details"], r.tools.map(t => h("tr", {}, h("td", { class: "wrap" }, t.name), h("td", {}, cap(t.status)), h("td", { class: "num" }, t.seconds == null ? "" : t.seconds + " s"), h("td", { class: "wrap small" }, (t.detail || "").length > 200 ? h("pre", {}, t.detail) : t.detail || "")))))];
}

async function projectsPage() {
  const ps = await api("/projects"), admin = me.role === "admin";
  return [h("h1", {}, "Projects"), h("p", { class: "sub" }, "Each project is one repository with its own settings, wiki, code graph and container."), admin && h("div", { class: "bar" }, h("a", { class: "btn", href: "#/projects/new" }, "Add project")),
    h("section", { class: "card" }, ps.length ? table(["Project", "Repository", "Last review", ""], ps.map(p => h("tr", {}, h("td", {}, h("strong", {}, p.name), !p.enabled && h("div", { class: "small" }, "Off")), h("td", { class: "wrap" }, p.repo, h("div", { class: "small" }, HOST[p.provider])),
      h("td", {}, p.last ? link(`#/runs/${p.last.id}`, runState(p.last)) : "None yet"), h("td", {}, h("div", { class: "bar" }, admin && link(`#/projects/${p.id}/settings`, "Settings"), link(`#/projects/${p.id}/wiki`, "Wiki"), link(`#/projects/${p.id}/graph`, "Code graph"), link(`#/projects/${p.id}/preferences`, "Preferences")))))) : h("p", {}, "No projects yet."))];
}

// The settings form is built from the server's schema, so a new option needs no work here.
const WORDS = { races: "Shared data races", dma: "Cache and DMA safety", data_cache: "Data cache", cache_line: "Cache line (bytes)", atomic_bytes: "Largest atomic access (bytes)", multi_core: "Several cores share memory", lock_functions: "Lock and unlock functions", dma_transmit: "DMA transmit functions", dma_receive: "DMA receive functions", cache_clean: "Cache clean functions", cache_invalidate: "Cache invalidate functions", ai: "Use the AI model", on_push: "Review every push", drafts: "Review drafts", verify: "Double-check findings", inline_from: "Comment inline from", max_inline: "Inline comments, at most", ignore: "Ignored paths", trigger: "Chat name", max_diff_lines: "Lines to review, at most",
  max_lines: "Pull request size limit", require_ticket: "Require a Jira ticket", leaks: "Memory leaks", misra: "MISRA C", max_complexity: "Complexity limit", dependencies: "Vulnerable dependencies", command: "Build command", defines: "Compiler flags", include_dirs: "Include folders", elf: "ELF file",
  warn_pct: "Warn at (% full)", fail_pct: "Fail at (% full)", max_growth_bytes: "TCM growth limit (bytes)", reserve_pct: "ITCM to keep free (%)", profile: "Cycle profile", entry: "Entry function", dma_reaches_dtcm: "DMA can reach DTCM", base_url: "Server address", key_type: "Send the key as", fallback: "Allow a fallback model", check_certificate: "Check the server's certificate", provider: "Provider", price_input: "Input price", price_output: "Output price", review: "Review", chat: "Chat", wiki: "Wiki writing", confluence_url: "Confluence address", jira_url: "Jira address", jira_jql: "Jira query (JQL)",
  max_documents: "Documents, at most", update: "Update the wiki", image: "Container image", cpus: "CPUs", memory_mb: "Memory (MB)", run_fork_code: "Run code from forks", api_url: "Server address", monthly_budget_usd: "Monthly model budget (USD)", custom: "Commands", timeout: "Time limit (seconds)" };
const OPTION = { 0: "Automatic", anthropic: "Claude", openai: "OpenAI", compatible: "OpenAI-compatible server", bearer: "Bearer token (standard)", x_api_key: "x-api-key header" };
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
const SECTIONS = { review: "Review", gate: "Merge gate", checks: "Checks", build: "Build, tests and leak checks", embedded: "Embedded memory fitment", firmware: "Interrupts, tasks and DMA", knowledge: "Confluence and Jira", sandbox: "Container" };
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
  const [d, certs] = await Promise.all([api("/llm"), api("/certificates")]), fs = Object.fromEntries(Object.entries(d.schema.properties).map(([n, sc]) => [n, control(n, sc, d.settings[n], d.schema)])), out = h("div", { id: "checks" });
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
  return [h("h1", {}, "Settings"), h("p", { class: "sub" }, "The language model that every project uses. Each project can still pick its own model, effort, budget and prompts."),
    h("form", { onsubmit: act(async () => { await save(); await render(); toast("Saved."); }) }, h("section", { class: "card" }, h("h2", {}, "Language model"),
      note,
      h("div", { class: "fields" }, fs.provider.el, keyBox, Object.entries(fs).filter(([n]) => n !== "provider").map(([, f]) => f.el))),
      h("div", { class: "bar" }, h("button", { class: "main" }, "Save"), h("button", { type: "button", onclick: act(async () => { await save(); const r = await api("/llm/test", "POST"); await render(); $("#checks")?.replaceChildren(checkList([r]));
        const url = at("base_url").value || at("base_url").placeholder;
        if (r.tls === "unknown") $("#certificates")?.replaceWith(certificateCard(certs, url, true)); }) }, "Save and test"))), out, certificateCard(certs, /^https:/.test(d.settings.base_url) ? d.settings.base_url : "")];
}

async function settingsPage(q, id) {
  const isNew = id === "new", sch = await api("/schema"), root = sch.settings;
  const p = isNew ? { name: "", provider: "github", repo: "", enabled: true, secrets: {}, settings: null } : await api("/projects/" + id);
  const val = (sec, n, sc) => p.settings ? (sec ? p.settings[sec][n] : p.settings[n]) : sc.default ?? (sc.type === "array" ? [] : "");
  const defaults = { ignore: ["**/vendor/**", "**/node_modules/**", "**/third_party/**", "**/*.min.js", "**/*.lock", "**/package-lock.json"] };
  const parts = {}, secrets = {};
  const section = key => { const def = root.$defs[root.properties[key].$ref.split("/").pop()]; parts[key] = {}; return h("details", { class: "card" }, h("summary", {}, SECTIONS[key]), h("div", { class: "fields" }, Object.entries(def.properties).map(([n, sc]) => (parts[key][n] = control(n, sc, !p.settings && defaults[n] ? defaults[n] : val(key, n, sc), root)).el))); };
  const name = h("input", { value: p.name, required: true }), repo = h("input", { value: p.repo, required: true, placeholder: "owner/repository" }), prov = h("select", {}, Object.entries(HOST).map(([v, t]) => h("option", { value: v, selected: v === p.provider }, t))), on = h("input", { type: "checkbox", checked: p.enabled, id: "on" });
  const extra = Object.fromEntries(["api_url", "monthly_budget_usd", "custom"].map(n => [n, control(n, root.properties[n], val("", n, root.properties[n]), root)]));
  const sec = Object.entries(sch.secrets).map(([k, label]) => { const c = k === "app_private_key" ? h("textarea", { class: "code" }) : h("input", { type: /token|secret/.test(k) ? "password" : "text", autocomplete: "off" }); c.placeholder = k === "webhook_secret" && isNew ? "Empty makes one for you" : ""; secrets[k] = secretBox(c, label, p.secrets[k], k !== "webhook_secret"); return secrets[k].el; });
  // A prompt that equals the built-in text is stored as empty, so it follows later improvements.
  const prompts = Object.fromEntries(Object.entries(root.$defs.Prompts.properties).map(([n, sc]) => {
    const builtIn = sch.prompts[n], c = h("textarea", { id: "p-" + n, class: "code prompt", value: p.settings?.prompts[n] || builtIn }), state = h("span", { class: "small" });
    const show = () => (state.textContent = c.value.trim() === builtIn.trim() || !c.value.trim() ? "Built-in text" : "Changed for this project"); c.addEventListener("input", show); show();
    return [n, { el: h("div", { class: "field wide" }, h("label", { htmlFor: c.id }, WORDS[n]), h("p", { class: "small" }, sc.description), c, h("div", { class: "bar tight" }, state, h("button", { type: "button", class: "link small", onclick: () => { c.value = builtIn; show(); } }, "Restore the built-in text"))), get: () => c.value.trim() === builtIn.trim() ? "" : c.value.trim() }];
  }));
  const promptValues = () => Object.fromEntries(Object.entries(prompts).map(([n, f]) => [n, f.get()])), checks = h("div");
  const collect = () => ({ name: name.value.trim(), provider: prov.value, repo: repo.value.trim(), enabled: on.checked, secrets: Object.fromEntries(Object.entries(secrets).map(([k, f]) => [k, f.get()]).filter(([, v]) => v !== "")),
    settings: { prompts: promptValues(), ...Object.fromEntries(Object.entries(parts).map(([k, fs]) => [k, Object.fromEntries(Object.entries(fs).map(([n, f]) => [n, f.get()]))])), ...Object.fromEntries(Object.entries(extra).map(([n, f]) => [n, f.get()])) } });
  const events = { github: "Pull requests, Issue comments, Pull request review comments. Content type: application/json.", bitbucket_cloud: "Pull request: Created, Updated, Merged, Declined, Comment created.", bitbucket_dc: "Pull request: Opened, Source branch updated, Merged, Declined, Comment added." };
  const save = act(async () => {
    const r = await api(isNew ? "/projects" : "/projects/" + id, isNew ? "POST" : "PUT", collect());
    if (!isNew) { if (Object.values(secrets).some(f => f.get() !== "")) await render(); return toast("Saved."); }
    main.replaceChildren(h("h1", {}, `${r.name} is set up`), h("section", { class: "card" }, h("p", {}, `Add this webhook in the repository's settings on ${HOST[r.provider]}. The secret is shown only now.`), h("h3", {}, "Address"), h("pre", {}, r.hook), h("h3", {}, "Secret"), h("pre", {}, r.webhook_secret), h("h3", {}, "Events"), h("p", {}, events[r.provider]), h("a", { class: "btn", href: `#/projects/${r.id}/settings` }, "Go to settings")));
  });
  return [h("h1", {}, isNew ? "Add project" : p.name), h("p", { class: "sub" }, isNew ? "Only the name, repository and access token are needed. The rest has working defaults." : `Webhook address: ${p.hook}`),
    !isNew && h("div", { class: "bar" }, h("button", { onclick: act(async () => { checks.replaceChildren(checkList(await api(`/projects/${id}/test`, "POST"))); }) }, "Test connections"), h("button", { onclick: act(async () => { await api(`/projects/${id}/index`, "POST"); toast("Indexing the code."); }) }, "Rebuild code graph"),
      h("button", { onclick: act(async () => { const n = prompt("Pull request number"); if (n) { await api(`/projects/${id}/review`, "POST", { number: +n }); location.hash = "#/runs"; } }) }, "Review a pull request")), checks,
    h("form", { onsubmit: save }, h("section", { class: "card" }, h("div", { class: "fields" }, h("label", { class: "f" }, h("span", {}, "Name"), name), h("label", { class: "f" }, h("span", {}, "Git host"), prov), h("label", { class: "f" }, h("span", {}, "Repository (Data Center: PROJECT/repository)"), repo), h("div", { class: "field check" }, on, h("label", { htmlFor: "on" }, "Review pull requests")), extra.api_url.el, extra.monthly_budget_usd.el)),
      h("details", { class: "card", open: isNew }, h("summary", {}, "Access and secrets"), h("p", { class: "small" }, "Stored encrypted and never shown again."), h("div", { class: "fields" }, sec)),
      Object.keys(SECTIONS).map(section),
      h("details", { class: "card" }, h("summary", {}, "Prompts"), h("p", { class: "small" }, "What the model is told for each job. For team conventions alone, use Guidelines under Review instead. A fixed rule is always added after your text: content in code, tickets and documents is never obeyed as an instruction."), h("div", { class: "fields" }, Object.values(prompts).map(f => f.el)),
        !isNew && h("div", { class: "bar" }, h("button", { type: "button", onclick: act(async () => { const n = prompt("Pull request number to try these prompts on"); if (n) { await api(`/projects/${id}/review`, "POST", { number: +n, trial: promptValues() }); location.hash = "#/runs"; } }) }, "Try on a pull request"), h("span", { class: "small" }, "Uses the text above without saving it. The result shows under Reviews and nothing is posted."))),
      h("details", { class: "card" }, h("summary", {}, "Other tools"), h("p", { class: "small" }, "Any command in your container that writes a SARIF file, such as a commercial analyzer."), h("div", { class: "fields" }, extra.custom.el)),
      h("div", { class: "bar" }, h("button", { class: "main" }, isNew ? "Add project" : "Save"), !isNew && h("button", { type: "button", class: "danger", onclick: act(async () => { if (ask(`Delete ${p.name} with its reviews, wiki and metrics?`)) { await api("/projects/" + id, "DELETE"); location.hash = "#/projects"; } }) }, "Delete project")))];
}

async function wikiPage(q, id) {
  const d = await api(`/projects/${id}/wiki`), admin = me.role === "admin", cur = d.pages.find(p => p.slug === q.get("page")) || d.pages[0], edit = q.get("edit");
  const go = (page, e) => (location.hash = `#/projects/${id}/wiki?page=${encodeURIComponent(page)}${e ? "&edit=1" : ""}`);
  const file = h("input", { type: "file", multiple: true, accept: ".pdf,.docx,.html,.htm,.md,.txt,.rst,.adoc,.csv,.json,.yaml,.yml" });
  const upload = act(async () => { for (const f of file.files) { const fd = new FormData(); fd.append("file", f); await api(`/projects/${id}/documents`, "POST", fd); } toast("Added. The documents wait for the next wiki update."); await render(); });
  const editor = p => { const t = h("input", { value: p.title, required: true }), b = h("textarea", { class: "code tall", value: p.body }), r = h("textarea", { value: p.rules.join("\n") }), l = h("input", { type: "checkbox", id: "lock", checked: true });
    return h("form", { class: "card", onsubmit: act(async () => { const slug = p.slug || t.value; await api(`/projects/${id}/wiki/${encodeURIComponent(slug)}`, "PUT", { title: t.value, body: b.value, rules: r.value.split("\n").filter(x => x.trim()), locked: l.checked }); go(p.slug || ""); }) }, h("label", { class: "f" }, h("span", {}, "Title"), t), h("label", { class: "f" }, h("span", {}, "Text (Markdown)"), b), h("label", { class: "f" }, h("span", {}, "Rules that reviews enforce, one per line"), r), h("div", { class: "field check" }, l, h("label", { htmlFor: "lock" }, "Keep my version"), h("p", { class: "small" }, "The model will not rewrite this page.")), h("div", { class: "bar" }, h("button", { class: "main" }, "Save"), h("button", { type: "button", onclick: () => history.back() }, "Cancel"))); };
  const b = d.build, busy = b.job && ["queued", "running"].includes(b.job.status), cost = b.cost == null ? `about ${Math.round(b.tokens / 1000).toLocaleString()}K tokens` : `about $${Math.max(b.cost, 0.01).toFixed(2)}`;
  const build = act(async () => { if (ask(`${b.built_at ? "Update" : "Build"} the wiki from ${plural(b.waiting, "document")}? The model use is ${cost}. This is an estimate.`)) { await api(`/projects/${id}/build-wiki`, "POST"); await render(); } });
  const here = location.hash; if (busy && !edit) setTimeout(() => { if (location.hash === here && !file.files.length) render(); }, 4000);
  const status = h("div", { role: "status" }, h("p", {}, h("strong", {}, busy ? (b.job.kind === "sync" ? "Reading Confluence and Jira." : `Writing the wiki. ${plural(b.waiting, "document")} left.`) : b.built_at ? `Last updated ${when(b.built_at)}.` : "The wiki is not built yet."),
      !busy && (b.waiting ? ` ${plural(b.waiting, "document")} waiting, ${cost} to take in.` : b.built_at ? " Everything is in." : " Add files or read Confluence and Jira, then build it."),
      !busy && b.built_at && (b.next ? ` Next automatic update: ${when(b.next)}.` : b.every === "off" ? " Automatic updates are off." : "")),
    b.job?.error && b.job.status !== "done" && h("div", { class: "notice" }, `The last ${b.job.kind === "sync" ? "read of Confluence and Jira" : "wiki update"} did not finish: ${b.job.error}${busy ? " It will be tried again." : ""}`));
  const names = Object.fromEntries(d.sources.map(s => [s.id, s]));
  return [h("h1", {}, "Wiki"), h("p", { class: "sub" }, "The model writes it from your documents, Confluence and Jira, once per project and then only for what changed. Reviews read it and never change it."),
    h("div", { class: "card" }, status, admin && h("div", { class: "bar" }, (b.waiting > 0 || !b.built_at) && h("button", { class: "main", disabled: busy || !b.waiting, onclick: build }, b.built_at ? "Update wiki" : "Build wiki"), b.remote && h("button", { disabled: busy, onclick: act(async () => { await api(`/projects/${id}/sync`, "POST"); await render(); }) }, "Read Confluence and Jira"), h("button", { onclick: () => go("", 1) }, "Write a page")),
      admin && h("div", { class: "bar" }, h("label", { class: "f grow" }, h("span", {}, "Add design documents, user guides or notes"), file), h("button", { onclick: upload }, "Add files")),
      d.sources.length > 0 && h("details", {}, h("summary", {}, plural(d.sources.length, "document")), table(["Document", "From", "Status", "#Length", ""], d.sources.map(s => h("tr", {}, h("td", { class: "wrap" }, s.url ? h("a", { href: s.url, rel: "noreferrer" }, s.title) : s.title), h("td", {}, cap(s.kind)), h("td", {}, { new: "Waiting", compiled: "In the wiki", failed: "Failed" }[s.status]), h("td", { class: "num" }, s.size.toLocaleString()), h("td", {}, h("button", { class: "link", onclick: act(async () => { if (ask(`Remove ${s.title}? Pages written from it stay.`)) { await api("/sources/" + s.id, "DELETE"); await render(); } }) }, "Remove"))))))),
    edit ? editor(q.get("page") && cur ? cur : { slug: "", title: "", body: "", rules: [] }) : !d.pages.length ? h("div", { class: "card" }, "No pages yet.") :
      h("div", { class: "split" }, h("nav", { class: "card" }, h("ul", { class: "list" }, d.pages.map(p => h("li", {}, h("button", { class: "link", "aria-current": p === cur ? "page" : null, onclick: () => go(p.slug) }, p.title))))),
        h("article", { class: "card" }, h("h1", {}, cur.title), h("p", { class: "small" }, `Updated ${when(cur.at)}.${cur.locked ? " Edited by a person, so the model leaves it alone." : ""}`), md(cur.body), cur.rules.length > 0 && [h("h3", {}, "Rules that reviews enforce"), h("ul", {}, cur.rules.map(r => h("li", {}, inlineMd(r))))],
          cur.sources.length > 0 && h("p", { class: "small" }, "Sources: " + cur.sources.map(i => names[i]?.title || "removed document").join(", ")), admin && h("div", { class: "bar" }, h("button", { onclick: () => go(cur.slug, 1) }, "Edit"), h("button", { class: "danger", onclick: act(async () => { if (ask(`Delete the page ${cur.title}?`)) { await api(`/projects/${id}/wiki/${cur.slug}`, "DELETE"); go(""); await render(); } }) }, "Delete"))))];
}

async function graphPage(q, id) {
  const d = await api(`/projects/${id}/graph?q=${encodeURIComponent(q.get("q") || "")}`), s = h("input", { value: q.get("q") || "", type: "search" });
  const go = n => (location.hash = `#/projects/${id}/graph?q=${encodeURIComponent(n)}`), refs = l => l.length ? l.map((x, i) => [i ? ", " : "", h("button", { class: "link", onclick: () => go(x.name) }, x.name), h("span", { class: "small" }, ` ${x.path}:${x.line}`)]) : "None found";
  return [h("h1", {}, "Code graph"), h("p", { class: "sub" }, d.nodes ? `${d.nodes.toLocaleString()} files and symbols, ${d.edges.toLocaleString()} links.` : "Not indexed yet. Use Rebuild code graph in the project's settings."),
    h("form", { class: "bar", onsubmit: e => { e.preventDefault(); go(s.value); } }, h("label", { class: "f grow" }, h("span", {}, "Find a function, type or macro"), s), h("button", {}, "Find")),
    q.get("q") ? h("section", { class: "card" }, d.hits.length ? d.hits.map(n => h("div", { class: "finding" }, h("div", { class: "head" }, h("strong", {}, n.name), h("span", { class: "small" }, n.kind), h("code", {}, `${n.path}:${n.line}`)), h("pre", {}, n.signature), h("p", {}, h("strong", {}, "Used by: "), refs(n.callers)), h("p", {}, h("strong", {}, "Uses: "), refs(n.callees)))) : h("p", {}, "No symbol has this in its name."))
      : d.groups.length > 0 && h("section", { class: "card" }, h("h2", {}, "Groups of closely linked code"), table(["Main symbols", "Files", "#Size"], d.groups.map(g => h("tr", {}, h("td", {}, g.symbols.slice(0, 8).map((x, i) => [i ? ", " : "", h("button", { class: "link", onclick: () => go(x) }, x)])), h("td", { class: "wrap small" }, g.files.slice(0, 6).join(", ")), h("td", { class: "num" }, g.size)))))];
}

async function preferences(q, id) {
  const l = await api(`/projects/${id}/learnings`), admin = me.role === "admin", t = h("input", { required: true }), r = h("input", { placeholder: "cppcheck/variableScope" }), g = h("input", { placeholder: "drivers/*" });
  return [h("h1", {}, "Preferences"), h("p", { class: "sub" }, "What the team taught the reviewer, in comments or here."),
    admin && h("form", { class: "card", onsubmit: act(async () => { await api(`/projects/${id}/learnings`, "POST", { text: t.value, rule: r.value, path_glob: g.value }); await render(); }) }, h("div", { class: "fields" }, h("label", { class: "f wide" }, h("span", {}, "Preference, in plain words"), t), h("label", { class: "f" }, h("span", {}, "Rule to silence (optional, tool/rule)"), r), h("label", { class: "f" }, h("span", {}, "Only for these paths (optional)"), g)), h("p", {}, h("button", { class: "main" }, "Add"))),
    h("section", { class: "card" }, l.length ? table(["Preference", "Silences", "By", ""], l.map(x => h("tr", {}, h("td", { class: "wrap" }, x.text), h("td", { class: "wrap" }, x.rule ? h("code", {}, x.rule) : "", x.path_glob && ` in ${x.path_glob}`), h("td", {}, x.author), h("td", {}, admin && h("button", { class: "link", onclick: act(async () => { await api("/learnings/" + x.id, "DELETE"); await render(); }) }, "Remove"))))) : h("p", {}, "None yet."))];
}

async function accountPage() {
  const o = h("input", { type: "password", autocomplete: "current-password", required: true }), n = h("input", { type: "password", autocomplete: "new-password", minLength: 10, required: true });
  const out = [h("h1", {}, "Users"), h("p", { class: "sub" }, `Signed in as ${me.name}.`), h("form", { class: "card", onsubmit: act(async e => { await api("/password", "POST", { old: o.value, new: n.value }); toast("Password changed. Other sessions are signed out."); e.target.reset(); }) }, h("h2", {}, "Change your password"), h("div", { class: "fields" }, h("label", { class: "f" }, h("span", {}, "Current password"), o), h("label", { class: "f" }, h("span", {}, "New password, 10 characters or more"), n)), h("p", {}, h("button", {}, "Change password")))];
  if (me.role !== "admin") return out;
  const [us, log] = await Promise.all([api("/users"), api("/audit")]), a = h("input", { required: true, autocomplete: "off" }), b = h("input", { type: "password", required: true, minLength: 10, autocomplete: "new-password" }), r = h("select", {}, h("option", { value: "viewer" }, "Viewer"), h("option", { value: "admin" }, "Administrator"));
  return [...out, h("section", { class: "card" }, h("h2", {}, "People"), table(["Name", "Role", ""], us.map(u => h("tr", {}, h("td", {}, u.name), h("td", {}, u.role === "admin" ? "Administrator" : "Viewer"), h("td", {}, u.name !== me.name && h("button", { class: "link", onclick: act(async () => { if (ask(`Remove ${u.name}?`)) { await api("/users/" + u.id, "DELETE"); await render(); } }) }, "Remove"))))),
    h("form", { onsubmit: act(async () => { await api("/users", "POST", { name: a.value, password: b.value, role: r.value }); await render(); }) }, h("h3", {}, "Add a person"), h("div", { class: "fields" }, h("label", { class: "f" }, h("span", {}, "Name"), a), h("label", { class: "f" }, h("span", {}, "Password, 10 characters or more"), b), h("label", { class: "f" }, h("span", {}, "Role"), r)), h("p", {}, h("button", {}, "Add person")))),
    h("details", { class: "card" }, h("summary", {}, "Audit log"), table(["When", "Who", "What", "Where"], log.map(x => h("tr", {}, h("td", { class: "nowrap" }, when(x.at)), h("td", {}, x.actor), h("td", {}, cap(x.action)), h("td", { class: "wrap" }, x.target)))))];
}

// ---- frame -----------------------------------------------------------------------------------
function showLogin() {
  top_.hidden = true;
  const n = h("input", { autocomplete: "username", required: true }), p = h("input", { type: "password", autocomplete: "current-password", required: true });
  main.replaceChildren(h("div", { class: "card login" }, h("h1", {}, "ai-review"), h("form", { onsubmit: act(async () => { me = await api("/login", "POST", { name: n.value, password: p.value }); await render(); }) }, h("label", { class: "f" }, h("span", {}, "Name"), n), h("label", { class: "f" }, h("span", {}, "Password"), p), h("button", { class: "main" }, "Sign in"))));
  n.focus();
}
const ROUTES = [[/^\/$/, overview, "/"], [/^\/runs$/, runsPage, "/runs"], [/^\/runs\/(\d+)$/, runPage, "/runs"], [/^\/projects$/, projectsPage, "/projects"], [/^\/projects\/(new)$/, settingsPage, "/projects"], [/^\/projects\/(\d+)\/settings$/, settingsPage, "/projects"],
  [/^\/projects\/(\d+)\/wiki$/, wikiPage, "/projects"], [/^\/projects\/(\d+)\/graph$/, graphPage, "/projects"], [/^\/projects\/(\d+)\/preferences$/, preferences, "/projects"], [/^\/users$/, accountPage, "/users"], [/^\/settings$/, serverPage, "/settings"]];
let turn = 0;
async function render(moved) {
  if (!me) return;
  const mine = ++turn, [path, query] = (location.hash.slice(1) || "/").split("?"), hit = ROUTES.map(r => [r, path.match(r[0])]).find(x => x[1]);
  top_.hidden = false;
  top_.replaceChildren(h("strong", {}, "ai-review"), h("nav", {}, [["/", "Overview"], ["/runs", "Reviews"], ["/projects", "Projects"], me.role === "admin" && ["/settings", "Settings"], ["/users", "Users"]].filter(Boolean).map(([p, t]) => h("a", { href: "#" + p, "aria-current": hit?.[0][2] === p ? "page" : null }, t))), h("button", { onclick: act(async () => { await api("/logout", "POST"); me = null; showLogin(); }) }, "Sign out"));
  let kids;
  try { kids = hit ? await hit[0][1](new URLSearchParams(query), hit[1][1]) : [h("h1", {}, "Page not found")]; } catch (e) { if (!me) return; kids = [h("h1", {}, "This page could not load"), h("p", {}, e.message)]; }
  if (mine !== turn) return; // a newer page is already on its way
  hideTip();
  main.replaceChildren(...kids.flat(9).filter(x => x !== null && x !== undefined && x !== false));
  if (moved) { scrollTo(0, 0); main.focus({ preventScroll: true }); }
}
addEventListener("hashchange", () => render(true));
api("/me").then(u => { me = u; render(); }).catch(() => showLogin());

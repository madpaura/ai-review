// The parts every page is made of. Everything is built from DOM nodes, so data is never parsed as HTML.
export const $ = s => document.querySelector(s);
const fit = kids => kids.flat(9).filter(x => x !== null && x !== undefined && x !== false && x !== "");
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k in el && !["list", "form"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...fit(kids));
  return el;
}
export const S = (tag, a = {}, ...kids) => {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(a)) k.startsWith("on") ? el.addEventListener(k.slice(2), v) : el.setAttribute(k, v);
  el.append(...fit(kids)); return el;
};

// ---- icons, drawn on a 16 by 16 grid -----------------------------------------------------------
const ICONS = {
  home: "M2.5 7L8 2.5 13.5 7v6a.5.5 0 0 1-.5.5h-3.2V9.8H6.2v3.7H3a.5.5 0 0 1-.5-.5z", reviews: "M4 5.8a1.8 1.8 0 1 0 0-3.6 1.8 1.8 0 0 0 0 3.6zM4 5.8v8M12 10.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6zM12 10.2V6.5A2.5 2.5 0 0 0 9.5 4H7.8M9.3 2.3L7.6 4l1.7 1.7",
  activity: "M1.8 8.3h2.7l2-5.3 3 10 2-4.7h2.7", projects: "M2.5 4.2l5.5-2 5.5 2v7.6l-5.5 2-5.5-2zM2.5 4.2L8 6.3l5.5-2.1M8 6.3v7.5", wiki: "M8 4C6.5 2.8 4.5 2.5 2.2 2.7v9.7c2.3-.2 4.3.1 5.8 1.3 1.5-1.2 3.5-1.5 5.8-1.3V2.7C11.5 2.5 9.5 2.8 8 4zM8 4v9.7",
  graph: "M8 5.3a1.7 1.7 0 1 0 0-3.4 1.7 1.7 0 0 0 0 3.4zM3.6 14a1.7 1.7 0 1 0 0-3.4 1.7 1.7 0 0 0 0 3.4zM12.4 14a1.7 1.7 0 1 0 0-3.4 1.7 1.7 0 0 0 0 3.4zM7.2 5.2l-2.8 5.5M8.8 5.2l2.8 5.5M5.3 12.3h5.4", preferences: "M5.8 7.2L8 2.3c1.2 0 1.9.8 1.9 1.8v2.2h2.7c.9 0 1.5.8 1.3 1.7l-.9 4.2c-.2.7-.7 1.1-1.4 1.1H5.8zM5.8 7.2H2.5v6.1h3.3",
  settings: "M2 4.5h6.5M12.5 4.5H14M2 11.5h1.5M7.5 11.5H14M10.5 6.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM5.5 13.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4z", search: "M7 11.7a4.7 4.7 0 1 0 0-9.4 4.7 4.7 0 0 0 0 9.4zM10.5 10.5l3.3 3.3", plus: "M8 3v10M3 8h10", chevron: "M6 3.8L10.2 8 6 12.2", down: "M3.8 6L8 10.2 12.2 6", close: "M4 4l8 8M12 4l-8 8", check: "M3.5 8.5l3 3 6-7", copy: "M5.5 5.5v-3h8v8h-3M2.5 5.5h8v8h-8z",
  out: "M6.5 3H3v10h10V9.5M9.5 2.5h4v4M13.2 2.8L7.5 8.5", trash: "M2.5 4.3h11M6 4.3V2.5h4v1.8M4 4.3l.6 9.2h6.8l.6-9.2M6.7 7v4M9.3 7v4", edit: "M10.7 2.8l2.5 2.5-7.7 7.7H3v-2.5zM9 4.5L11.5 7", user: "M8 7.8a2.7 2.7 0 1 0 0-5.4 2.7 2.7 0 0 0 0 5.4zM2.8 13.7c.5-2.6 2.6-4 5.2-4s4.7 1.4 5.2 4", users: "M6 7.5a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.6zM1.5 13c.4-2.3 2.2-3.5 4.5-3.5s4.1 1.2 4.5 3.5M10.5 3.2a2.2 2.2 0 0 1 0 4M12 9.8c1.4.5 2.3 1.6 2.5 3.2",
  sun: "M8 10.8a2.8 2.8 0 1 0 0-5.6 2.8 2.8 0 0 0 0 5.6zM8 1.5v1.3M8 13.2v1.3M1.5 8h1.3M13.2 8h1.3M3.4 3.4l.9.9M11.7 11.7l.9.9M12.6 3.4l-.9.9M4.3 11.7l-.9.9", moon: "M13.3 9.6A5.7 5.7 0 0 1 6.4 2.7a5.7 5.7 0 1 0 6.9 6.9z", screen: "M2 3h12v8H2zM5.5 13.5h5M8 11v2.5", signout: "M6.5 2.5H3v11h3.5M10 5l3 3-3 3M13 8H6.5", menu: "M2.5 4.5h11M2.5 8h11M2.5 11.5h11",
  branch: "M4.5 5.5a1.7 1.7 0 1 0 0-3.4 1.7 1.7 0 0 0 0 3.4zM4.5 13.9a1.7 1.7 0 1 0 0-3.4 1.7 1.7 0 0 0 0 3.4zM11.5 6.3a1.7 1.7 0 1 0 0-3.4 1.7 1.7 0 0 0 0 3.4zM4.5 5.5v5M11.5 6.3c0 2.2-3 2.2-7 3", clock: "M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12zM8 4.8V8l2.2 1.5", file: "M3.5 2h5.7L12.5 5.3V14h-9zM9 2v3.5h3.5", folder: "M2 3.5h4l1.5 1.7H14v7.3H2z", link: "M6.5 9.5l3-3M7.2 4.8l1.5-1.5a2.7 2.7 0 0 1 4 4l-1.5 1.5M8.8 11.2l-1.5 1.5a2.7 2.7 0 0 1-4-4l1.5-1.5",
  shield: "M8 1.8l5 1.9v4c0 3.2-2.1 5.3-5 6.5-2.9-1.2-5-3.3-5-6.5v-4z", chip: "M4.5 4.5h7v7h-7zM6.5 2v2.5M9.5 2v2.5M6.5 11.5V14M9.5 11.5V14M2 6.5h2.5M2 9.5h2.5M11.5 6.5H14M11.5 9.5H14", spark: "M8 2l1.5 4.5L14 8l-4.5 1.5L8 14l-1.5-4.5L2 8l4.5-1.5z", box: "M2.5 4.5h11v9h-11zM1.8 2.3h12.4v2.2H1.8zM6.5 7.5h3", chat: "M2.5 3h11v8H7l-3 2.5V11H2.5z", gate: "M2.5 14V3.5M13.5 14V3.5M2.5 5.5h11M2.5 9.5h11", hammer: "M8.5 6L3 11.5 4.5 13 10 7.5M7 3.5l5.5 5.5L14 7.5 9.5 3z", image: "M2 3h12v10H2zM2 11l3.5-3.5L8.5 10.5l2-2L14 12M10.5 6.5h.01", key: "M5 13a2.7 2.7 0 1 0 0-5.4A2.7 2.7 0 0 0 5 13zM7 8.5l6-6M10.5 5l2 2", play: "M4.5 2.8l8.5 5.2-8.5 5.2z", pause: "M5.5 3v10M10.5 3v10", retry: "M13 8a5 5 0 1 1-1.6-3.7M13 2.5v3h-3", webhook: "M8 6.5L5.5 11M6 5a2 2 0 1 1 3.8.8M9 6l2.3 4.3M12 10a2 2 0 1 1-1.5 3M4 10a2 2 0 1 0 2 2.3h4.5", filter: "M2 4h12M4.5 8h7M6.5 12h3", warn: "M8 2.3l6.2 11H1.8zM8 6.5v3.3M8 11.6v.1", info: "M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12zM8 7.3V11M8 5v.1", keyboard: "M1.5 4h13v8h-13zM4 6.5h.01M6.7 6.5h.01M9.4 6.5h.01M12 6.5h.01M5 9.5h6",
};
export const icon = (name, cls = "") => S("svg", { viewBox: "0 0 16 16", class: "icon " + cls, "aria-hidden": "true" }, S("path", { d: ICONS[name] || ICONS.box }));

// Severity as signal bars, results as filled circles. The word always stands beside the drawing.
const BARS = { high: 3, medium: 2, low: 1, info: 0 };
function sign(cls) {
  const svg = S("svg", { viewBox: "0 0 16 16", class: "sign " + (cls || "none"), "aria-hidden": "true" });
  if (cls === "critical") svg.append(S("rect", { x: 1.5, y: 1.5, width: 13, height: 13, rx: 3 }), S("path", { d: "M8 4.5v4.2M8 11.3v.1", class: "cut" }));
  else if (cls in BARS) [[2, 9, 5], [6.5, 6, 8], [11, 3, 11]].forEach(([x, y, t], i) => svg.append(S("rect", { x, y, width: 3, height: t, rx: 1, class: i < BARS[cls] ? "" : "off" })));
  else if (cls === "pass") svg.append(S("circle", { cx: 8, cy: 8, r: 6.5 }), S("path", { d: "M5.2 8.3l2 2 3.7-4.3", class: "cut" }));
  else if (cls === "fail" || cls === "failed") svg.append(S("circle", { cx: 8, cy: 8, r: 6.5 }), S("path", { d: "M5.9 5.9l4.2 4.2M10.1 5.9l-4.2 4.2", class: "cut" }));
  else if (cls === "running") svg.append(S("circle", { cx: 8, cy: 8, r: 5.5, class: "ring faint" }), S("path", { d: "M8 2.5A5.5 5.5 0 0 1 13.5 8", class: "ring spin" }));
  else if (cls === "warn") svg.append(S("circle", { cx: 8, cy: 8, r: 5.7, class: "ring" }), S("path", { d: "M8 5a3 3 0 0 1 0 6z" }));
  else svg.append(S("circle", { cx: 8, cy: 8, r: 5.7, class: "ring dash" }));
  return svg;
}
export const mark = (cls, text) => h("span", { class: "sev " + cls }, sign(cls), h("span", {}, text));
export const signOnly = (cls, text) => { const x = h("span", { class: "sev " + cls, role: "img", "aria-label": text, title: text }, sign(cls)); return x; };

// ---- small pieces ------------------------------------------------------------------------------
export const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
export const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
export const when = t => t ? new Date(t + "Z").toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
export const secs = n => n == null ? "–" : n < 90 ? `${Math.round(n)} s` : `${Math.round(n / 60)} min`;
export const bytes = n => Math.abs(n) >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;
export const link = (href, ...t) => h("a", { href }, ...t);
export function ago(t) {
  const s = (Date.now() - new Date(t + "Z")) / 1000;
  return h("time", { title: when(t), dateTime: t + "Z" }, s < 60 ? "now" : s < 3600 ? `${Math.floor(s / 60)}m` : s < 86400 ? `${Math.floor(s / 3600)}h` : s < 7 * 86400 ? `${Math.floor(s / 86400)}d` : new Date(t + "Z").toLocaleDateString(undefined, { day: "numeric", month: "short" }));
}
const hue = s => [...String(s)].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7) % 8;
const letters = s => { const w = String(s).split(/[\s._-]+/).filter(Boolean); return ((w[0]?.[0] || "?") + (w[1]?.[0] || "")).toUpperCase(); };
export const avatar = name => h("span", { class: `avatar c${hue(name)}`, title: name, "aria-hidden": "true" }, letters(name));
export const glyph = (name, off) => h("span", { class: `glyph c${off ? "x" : hue(name)}`, "aria-hidden": "true" }, letters(name)[0]);
export const pill = (...kids) => h("span", { class: "pill" }, kids);
export const btn = (text, { icon: i, kind = "", href, onclick, type = "button", label, disabled } = {}) => h(href ? "a" : "button", { class: `${href ? "btn " : ""}${kind}`, href, type: href ? null : type, onclick, "aria-label": label, title: label && !text ? label : null, disabled }, i && icon(i), text);
export const table = (heads, rows) => {
  const body = h("tbody", {}, rows);
  const value = (tr, i) => { const t = tr.children[i]?.dataset.sort ?? tr.children[i]?.textContent.trim() ?? "", n = parseFloat(t.replace(/[$,%\s]/g, "")); return /^[\s$+-]*[\d.,]/.test(t) && !isNaN(n) ? n : t === "–" ? -Infinity : t.toLowerCase(); };
  // Numbers sort by a click on the heading, once down and once up.
  const sort = (th, i) => { const down = th.getAttribute("aria-sort") !== "descending"; for (const x of th.parentNode.children) x.removeAttribute("aria-sort"); th.setAttribute("aria-sort", down ? "descending" : "ascending");
    body.append(...[...body.children].map(r => [value(r, i), r]).sort(([a], [b]) => (typeof a === typeof b ? (a > b) - (a < b) : typeof a === "number" ? 1 : -1) * (down ? -1 : 1)).map(x => x[1])); };
  return h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, heads.map((x, i) => { const num = x.startsWith("#"), t = x.replace("#", ""); const th = h("th", { class: num ? "num" : "", scope: "col" }, num && rows.length > 1 ? h("button", { type: "button", class: "sort", onclick: () => sort(th, i) }, t) : t); return th; }))), body));
};
// A titled part of a page. `end` holds what belongs to its right side.
export const card = (title, { note, end, cls = "" } = {}, ...kids) => h("section", { class: "card " + cls }, (title || end) && h("div", { class: "cardhead" }, h("div", {}, title && h("h2", {}, title), note && h("p", { class: "small" }, note)), end && h("div", { class: "end" }, end)), kids);
export const empty = (i, title, text, ...more) => h("div", { class: "empty" }, h("span", { class: "disc" }, icon(i)), h("h2", {}, title), text && h("p", {}, text), more.length > 0 && h("div", { class: "bar center" }, more));
export const notice = (level, ...kids) => h("div", { class: "notice " + level }, icon(level === "bad" || level === "care" ? "warn" : "info"), h("div", {}, kids));
// One choice out of a few, as joined buttons. Items are [value, text, count].
export function segments(label, items, value, change) {
  const box = h("div", { class: "segments", role: "group", "aria-label": label });
  const draw = v => box.replaceChildren(...items.map(([k, t, n]) => h("button", { type: "button", "aria-pressed": String(k === v), onclick: () => { if (k === v) return; draw(k); box.querySelector("[aria-pressed=true]").focus(); change(k); } }, t, n != null && h("span", { class: "count" }, n))));
  draw(value); return box;
}
export const searchBox = (placeholder, oninput, value = "") => h("label", { class: "searchbox" }, icon("search"), h("input", { type: "search", placeholder, "aria-label": placeholder, value, oninput }));
export const skeleton = () => h("div", { class: "skeleton", role: "status", "aria-label": "Loading" }, h("div", { class: "sk row" }, [1, 2, 3, 4].map(() => h("i"))), h("div", { class: "sk big" }), h("div", { class: "sk lines" }, [1, 2, 3, 4, 5].map(() => h("i"))));

// ---- messages and questions ----------------------------------------------------------------------
let toastTimer;
export function toast(text, bad) { const t = $("#toast"); t.replaceChildren(icon(bad ? "warn" : "check"), h("span", {}, text)); t.className = bad ? "on bad" : "on"; clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.className = ""), bad ? 7000 : 4000); }
// Run an action from a button: block double clicks and show what went wrong.
export const act = fn => async e => {
  e.preventDefault?.();
  const b = e.submitter || (e.currentTarget?.tagName === "BUTTON" ? e.currentTarget : null);
  if (b) { if (b.disabled) return; b.disabled = true; b.classList.add("busy"); }
  try { await fn(e); } catch (x) { toast(x.message, true); } finally { if (b) { b.disabled = false; b.classList.remove("busy"); } }
};
function box(kids, onclose) {
  const back = document.activeElement, d = h("dialog", { class: "box", onclose: () => { d.remove(); setTimeout(() => back?.isConnected && back.focus({ preventScroll: true })); onclose(d.returnValue); }, onclick: e => { if (e.target === d) d.close(""); } }, h("form", { method: "dialog" }, kids));
  document.body.append(d); d.showModal(); return d;
}
// A question before something is lost. The first line of the text is the question, its first word the button.
export const ask = (text, yes) => new Promise(done => {
  const [title, ...rest] = text.split("\n").filter(Boolean), word = yes || title.split(" ")[0], bad = /^(Delete|Clear|Remove|Cancel|Stop|Leave)/.test(title), cut = title.indexOf("? ");
  if (cut > 0) rest.unshift(title.slice(cut + 2));
  const go = h("button", { value: "yes", class: bad ? "main bad" : "main" }, word === "Cancel" ? "Yes, cancel it" : word);
  box([h("h2", {}, cut > 0 ? title.slice(0, cut + 1) : title), rest.map(x => h("p", {}, x)), h("div", { class: "bar end" }, h("button", { value: "" }, "Go back"), go)], v => done(v === "yes")); go.focus();
});
export const askFor = (title, label, props = {}, yes = "OK") => new Promise(done => {
  const input = h("input", { required: true, ...props }), d = box([h("h2", {}, title), h("label", { class: "f" }, h("span", {}, label), input), h("div", { class: "bar end" }, h("button", { type: "button", onclick: () => d.close("") }, "Go back"), h("button", { value: "yes", class: "main" }, yes))], v => done(v === "yes" ? input.value.trim() : null)); input.focus();
});
export async function copy(text) {
  try { await navigator.clipboard.writeText(text); } catch { const t = h("textarea", { value: text, class: "away" }); (document.querySelector("dialog[open]") || document.body).append(t); t.select(); document.execCommand("copy"); t.remove(); }
  toast("Copied.");
}

// ---- code and Markdown -----------------------------------------------------------------------------
const TOKENS = /(\/\*[\s\S]*?\*\/|\/\/[^\n]*|(?<![\w&])#(?!\s*(?:include|define|if|ifdef|ifndef|endif|else|elif|pragma|undef)\b)[^\n]*)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|\b(0x[\da-fA-F]+|\d[\d.]*[uUlLfF]*)\b|\b(if|else|for|while|do|return|break|continue|switch|case|default|struct|union|enum|typedef|static|const|volatile|extern|inline|sizeof|goto|void|int|char|float|double|long|short|unsigned|signed|bool|u?int(?:8|16|32|64)_t|size_t|def|class|import|from|as|with|try|except|finally|raise|lambda|None|True|False|not|and|or|in|is|function|let|var|new|await|async|export|null|true|false|undefined|public|private|protected|namespace|template|using|auto|nullptr|this|throw|catch)\b|\b([A-Za-z_]\w*)(?=\()/g;
export function code(text, copyable = true) {
  const out = []; let last = 0;
  for (const m of text.matchAll(TOKENS)) { out.push(text.slice(last, m.index), h("span", { class: m[1] ? "tc" : m[2] ? "ts" : m[3] ? "tn" : m[4] ? "tk" : "tf" }, m[0])); last = m.index + m[0].length; }
  out.push(text.slice(last));
  return h("div", { class: "codebox" }, h("pre", { tabIndex: 0 }, h("code", {}, out)), copyable && h("button", { type: "button", class: "ghost", "aria-label": "Copy this code", title: "Copy", onclick: () => copy(text) }, icon("copy")));
}
export function inlineMd(text) {
  const out = []; let last = 0;
  for (const m of text.matchAll(/`([^`]+)`|\*\*([^*]+)\*\*|\[\[([\w-]+)\]\]|\[([^\]]+)\]\((https?:[^)\s]+)\)/g)) {
    out.push(text.slice(last, m.index));
    out.push(m[1] ? h("code", {}, m[1]) : m[2] ? h("strong", {}, m[2]) : m[3] ? h("em", {}, m[3]) : h("a", { href: m[5], rel: "noreferrer" }, m[4]));
    last = m.index + m[0].length;
  }
  return [...out, text.slice(last)];
}
export function md(text) {
  const root = h("div", { class: "md" }), L = (text || "").split("\n");
  for (let i = 0; i < L.length; i++) {
    const s = L[i]; let m;
    if ((m = s.match(/^\s*(`{3,})/))) {
      const b = []; while (++i < L.length && !L[i].trim().startsWith(m[1])) b.push(L[i]);
      root.append(code(b.join("\n")));
    } else if ((m = s.match(/^(#{1,6})\s+(.*)/))) root.append(h(m[1].length < 3 ? "h2" : "h3", {}, inlineMd(m[2])));
    else if ((m = s.match(/^\s*([-*]|\d+\.)\s+/))) {
      const ul = h(/\d/.test(m[1]) ? "ol" : "ul"); for (; i < L.length && /^\s*([-*]|\d+\.)\s+/.test(L[i]); i++) ul.append(h("li", {}, inlineMd(L[i].replace(/^\s*([-*]|\d+\.)\s+/, "")))); i--; root.append(ul);
    } else if (/^\s*\|/.test(s)) {
      const rows = []; for (; i < L.length && /^\s*\|/.test(L[i]); i++) if (!/^[\s|:-]+$/.test(L[i])) rows.push(L[i].trim().replace(/^\||\|$/g, "").split("|").map(x => x.trim())); i--;
      root.append(h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, (rows[0] || []).map(c => h("th", {}, inlineMd(c))))), h("tbody", {}, rows.slice(1).map(r => h("tr", {}, r.map(c => h("td", {}, inlineMd(c)))))))));
    } else if (s.trim()) { const b = [s]; while (i + 1 < L.length && L[i + 1].trim() && !/^(\s*([-*]|\d+\.)\s|#|\s*```|\s*\|)/.test(L[i + 1])) b.push(L[++i]); root.append(h("p", {}, inlineMd(b.join(" ")))); }
  }
  return root;
}

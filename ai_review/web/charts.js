// Charts, drawn at the size they are shown, so text and lines stay the same on every screen.
import { $, S, h, table, when } from "./ui.js";
const tip = $("#tip");
export function showTip(e, text) {
  tip.textContent = text; tip.style.opacity = 1;
  const r = e.type === "focus" ? e.target.getBoundingClientRect() : { left: e.clientX, top: e.clientY, width: 0 };
  tip.style.left = Math.max(8, Math.min(r.left + r.width / 2 + 12, innerWidth - tip.offsetWidth - 8)) + "px"; tip.style.top = Math.max(r.top - tip.offsetHeight - 10, 8) + "px";
}
export const hideTip = () => (tip.style.opacity = 0);
const tips = t => ({ "aria-label": t, onmousemove: e => showTip(e, t), onmouseleave: hideTip, onfocus: e => showTip(e, t), onblur: hideTip });
export const day = d => new Date(d + "T12:00:00Z").toLocaleDateString(undefined, { day: "numeric", month: "short" });
function niceMax(v, whole) { if (v <= 0) return whole ? 4 : 1; const p = 10 ** Math.floor(Math.log10(v)); for (const m of [1, 2, 4, 5, 10]) if (m * p >= v && (!whole || m * p % 2 === 0)) return m * p; return 10 * p; }
// Draws now and again whenever the width changes.
function drawn(cls, draw) {
  const box = h("div", { class: "chart " + cls }); let was = 0;
  new ResizeObserver(([x]) => { const w = Math.round(x.contentRect.width); if (w && w !== was) { was = w; box.replaceChildren(draw(w)); } }).observe(box);
  return box;
}
export const columns = (labels, series, fmt, whole = true) => drawn("", W => {
  const H = 200, L = 40, B = 24, max = niceMax(Math.max(...series.flatMap(s => s.values)), whole);
  const x = i => L + (W - L) * i / labels.length, band = (W - L) / labels.length, y = v => 8 + (H - B - 8) * (1 - v / max);
  const bw = Math.min(18, Math.max(1.5, (band * .8 - 2 * (series.length - 1)) / series.length)), svg = S("svg", { width: W, height: H, role: "group", "aria-label": series.map(s => s.name).join(" and ") + " per day" });
  for (const k of [0, .5, 1]) svg.append(S("line", { x1: L, x2: W, y1: y(max * k), y2: y(max * k), class: k ? "gridline" : "axis" }), S("text", { x: L - 8, y: y(max * k) + 4, "text-anchor": "end" }, fmt(max * k)));
  const step = Math.ceil(labels.length / Math.max(2, Math.floor(W / 95)));
  labels.forEach((d, i) => {
    const used = bw * series.length + 2 * (series.length - 1);
    series.forEach((s, j) => {
      const v = s.values[i]; if (!v) return;
      const x0 = x(i) + (band - used) / 2 + j * (bw + 2), y0 = y(v), hgt = y(0) - y0, r = Math.min(4, bw / 2, hgt);
      svg.append(S("path", { class: s.cls, d: `M${x0} ${y0 + hgt}V${y0 + r}q0 ${-r} ${r} ${-r}h${bw - 2 * r}q${r} 0 ${r} ${r}V${y0 + hgt}z` }));
    });
    svg.append(S("rect", { x: x(i), y: 0, width: band, height: H - B, class: "hit", role: "img", tabindex: series.some(s => s.values[i]) ? 0 : -1, ...tips(`${day(d)}\n` + series.map(s => `${s.name}: ${fmt(s.values[i])}`).join("\n")) }));
    if (i % step === 0) svg.append(S("text", { x: x(i) + band / 2, y: H - 5, "text-anchor": i ? "middle" : "start", ...(i ? {} : { dx: -band / 2 }) }, day(d)));
  });
  return svg;
});
export const lines = (points, names, limit) => drawn("", W => {
  const H = 200, L = 40, B = 24, R = 10, x = i => L + 10 + (W - L - 10 - R) * (points.length < 2 ? .5 : i / (points.length - 1)), y = v => 8 + (H - B - 8) * (1 - Math.min(v, 100) / 100);
  const svg = S("svg", { width: W, height: H, role: "group", "aria-label": "Fill of each memory region per review" });
  for (const v of [0, 50, 100]) svg.append(S("line", { x1: L, x2: W, y1: y(v), y2: y(v), class: v ? "gridline" : "axis" }), S("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, v + "%"));
  svg.append(S("line", { x1: L, x2: W, y1: y(limit), y2: y(limit), class: "ref" }), S("text", { x: L + 6, y: y(limit) - 5 }, `Warning ${limit}%`));
  names.forEach((n, j) => {
    svg.append(S("path", { class: `l${j + 1}`, d: points.map((p, i) => `${i ? "L" : "M"}${x(i)} ${y(p.regions[n] ?? 0)}`).join("") }));
    const p = points.length - 1; svg.append(S("circle", { cx: x(p), cy: y(points[p].regions[n] ?? 0), r: 4, class: `b${j + 1} dot` }));
  });
  const bw = (W - L) / points.length;
  points.forEach((p, i) => svg.append(S("rect", { x: x(i) - bw / 2, y: 0, width: bw, height: H - B, class: "hit", role: "img", tabindex: 0, ...tips(`${when(p.at)}\n` + names.map(n => `${n}: ${p.regions[n] ?? "–"}%`).join("\n")) })));
  svg.append(S("text", { x: L + 10, y: H - 5 }, when(points[0].at))); if (points.length > 1) svg.append(S("text", { x: W, y: H - 5, "text-anchor": "end" }, when(points.at(-1).at)));
  return svg;
});
// The small line in a number tile. It shows the direction only, the tile holds the number.
export const spark = values => drawn("spark", W => {
  const H = 28, max = Math.max(...values, 1), n = values.length, p = values.map((v, i) => `${(i * W / Math.max(1, n - 1)).toFixed(1)} ${(H - 2 - (H - 5) * v / max).toFixed(1)}`);
  return S("svg", { width: W, height: H, "aria-hidden": "true" }, S("path", { d: `M${p.join("L")}L${W} ${H}L0 ${H}z`, class: "wash" }), S("path", { d: "M" + p.join("L"), class: "l1 thin" }));
});
export const legend = names => h("div", { class: "legend" }, names.map((n, i) => h("span", {}, h("i", { class: `c${i + 1}` }), n)));
export const asTable = (heads, rows) => h("details", { class: "plain" }, h("summary", { class: "small" }, "Show as table"), table(heads, rows.map(r => h("tr", {}, r.map((c, i) => h("td", { class: i ? "num" : "" }, String(c)))))));
export const hbars = (rows, name = x => x) => { const max = Math.max(1, ...rows.map(r => r[1])); return h("div", { class: "hbars" }, rows.map(([c, n]) => { const b = h("i"); b.style.width = 100 * n / max + "%"; return h("div", { class: "hbar" }, h("span", {}, name(c)), h("div", {}, b), h("b", {}, String(n))); })); };

// Charts, drawn at the size they are shown, so text and lines stay the same on every screen.
import { html, svg } from "./dom.js";
import { dateAndTime, shortDay } from "./format.js";

const HEIGHT = 200;
const LEFT = 40; // room for the numbers beside the axis
const BOTTOM = 24; // room for the dates below it
const TOP = 8;
const PLOT_BOTTOM = HEIGHT - BOTTOM;

/** Columns per day, side by side for each series: `{ name, values, className }`. */
export function columnChart(days, series, { format, wholeNumbers = true }) {
  return drawnToWidth("chart", (width) => {
    const highest = Math.max(...series.flatMap((one) => one.values));
    const max = roundUp(highest, wholeNumbers);
    const yOf = (value) => TOP + (PLOT_BOTTOM - TOP) * (1 - value / max);
    const dayWidth = (width - LEFT) / days.length;
    const gaps = 2 * (series.length - 1);
    const columnWidth = Math.min(18, Math.max(1.5, (dayWidth * 0.8 - gaps) / series.length));
    const usedWidth = columnWidth * series.length + gaps;
    const daysPerLabel = Math.ceil(days.length / Math.max(2, Math.floor(width / 95)));

    const drawDay = (day, index) => {
      const dayLeft = LEFT + ((width - LEFT) * index) / days.length;
      const lines = series.map((one) => `${one.name}: ${format(one.values[index])}`);
      const columns = series.map((one, position) => {
        if (!one.values[index]) return null;
        const left = dayLeft + (dayWidth - usedWidth) / 2 + position * (columnWidth + 2);
        const path = columnPath(left, yOf(one.values[index]), columnWidth, yOf(0));
        return svg("path", { class: one.className, d: path });
      });
      return [
        columns,
        hoverArea({
          x: dayLeft,
          width: dayWidth,
          text: [shortDay(day), ...lines].join("\n"),
          canFocus: series.some((one) => one.values[index]),
        }),
        index % daysPerLabel === 0 && dayLabel(day, index === 0, dayLeft, dayWidth),
      ];
    };

    return svg(
      "svg",
      {
        width,
        height: HEIGHT,
        role: "group",
        "aria-label": series.map((one) => one.name).join(" and ") + " per day",
      },
      [0, 0.5, 1].map((part) => gridLine(yOf(max * part), format(max * part), width, part === 0)),
      days.map(drawDay),
    );
  });
}

function dayLabel(day, isFirst, dayLeft, dayWidth) {
  const place = isFirst
    ? { "text-anchor": "start", dx: -dayWidth / 2 } // so it does not run over the left edge
    : { "text-anchor": "middle" };
  return svg("text", { x: dayLeft + dayWidth / 2, y: HEIGHT - 5, ...place }, shortDay(day));
}

/** How full each memory region was, review by review. `points` are `{ at, regions: { name: % } }`. */
export function memoryChart(points, regionNames, warnAt) {
  return drawnToWidth("chart", (width) => {
    const right = 10;
    const plotWidth = width - LEFT - 10 - right;
    const xOf = (index) =>
      LEFT + 10 + plotWidth * (points.length < 2 ? 0.5 : index / (points.length - 1));
    const yOf = (value) => TOP + (PLOT_BOTTOM - TOP) * (1 - Math.min(value, 100) / 100);
    const fillOf = (point, region) => point.regions[region] ?? 0;
    const last = points.length - 1;
    const areaWidth = (width - LEFT) / points.length;

    const drawRegion = (region, index) => {
      const path = points.map(
        (point, at) => `${at ? "L" : "M"}${xOf(at)} ${yOf(fillOf(point, region))}`,
      );
      return [
        svg("path", { class: `line-${index + 1}`, d: path.join("") }),
        svg("circle", {
          cx: xOf(last),
          cy: yOf(fillOf(points[last], region)),
          r: 4,
          class: `series-${index + 1} dot`,
        }),
      ];
    };

    const drawHoverArea = (point, index) => {
      const lines = regionNames.map((region) => `${region}: ${point.regions[region] ?? "–"}%`);
      return hoverArea({
        x: xOf(index) - areaWidth / 2,
        width: areaWidth,
        text: [dateAndTime(point.at), ...lines].join("\n"),
      });
    };

    return svg(
      "svg",
      {
        width,
        height: HEIGHT,
        role: "group",
        "aria-label": "Fill of each memory region per review",
      },
      [0, 50, 100].map((value) => gridLine(yOf(value), value + "%", width, value === 0)),
      svg("line", { x1: LEFT, x2: width, y1: yOf(warnAt), y2: yOf(warnAt), class: "ref" }),
      svg("text", { x: LEFT + 6, y: yOf(warnAt) - 5 }, `Warning ${warnAt}%`),
      regionNames.map(drawRegion),
      points.map(drawHoverArea),
      svg("text", { x: LEFT + 10, y: HEIGHT - 5 }, dateAndTime(points[0].at)),
      points.length > 1 &&
        svg(
          "text",
          { x: width, y: HEIGHT - 5, "text-anchor": "end" },
          dateAndTime(points[last].at),
        ),
    );
  });
}

/** The small line in a number tile. It shows the direction only, the tile holds the number. */
export function sparkline(values) {
  const height = 28;
  return drawnToWidth("chart spark", (width) => {
    const max = Math.max(...values, 1);
    const points = values.map((value, index) => {
      const x = (index * width) / Math.max(1, values.length - 1);
      const y = height - 2 - ((height - 5) * value) / max;
      return `${x.toFixed(1)} ${y.toFixed(1)}`;
    });
    const line = "M" + points.join("L");
    return svg(
      "svg",
      { width, height, "aria-hidden": "true" },
      svg("path", { d: `${line}L${width} ${height}L0 ${height}z`, class: "wash" }),
      svg("path", { d: line, class: "line-1 thin" }),
    );
  });
}

/** Horizontal bars with a name and a number: rows are `[name, count]`. */
export function barList(rows) {
  const max = Math.max(1, ...rows.map(([, count]) => count));
  return html`
    <div class="hbars">
      ${rows.map(([name, count]) => {
        const bar = html`<i></i>`;
        bar.style.width = `${(100 * count) / max}%`;
        return html`<div class="hbar"><span>${name}</span><div>${bar}</div><b>${count}</b></div>`;
      })}
    </div>
  `;
}

/** What the colours stand for, in the order of the series. */
export const legend = (names) => html`
  <div class="legend">
    ${names.map((name, index) => html`<span><i class="series-${index + 1}"></i>${name}</span>`)}
  </div>
`;

export const hideTip = () => (document.querySelector("#tip").style.opacity = 0);

function showTip(event, text) {
  const tip = document.querySelector("#tip");
  tip.textContent = text;
  tip.style.opacity = 1;
  const { left, top, width } =
    event.type === "focus"
      ? event.target.getBoundingClientRect()
      : { left: event.clientX, top: event.clientY, width: 0 };
  const rightmost = innerWidth - tip.offsetWidth - 8;
  tip.style.left = `${Math.max(8, Math.min(left + width / 2 + 12, rightmost))}px`;
  tip.style.top = `${Math.max(top - tip.offsetHeight - 10, 8)}px`;
}

// A strip over the whole height of the plot, so a person need not hit the thin column or line.
const hoverArea = ({ x, width, text, canFocus = true }) =>
  svg("rect", {
    x,
    y: 0,
    width,
    height: PLOT_BOTTOM,
    class: "hit",
    role: "img",
    tabindex: canFocus ? 0 : -1,
    "aria-label": text,
    onmousemove: (event) => showTip(event, text),
    onmouseleave: hideTip,
    onfocus: (event) => showTip(event, text),
    onblur: hideTip,
  });

const gridLine = (y, label, width, isAxis) => [
  svg("line", { x1: LEFT, x2: width, y1: y, y2: y, class: isAxis ? "axis" : "gridline" }),
  svg("text", { x: LEFT - 8, y: y + 4, "text-anchor": "end" }, label),
];

/** A column with a rounded top. */
function columnPath(left, top, width, bottom) {
  const height = bottom - top;
  const radius = Math.min(4, width / 2, height);
  const corner = (x, y) => `q${x} ${y} `;
  return [
    `M${left} ${top + height}V${top + radius}`,
    `${corner(0, -radius)}${radius} ${-radius}h${width - 2 * radius}`,
    `${corner(radius, 0)}${radius} ${radius}V${top + height}z`,
  ].join("");
}

/** The next number that divides well for the axis, such as 40 for 37. */
function roundUp(value, wholeNumbers) {
  if (value <= 0) return wholeNumbers ? 4 : 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const isGood = (max) => max >= value && (!wholeNumbers || max % 2 === 0); // half of it is shown too
  return [1, 2, 4, 5, 10].map((step) => step * power).find(isGood) ?? 10 * power;
}

/** Calls `draw` with the width now, and again whenever the width changes. */
function drawnToWidth(className, draw) {
  const box = html`<div class=${className}></div>`;
  let drawnWidth = 0;
  new ResizeObserver(([entry]) => {
    const width = Math.round(entry.contentRect.width);
    if (!width || width === drawnWidth) return;
    drawnWidth = width;
    box.replaceChildren(draw(width));
  }).observe(box);
  return box;
}

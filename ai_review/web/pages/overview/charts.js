// The charts of the overview. Each has its numbers as a table too.
import { card } from "../../components/layout.js";
import { numeric, tableBehindChart } from "../../components/table.js";
import { barList, columnChart, legend, memoryChart } from "../../lib/charts.js";
import { html } from "../../lib/dom.js";
import { capitalize, dateAndTime, dollars, shortDay } from "../../lib/format.js";

const WARN_AT = 85; // percent of a memory region
const MOST_REGIONS = 3; // more lines cannot be told apart

export const chartCards = (metrics, projectId) => html`
  <div class="grid">
    ${findingsChart(metrics)}
    ${categoriesChart(metrics)}
    ${memoryFillChart(metrics, projectId)}
    ${costChart(metrics)}
  </div>
`;

const findingsChart = ({ days, raised, fixed }) =>
  card(
    { title: "Findings raised and fixed", end: legend(["Raised", "Fixed"]) },
    columnChart(
      days,
      [
        { name: "Raised", values: raised, className: "series-1" },
        { name: "Fixed", values: fixed, className: "series-2" },
      ],
      { format: (value) => String(Number(value.toFixed(1))) },
    ),
    tableBehindChart(
      ["Day", numeric("Raised"), numeric("Fixed")],
      days
        .map((day, index) => [shortDay(day), raised[index], fixed[index]])
        .filter(([, ...counts]) => counts.some(Boolean)),
    ),
  );

const categoriesChart = ({ categories }) =>
  card(
    { title: "Findings by category" },
    categories.length
      ? barList(categories.map(([name, count]) => [capitalize(name), count]))
      : html`<p class="small">No findings in this period.</p>`,
  );

/** The fast memories of one project, because regions of several projects do not compare. */
function memoryFillChart({ memory }, projectId) {
  const project = memory.at(-1)?.project;
  const points = memory.filter((point) => projectId || point.project === project);
  if (!points.length) return null;
  const regions = Object.keys(points.at(-1).regions)
    .filter((name) => !/flash|rom/i.test(name))
    .slice(0, MOST_REGIONS);
  if (!regions.length) return null;

  return card(
    { title: `Memory fill, ${project}`, end: legend(regions) },
    memoryChart(points, regions, WARN_AT),
    tableBehindChart(
      ["Review", ...regions.map(numeric)],
      points.map((point) => [
        dateAndTime(point.at),
        ...regions.map((name) => `${point.regions[name] ?? "–"}%`),
      ]),
    ),
  );
}

const costChart = ({ days, spend }) =>
  card(
    { title: "Model cost per day" },
    columnChart(days, [{ name: "Cost", values: spend, className: "series-1" }], {
      format: dollars,
      wholeNumbers: false,
    }),
    tableBehindChart(
      ["Day", numeric("Cost")],
      days
        .map((day, index) => ({ day, cost: spend[index] }))
        .filter(({ cost }) => cost)
        .map(({ day, cost }) => [shortDay(day), dollars(cost)]),
    ),
  );

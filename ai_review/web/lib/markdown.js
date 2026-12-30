// The part of Markdown that reviews and wiki pages use, turned into DOM nodes.
import { codeBlock } from "./code.js";
import { element, html } from "./dom.js";

const FENCE = /^\s*(`{3,})/;
const HEADING = /^(#{1,6})\s+(.*)/;
const LIST_ITEM = /^\s*([-*]|\d+\.)\s+/;
const TABLE_ROW = /^\s*\|/;
const TABLE_RULE = /^[\s|:-]+$/;
const ENDS_PARAGRAPH = /^(\s*([-*]|\d+\.)\s|#|\s*```|\s*\|)/;

// `code`, **bold**, [[page]] and [text](address).
const INLINE = /`([^`]+)`|\*\*([^*]+)\*\*|\[\[([\w-]+)\]\]|\[([^\]]+)\]\((https?:[^)\s]+)\)/g;

/** Markdown inside one line. */
export function inlineMarkdown(text) {
  const parts = [];
  let end = 0;
  for (const match of text.matchAll(INLINE)) {
    const [whole, code, bold, page, label, address] = match;
    parts.push(text.slice(end, match.index));
    if (code) parts.push(html`<code>${code}</code>`);
    else if (bold) parts.push(html`<strong>${bold}</strong>`);
    else if (page) parts.push(html`<em>${page}</em>`);
    else parts.push(html`<a href=${address} rel="noreferrer">${label}</a>`);
    end = match.index + whole.length;
  }
  return [...parts, text.slice(end)];
}

/** A whole text. */
export function markdown(text) {
  const lines = (text || "").split("\n");
  const blocks = [];
  while (lines.length) {
    const line = lines[0];
    if (FENCE.test(line)) blocks.push(readCode(lines));
    else if (HEADING.test(line)) blocks.push(readHeading(lines));
    else if (LIST_ITEM.test(line)) blocks.push(readList(lines));
    else if (TABLE_ROW.test(line)) blocks.push(readTable(lines));
    else if (line.trim()) blocks.push(readParagraph(lines));
    else lines.shift();
  }
  return html`<div class="md">${blocks}</div>`;
}

// Each reader takes its lines off the front of the list.

function takeWhile(lines, belongs) {
  const end = lines.findIndex((line) => !belongs(line));
  return lines.splice(0, end < 0 ? lines.length : end);
}

function readCode(lines) {
  const [, fence] = lines.shift().match(FENCE);
  const code = takeWhile(lines, (line) => !line.trim().startsWith(fence));
  lines.shift(); // the closing fence
  return codeBlock(code.join("\n"));
}

function readHeading(lines) {
  const [, marks, text] = lines.shift().match(HEADING);
  return element(marks.length < 3 ? "h2" : "h3", {}, inlineMarkdown(text));
}

function readList(lines) {
  const isNumbered = /\d/.test(lines[0].match(LIST_ITEM)[1]);
  const items = takeWhile(lines, (line) => LIST_ITEM.test(line));
  return element(
    isNumbered ? "ol" : "ul",
    {},
    items.map((item) => html`<li>${inlineMarkdown(item.replace(LIST_ITEM, ""))}</li>`),
  );
}

function readTable(lines) {
  const cellsOf = (line) =>
    line
      .trim()
      .replace(/^\||\|$/g, "")
      .split("|")
      .map((cell) => inlineMarkdown(cell.trim()));
  const [heads = [], ...rows] = takeWhile(lines, (line) => TABLE_ROW.test(line))
    .filter((line) => !TABLE_RULE.test(line))
    .map(cellsOf);
  return html`
    <div class="scroll">
      <table>
        <thead>
          <tr>${heads.map((cell) => html`<th>${cell}</th>`)}</tr>
        </thead>
        <tbody>
          ${rows.map((cells) => html`<tr>${cells.map((cell) => html`<td>${cell}</td>`)}</tr>`)}
        </tbody>
      </table>
    </div>
  `;
}

function readParagraph(lines) {
  const first = lines.shift();
  const rest = takeWhile(lines, (line) => line.trim() && !ENDS_PARAGRAPH.test(line));
  return html`<p>${inlineMarkdown([first, ...rest].join(" "))}</p>`;
}

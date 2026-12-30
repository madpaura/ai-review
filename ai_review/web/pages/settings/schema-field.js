// Turns one field of the server's schema into an input. The type of the field decides which.
import { select } from "../../components/basics.js";
import { field, switchField } from "../../components/form.js";
import { html } from "../../lib/dom.js";
import { linesOf } from "../../lib/text.js";
import { fieldLabel, optionLabel } from "./labels.js";

const NEEDS_SPACE = /guidelines|command$/; // texts that get a box of several lines

/** Gives `{ node, input, read }`. `read` throws if the person typed something that cannot be. */
export function schemaField(name, definition, value, schema) {
  const label = fieldLabel(name);
  const { input, read, isSwitch, isWide } = inputFor(name, definition, value, schema, label);
  const node = isSwitch
    ? switchField(label, input, definition.description)
    : field(label, input, definition.description, { className: isWide ? "wide" : "" });
  return { node, input, read };
}

function inputFor(name, definition, value, schema, label) {
  if (definition.type === "boolean") return switchInput(value);
  if (definition.enum) return choiceInput(definition.enum, value);
  if (definition.type === "array") {
    return definition.items?.type === "string"
      ? linesInput(value)
      : jsonInput(schema.entryFields(definition), value, label);
  }
  if (["number", "integer"].includes(definition.type)) return numberInput(value, label);
  return textInput(name, value);
}

function switchInput(value) {
  const input = html`<input type="checkbox" checked=${value} />`;
  return { input, read: () => input.checked, isSwitch: true };
}

function choiceInput(options, value) {
  const input = select(
    options.map((option) => ({ value: option, text: optionLabel(option) })),
    value,
  );
  // A list gives text, but an option can be a number.
  return { input, read: () => options.find((option) => String(option) === input.value) };
}

/** Several texts, one per line. */
function linesInput(value) {
  const input = html`<textarea class="code" value=${value.join("\n")}></textarea>`;
  return { input, read: () => linesOf(input.value) };
}

/** Entries with several fields of their own, written as JSON. */
function jsonInput(fields, value, label) {
  const example = [Object.fromEntries(fields.map((name) => [name, "…"]))];
  const input = html`
    <textarea
      class="code"
      value=${value.length ? JSON.stringify(value, null, 2) : ""}
      placeholder=${JSON.stringify(example)}
    ></textarea>
  `;
  const read = () => {
    try {
      return input.value.trim() ? JSON.parse(input.value) : [];
    } catch {
      throw new Error(`${label}: this is not valid JSON.`);
    }
  };
  return { input, read, isWide: true };
}

function numberInput(value, label) {
  const input = html`<input type="number" step="any" value=${value} />`;
  const read = () => {
    if (input.value === "") throw new Error(`${label} needs a number.`);
    return Number(input.value);
  };
  return { input, read };
}

function textInput(name, value) {
  const isProse = name === "guidelines";
  const input = NEEDS_SPACE.test(name)
    ? html`<textarea class=${isProse ? "" : "code"} value=${value}></textarea>`
    : html`<input value=${value} />`;
  return { input, read: () => input.value.trim(), isWide: isProse };
}

// The form that the pages for the language model and for pictures share.
import { refresh } from "../../app/router.js";
import { connectionResults, getTestOutput, saveBar, testOutput } from "../../components/form.js";
import { card } from "../../components/layout.js";
import { action, toast } from "../../lib/dialogs.js";
import { fill, html } from "../../lib/dom.js";
import { readSchema } from "../settings/schema.js";
import { schemaField } from "../settings/schema-field.js";

/** Every field of the schema by its name, as `{ node, input, read }`. */
export function serverFields({ schema: root, settings }) {
  const schema = readSchema(root);
  return Object.fromEntries(
    schema.fieldNames.map((name) => [
      name,
      schemaField(name, schema.field(name), settings[name], schema),
    ]),
  );
}

export const readAll = (fields) =>
  Object.fromEntries(Object.entries(fields).map(([name, field]) => [name, field.read()]));

/**
 * `save` stores what was typed, and `test` asks the server to try it and resolves to the result.
 * `afterTest` gets that result once it is shown. `below` is shown under the form.
 */
export function serverForm({ title, note, content, save, test, afterTest = () => {}, below }) {
  const saveOnly = action(async () => {
    await save();
    await refresh();
    toast("Saved.");
  });
  const saveAndTest = action(async () => {
    await save();
    const result = await test();
    await refresh();
    const output = getTestOutput();
    if (!output) return; // the person went to another page
    fill(output, connectionResults([result]));
    await afterTest(result);
  });
  return html`
    <div class="form-page">
      <form data-guard onsubmit=${saveOnly}>
        ${card({ title, note }, content)}
        ${saveBar(html`<button type="button" onclick=${saveAndTest}>Save and test</button>`)}
      </form>
      ${testOutput()}
      ${below}
    </div>
  `;
}

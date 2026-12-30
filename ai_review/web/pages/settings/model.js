// Which model a project or a group uses, and how much it may spend.
import { link } from "../../components/basics.js";
import { html } from "../../lib/dom.js";
import { schemaFields } from "./schema-fields.js";
import { sectionForm } from "./section-form.js";

export function modelSection(context) {
  const fields = schemaFields(context, context.section.fields);
  return sectionForm(context, {
    note: [
      "The provider, address and key are set once for all projects, under ",
      link("#/settings", "Server settings"),
      `. The default model is ${context.server.default_model}.`,
    ],
    content: html`<div class="fields">${fields.nodes}</div>`,
    read: () => ({ settings: fields.read() }),
    testName: "model",
  });
}

// The form of one settings page: its own Save, and its own test if it is a connection.
import { api } from "../../app/api.js";
import { refresh } from "../../app/router.js";
import { link } from "../../components/basics.js";
import { connectionResults, getTestOutput, saveBar } from "../../components/form.js";
import { card } from "../../components/layout.js";
import { action, toast } from "../../lib/dialogs.js";
import { fill, html } from "../../lib/dom.js";
import { fieldsOf } from "./sections.js";
import { schemaFields } from "./schema-fields.js";

/**
 * `read` gives what to save. `testName` is the name of the connection for the server's test.
 */
export function sectionForm(context, { note, content, read, testName }) {
  const { section } = context;
  const save = action(async () => {
    await context.save(read());
    await refresh();
    toast("Saved.");
  });
  const saveAndTest = action(async () => {
    await context.save(read());
    await refresh();
    await showTest(context, testName);
  });
  return html`
    <form data-guard onsubmit=${save}>
      ${card({ title: section.title, note: note || section.about }, content)}
      ${saveBar(
        testName && html`<button type="button" onclick=${saveAndTest}>Save and test</button>`,
      )}
    </form>
  `;
}

/** The page of a section that needs nothing but its fields. */
export function plainSection(context, note) {
  const fields = schemaFields(context, fieldsOf(context.section, context.schema));
  return sectionForm(context, {
    note: note ?? (context.isGroup && GROUP_NOTE),
    content: html`<div class="fields">${fields.nodes}</div>`,
    read: () => ({ settings: fields.read() }),
  });
}

const GROUP_NOTE = "Projects in this group follow these values unless they set their own.";

async function showTest({ owner }, testName) {
  const [result] = await api.post(`/projects/${owner.id}/test?only=${testName}`);
  const output = getTestOutput();
  if (!output) return; // the person went to another page
  fill(
    output,
    connectionResults([result]),
    result.tls === "unknown" &&
      html`<p>${link(certificateAddress(owner, testName), "Look at the server's certificate")}</p>`,
  );
}

function certificateAddress({ provider, settings }, testName) {
  if (testName === "model") return "#/settings";
  const publicHost = provider === "github" ? "https://api.github.com" : "https://api.bitbucket.org";
  const server = {
    code: settings.api_url || publicHost,
    confluence: settings.knowledge.confluence_url,
    jira: settings.knowledge.jira_url,
  }[testName];
  return `#/settings/certificates?address=${encodeURIComponent(server)}`;
}

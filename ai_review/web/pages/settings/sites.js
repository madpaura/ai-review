// The connections to Confluence and Jira: address, speed and login.
import { projectAddress } from "../../app/places.js";
import { link } from "../../components/basics.js";
import { secretField } from "../../components/form.js";
import { html } from "../../lib/dom.js";
import { schemaFields } from "./schema-fields.js";
import { sectionForm } from "./section-form.js";

export const confluenceSection = (context) =>
  siteSection(context, {
    name: "Confluence",
    note: [
      "What goes into the wiki is picked on the ",
      link(projectAddress(context.id, "wiki/confluence"), "Wiki page, under Confluence"),
      ".",
    ],
  });

export const jiraSection = (context) =>
  siteSection(context, {
    name: "Jira",
    note: [
      "Reviews read the ticket a pull request names. What goes into the wiki is picked on the ",
      link(projectAddress(context.id, "wiki/jira"), "Wiki page, under Jira"),
      ".",
    ],
  });

function siteSection(context, { name, note }) {
  const kind = context.section.name;
  const fields = schemaFields(context, context.section.fields);
  const login = loginFields(kind, name, context.owner.secrets);
  return sectionForm(context, {
    note,
    content: html`<div class="fields">${fields.nodes}${login.nodes}</div>`,
    read: () => ({ settings: fields.read(), secrets: login.read() }),
    testName: kind,
  });
}

function loginFields(kind, name, secrets) {
  const token = secretField("Token", { isSaved: secrets[`${kind}_token`] });
  const email = secretField("Email or user name (not needed with a personal access token)", {
    isSaved: secrets[`${kind}_email`],
    input: html`<input type="text" autocomplete="off" />`,
  });
  const nodes = [
    html`<h3>Login</h3>`,
    token.node,
    email.node,
    html`
      <p class="small wide">
        ${`Your own ${name} server: a personal access token made in ${name} itself, with the user name left empty. ${name} Cloud: an API token from id.atlassian.com, and the email of that account.`}
      </p>
    `,
  ];

  /** Only what changed. null removes the saved value. */
  const read = () => {
    const typed = { [`${kind}_email`]: email.read(), [`${kind}_token`]: token.read() };
    return Object.fromEntries(
      Object.entries(typed)
        .filter(([, value]) => value !== "")
        .map(([key, value]) => [key, value?.trim() ?? null]),
    );
  };
  return { nodes, read };
}

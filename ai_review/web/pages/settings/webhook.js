// The webhook: the address and the secret that the Git host needs.
import { api } from "../../app/api.js";
import { refresh } from "../../app/router.js";
import { HOST_NAMES } from "../../app/state.js";
import { button, labelled, outsideLink } from "../../components/basics.js";
import { secretField } from "../../components/form.js";
import { card, notice } from "../../components/layout.js";
import { action, confirm, copyText, toast } from "../../lib/dialogs.js";
import { html } from "../../lib/dom.js";
import { dateAndTime } from "../../lib/format.js";

const EVENTS = {
  github:
    "Pull requests, Issue comments, Pull request review comments. Content type: application/json.",
  bitbucket_cloud: "Pull request: Created, Updated, Merged, Declined, Comment created.",
  bitbucket_dc: "Pull request: Opened, Source branch updated, Merged, Declined, Comment added.",
};

// A secret that was just made. The server never sends it again, so it is shown once.
let newSecret = null; // { projectId, secret }

export const rememberNewSecret = (projectId, secret) => (newSecret = { projectId, secret });

function takeNewSecret(projectId) {
  const secret = newSecret?.projectId === projectId ? newSecret.secret : null;
  newSecret = null;
  return secret;
}

export function webhookSection(context) {
  const { owner: project } = context;
  const secret = takeNewSecret(project.id);
  const hostPage = hookPage(project);
  const isLocal = /^https?:\/\/(localhost|127\.)/.test(project.hook);
  return [
    card(
      { title: "Webhook" },
      html`
        <p>
          The webhook tells ai-review about new pull requests and comments. Add it in the
          ${` repository's settings on ${HOST_NAMES[project.provider]}. `}
          ${hostPage && outsideLink(hostPage, "Open that page")}
        </p>
      `,
      isLocal &&
        notice(
          "care",
          "This address works only on this machine. Set AI_REVIEW_PUBLIC_URL to the address your Git host can reach.",
        ),
      copyRow("Address", project.hook),
      secret
        ? [copyRow("Secret", secret), notice("care", "Copy the secret now. It is not shown again.")]
        : html`<p>A secret is saved. It is not shown again. Make a new one if you need it.</p>`,
      html`<p><strong>Events: </strong>${EVENTS[project.provider]}</p>`,
      html`
        <p>
          <strong>Last event received: </strong>
          ${project.last_event ? dateAndTime(project.last_event) : "none yet"}
        </p>
      `,
      !secret &&
        html`
          <button onclick=${action(() => makeSecret(project.id))}>Make a new secret</button>
        `,
    ),
    ownSecretForm(context),
  ];
}

/** The page of the public hosts where a webhook is added. For other servers it is not known. */
function hookPage({ provider, repo, settings }) {
  if (settings.api_url) return null;
  return {
    github: `https://github.com/${repo}/settings/hooks/new`,
    bitbucket_cloud: `https://bitbucket.org/${repo}/admin/webhooks`,
  }[provider];
}

const copyRow = (label, value) => html`
  <div class="bar">
    ${labelled(label, html`<input readonly value=${value} class="code" />`, "grow")}
    ${button("Copy", { icon: "copy", onclick: () => copyText(value) })}
  </div>
`;

async function makeSecret(projectId) {
  const agreed = await confirm({
    question: "Make a new secret?",
    details: "Events are refused until you enter it at your Git host.",
    button: "Make",
  });
  if (!agreed) return;
  const { webhook_secret: secret } = await api.post(`/projects/${projectId}/webhook-secret`);
  rememberNewSecret(projectId, secret);
  await refresh();
}

function ownSecretForm(context) {
  const secret = secretField("Use a secret of your own", {
    isSaved: true,
    canRemove: false,
    input: html`<input type="password" autocomplete="off" />`,
  });
  const save = action(async () => {
    const typed = secret.read().trim();
    if (!typed) throw new Error("Type a secret first.");
    await context.save({ secrets: { webhook_secret: typed } });
    await refresh();
    toast("Saved.");
  });
  return html`
    <form class="card" data-guard onsubmit=${save}>
      <div class="fields">${secret.node}</div>
      <div class="bar end"><button>Save this secret</button></div>
    </form>
  `;
}

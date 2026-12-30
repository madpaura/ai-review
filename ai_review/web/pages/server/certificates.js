// The certificates that the server trusts besides those of public authorities.
import { api } from "../../app/api.js";
import { refresh } from "../../app/router.js";
import { labelled, textButton } from "../../components/basics.js";
import { card } from "../../components/layout.js";
import { table } from "../../components/table.js";
import { action, confirm, showError, toast } from "../../lib/dialogs.js";
import { fill, html } from "../../lib/dom.js";
import { fullDate } from "../../lib/format.js";

const COLUMNS = ["Certificate", "SHA-256 fingerprint", "Expires", ""];

/** The address of the page can name a server, whose certificate is then shown right away. */
export async function certificatesPage({ query }) {
  const server = query.get("address") || "";
  return html`<div class="form-page">${await certificatesCard(server)}</div>`;
}

/** Also shown under the language model, when a test finds a certificate nobody trusts yet. */
export async function certificatesCard(server) {
  const trusted = await api.get("/certificates");
  return card(
    {
      title: "Certificates",
      note: "Public authorities are trusted already. If a server uses a certificate from your company or one it made itself, add that here. It then counts for the model, the Git host, Confluence and Jira.",
    },
    trusted.length > 0 && table(COLUMNS, trusted.map(trustedRow)),
    addForms(server),
  );
}

async function trust(pem) {
  await api.post("/certificates", { pem });
  toast("Trusted.");
  await refresh();
}

function trustedRow(certificate) {
  const remove = action(async () => {
    const agreed = await confirm({
      question: `Stop trusting ${certificate.subject}?`,
      button: "Stop",
      isDanger: true,
    });
    if (!agreed) return;
    await api.delete(`/certificates/${certificate.id}`);
    await refresh();
  });
  return certificateRow(certificate, textButton("Remove", remove));
}

/** One certificate, so that a person can compare it with what their IT department says. */
const certificateRow = ({ subject, own, issuer, names, fingerprint, expires }, button) => html`
  <tr>
    <td class="wrap">
      <strong>${subject}</strong>
      <div class="small">${own ? "Its own authority" : `Issued by ${issuer}`}</div>
      ${names.length > 0 && html`<div class="small">For ${names.join(", ")}</div>`}
    </td>
    <td class="wrap"><code>${fingerprint}</code></td>
    <td class="nowrap">${fullDate(expires)}</td>
    <td>${button}</td>
  </tr>
`;

/** Two ways to add one: as text or a file, or read from the server itself. */
function addForms(server) {
  const text = html`<textarea class="code" placeholder="-----BEGIN CERTIFICATE-----"></textarea>`;
  const file = html`<input type="file" accept=".pem,.crt,.cer,.ca-bundle" />`;
  file.addEventListener("change", async () => {
    if (file.files[0]) text.value = await file.files[0].text();
  });

  const address = html`<input value=${server} placeholder="https://llm.example.com:8443" />`;
  const found = html`<div role="status"></div>`;
  const show = async () => {
    const chain = await api.post("/certificates/show", { url: address.value.trim() });
    fill(found, foundCertificates(chain));
  };
  if (server) show().catch(showError);

  return html`
    <div class="cols">
      <form onsubmit=${action(() => trust(text.value))}>
        <h3>Add a file or text</h3>
        ${labelled("PEM file", file)}
        ${labelled("Or paste it", text)}
        <p><button>Trust this certificate</button></p>
      </form>
      <form onsubmit=${action(show)}>
        <h3>Read it from a server</h3>
        ${labelled("Address", address)}
        <p><button>Show its certificate</button></p>
      </form>
    </div>
    ${found}
  `;
}

const foundCertificates = (chain) => [
  html`
    <p>
      ${"The server shows this. Compare the fingerprint with one you got another way, such as from your IT department, before you trust it. The authority is the better choice, since it still works after the server's certificate is renewed."}
    </p>
  `,
  table(
    COLUMNS,
    chain.map((certificate) =>
      certificateRow(
        certificate,
        html`
          <button type="button" onclick=${action(() => trust(certificate.pem))}>Trust</button>
        `,
      ),
    ),
  ),
];

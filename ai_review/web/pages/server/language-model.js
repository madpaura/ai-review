// The language model that every project uses: provider, address and key.
import { api } from "../../app/api.js";
import { secretField } from "../../components/form.js";
import { notice } from "../../components/layout.js";
import { fill, html } from "../../lib/dom.js";
import { certificatesCard } from "./certificates.js";
import { readAll, serverFields, serverForm } from "./server-form.js";

const USUAL_ADDRESSES = {
  anthropic: "https://api.anthropic.com",
  openai: "https://api.openai.com/v1",
  compatible: "", // a server of one's own has no usual address
};
const ONLY_CLAUDE = ["key_type", "fallback"];
const ONLY_OTHERS = ["price_input", "price_output"]; // the prices of Claude are known

export async function languageModelPage() {
  const saved = await api.get("/llm");
  const { provider, ...fields } = serverFields(saved);
  const keyNote = html`<span></span>`;
  const keyBox = html`<div></div>`;
  const certificates = html`<div id="certificates"></div>`;
  let key;

  // Each provider keeps its own model and address, so changing the choice never mixes them.
  const { model, base_url: address } = fields;
  const typed = {};
  let shown = saved.settings.provider;

  const showProvider = () => {
    const chosen = provider.input.value;
    if (chosen !== shown) {
      typed[shown] = { model: model.input.value, address: address.input.value };
      model.input.value = typed[chosen]?.model ?? "";
      address.input.value = typed[chosen]?.address ?? "";
      shown = chosen;
    }

    const isClaude = chosen === "anthropic";
    model.input.placeholder = isClaude ? saved.default_model : "";
    address.input.placeholder = USUAL_ADDRESSES[chosen];
    for (const name of ONLY_CLAUDE) fields[name].node.hidden = !isClaude;
    for (const name of ONLY_OTHERS) fields[name].node.hidden = isClaude;

    const keyState = saved.keys[chosen];
    key = secretField("Key", {
      isSaved: keyState === "saved",
      input: html`<input type="password" autocomplete="off" />`,
    });
    fill(keyBox, key.node);
    keyNote.textContent = describeKey(keyState, chosen);
  };
  provider.input.addEventListener("change", showProvider);
  showProvider();

  const save = () =>
    api.put("/llm", {
      settings: readAll({ provider, ...fields }),
      key: key.read()?.trim() ?? null,
    });

  /** Offers to look at a certificate that nobody trusts yet. */
  const offerCertificate = async ({ tls }) => {
    if (tls !== "unknown") return;
    const server = address.input.value || address.input.placeholder;
    const offer = await certificatesCard(server);
    const target = document.querySelector("#certificates"); // the page was read again since
    if (target) fill(target, offer);
  };

  return serverForm({
    title: "Language model",
    note: "Every project uses this. A project can still pick its own model, effort, budget and prompts.",
    content: [
      notice("", keyNote),
      html`
          <div class="fields">
            ${provider.node}${keyBox}${Object.values(fields).map(({ node }) => node)}
          </div>
        `,
    ],
    save,
    test: () => api.post("/llm/test"),
    afterTest: offerCertificate,
    below: certificates,
  });
}

function describeKey(state, provider) {
  if (state === "saved") return "A key is saved here, encrypted.";
  if (state === "environment") {
    return "Using the key from the server's environment. A key saved here takes its place.";
  }
  return provider === "compatible"
    ? "No key saved. Many self-hosted servers do not need one."
    : "No key yet. Reviews run with tools only until you add one.";
}

// The servers that turn pictures into text for the wiki.
import { api } from "../../app/api.js";
import { secretField } from "../../components/form.js";
import { html } from "../../lib/dom.js";
import { readAll, serverFields, serverForm } from "./server-form.js";

export async function picturesPage() {
  const saved = await api.get("/images");
  const fields = serverFields(saved);
  const visionKey = secretField("Key for the vision model, if it needs one", {
    isSaved: saved.keys.vision,
  });
  const doclingKey = secretField("Key for Docling, if it needs one", {
    isSaved: saved.keys.docling,
  });

  return serverForm({
    title: "Pictures",
    note: "Architecture drawings and other pictures in Confluence and Jira become text for the wiki. They are sent only to the servers you enter here, never to the language model that reviews code. draw.io diagrams need none of this.",
    content: html`
      <div class="fields">
        ${fields.base_url.node}
        ${fields.model.node}
        ${visionKey.node}
        ${fields.docling_url.node}
        ${doclingKey.node}
        ${fields.check_certificate.node}
        ${fields.price_input.node}
        ${fields.price_output.node}
      </div>
    `,
    save: () =>
      api.put("/images", {
        settings: readAll(fields),
        keys: { vision: visionKey.read(), docling: doclingKey.read() },
      }),
    test: () => api.post("/images/test"),
  });
}

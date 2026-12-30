// One document as the model reads it.
import { api } from "../../app/api.js";
import { projectAddress } from "../../app/places.js";
import { outsideLink } from "../../components/basics.js";
import { notice } from "../../components/layout.js";
import { html } from "../../lib/dom.js";
import { dateAndTime } from "../../lib/format.js";
import { originName, wikiStep } from "./shared.js";

export async function documentPage(place) {
  const { projectId, params } = place;
  const { title, kind, at, url, note, text } = await api.get(`/sources/${params.documentId}`);
  const listPath = kind === "upload" ? "files" : kind;
  place.trail = [
    wikiStep(projectId),
    { title: originName(kind), address: projectAddress(projectId, `wiki/${listPath}`) },
    { title },
  ];
  return [
    html`
      <p class="intro">
        As the model reads it. Read ${dateAndTime(at)}.${" "}
        ${url && outsideLink(url, `Open in ${originName(kind)}`)}
      </p>
    `,
    note && notice("care", note),
    html`<article class="card doc">${text}</article>`,
  ];
}

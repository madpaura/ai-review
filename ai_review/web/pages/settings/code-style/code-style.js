// "Code style": what is followed, where it comes from, and what the team sets itself.
import { api } from "../../../app/api.js";
import { refresh } from "../../../app/router.js";
import { button, segments } from "../../../components/basics.js";
import { saveBar } from "../../../components/form.js";
import { jobCard } from "../../../components/job-card.js";
import { card, notice } from "../../../components/layout.js";
import { action, toast } from "../../../lib/dialogs.js";
import { fill, html } from "../../../lib/dom.js";
import { dateAndTime, plural } from "../../../lib/format.js";
import { schemaFields } from "../schema-fields.js";
import { LANGUAGES } from "./conventions.js";
import { languageTable } from "./language-table.js";
import { lintRules } from "./lint-rules.js";
import { ownRules } from "./own-rules.js";

const NOTHING_LEARNED = { languages: {}, lint: {} };

export async function codeStyleSection(context) {
  const { id, isGroup, owner } = context;
  const style = owner.settings.style;
  // A group has no code to learn from.
  const answer = isGroup ? null : await api.get(`/projects/${id}/style`);
  const learned = answer && (answer.learned?.languages ? answer.learned : NOTHING_LEARNED);
  const job = answer?.job;
  const showJob = job && (job.active || job.state === "failed");

  const switches = schemaFields(context, context.section.fields);
  const conventions = conventionsCard(context, style, learned);
  const rules = ownRules(style.rules);
  const words = html`
    <textarea value=${style.words} placeholder=${WORDS_EXAMPLE}></textarea>
  `;
  const lint = lintRules(style, learned);

  const save = action(async () => {
    const settings = switches.read();
    Object.assign(settings.style, conventions.read(), lint.read(), {
      rules: rules.read(),
      words: words.value.trim(),
    });
    await context.save({ settings });
    await refresh();
    toast("Saved.");
  });

  return [
    showJob && jobCard(job),
    answer?.error && !showJob && notice("care", answer.error),
    html`
      <form class="style-page" data-guard onsubmit=${save}>
        ${card(
          {
            title: "Code style",
            note: "Your own style counts first, then the repository's config files, then what most of the existing code does. Reviews comment only on lines a change adds.",
            end: !isGroup && !job?.active && learnButton(id, answer),
          },
          html`<div class="fields">${switches.nodes}</div>`,
          answer && html`<p class="small">${whenLearned(answer)}</p>`,
        )}
        ${conventions.node}
        ${card(
          {
            title: "Your own rules",
            note: "Each is a pattern that new lines must not contain. No language model is needed.",
          },
          rules.nodes,
        )}
        ${card(
          {
            title: "Rules in plain words",
            note: "One per line. The language model holds each change against them and comments on what breaks one.",
          },
          words,
        )}
        ${lint.node}
        ${saveBar()}
      </form>
    `,
  ];
}

const WORDS_EXAMPLE =
  "Every public function has a comment that says what it returns.\nError codes are negative errno values.";

function learnButton(projectId, { at }) {
  const learn = action(async () => {
    await api.post(`/projects/${projectId}/style/learn`);
    await refresh();
    toast("Reading the code.");
  });
  return button(at ? "Learn again" : "Learn now", { icon: "retry", onclick: learn });
}

const whenLearned = ({ at, sha, learned }) =>
  at && learned?.languages
    ? `Learned from commit ${sha}, ${dateAndTime(at)}. It stays like this until you learn again.`
    : "Nothing is learned yet. The first review does it, or start it here.";

// ---- the conventions, one language at a time ---------------------------------------------------

let lastLanguage = ""; // stays when the page is drawn again

function conventionsCard(context, style, learned) {
  const foundIn = (language) => learned?.languages[language.name];
  const tables = Object.fromEntries(
    LANGUAGES.map((language) => [
      language.name,
      languageTable(language, style[language.name], foundIn(language), learned !== null),
    ]),
  );

  const body = html`<div></div>`;
  const show = (language) =>
    fill(
      body,
      html`<p class="small pad">${describeLanguage(context, language, learned)}</p>`,
      tables[language].nodes,
    );
  const choose = (language) => {
    lastLanguage = language;
    show(language);
  };

  // Those the project uses come first, and the one with the most files is open.
  const isFound = (language) => Boolean(foundIn(language));
  const sorted = [...LANGUAGES].sort((a, b) => isFound(b) - isFound(a));
  const largest = LANGUAGES.filter(isFound).sort((a, b) => foundIn(b).files - foundIn(a).files)[0];
  const first = lastLanguage || (largest ?? LANGUAGES[0]).name;
  show(first);

  const choices = sorted.map(({ name, title }) => ({ value: name, text: title }));
  const node = card(
    {
      title: "Conventions",
      end: segments("Language", choices, first, choose),
      isFlush: true,
    },
    body,
  );
  const read = () =>
    Object.fromEntries(Object.entries(tables).map(([language, one]) => [language, one.read()]));
  return { node, read };
}

function describeLanguage({ owner, groupName, groupValues }, language, learned) {
  const found = learned?.languages[language];
  const path = `style.${language}`;
  const isFromGroup = path in groupValues && !owner.own.includes(path);
  return [
    found &&
      `Read ${found.read} of ${plural(found.files, "file")}, those the team changes most first.`,
    learned && !found && "Not enough of this language here to learn from.",
    isFromGroup && `From ${groupName}. A change sets it for this project alone.`,
  ]
    .filter(Boolean)
    .join(" ");
}

// The conventions of one language: what the existing code does, and what the team sets itself.
import { textButton } from "../../../components/basics.js";
import { table } from "../../../components/table.js";
import { codeBlock } from "../../../lib/code.js";
import { html } from "../../../lib/dom.js";
import { styleChoice } from "./choice.js";
import { conventionsOf, describeValue, NAMING_STYLES } from "./conventions.js";

const MOST_EXCEPTIONS = 3;

// Shares are rounded down, so 99.9% never reads as 100%.
const wholePercent = (share) => `${Math.floor(100 * share)}%`;

/**
 * `own` is what the team set for this language. `learned` is what was found in the code, or
 * undefined if too little of the language is there. `hasLearned` is false for a group, which has
 * no code. Gives `{ nodes, read }`.
 */
export function languageTable(language, own, learned, hasLearned) {
  const conventions = conventionsOf(language.name).map((convention) => ({
    convention,
    choice: conventionChoice(convention, own, hasLearned),
  }));
  const layout = layoutChoice(language, own, learned, hasLearned);

  const columns = ["Convention", hasLearned && "What was found", "Your style"].filter(Boolean);
  const rows = conventions.map(
    ({ convention, choice }) => html`
      <tr>
        <td><strong>${convention.title}</strong></td>
        ${hasLearned && html`<td>${whatWasFound(convention, learned)}</td>`}
        <td>${choice.node}</td>
      </tr>
    `,
  );
  const layoutRow = html`
    <tr>
      <td><strong>Layout</strong><div class="small">Braces, spaces, line breaks</div></td>
      ${hasLearned && html`<td>${foundLayout(learned)}</td>`}
      <td>${layout.choice.node}</td>
    </tr>
  `;

  const read = () => {
    const off = conventions
      .filter(({ choice }) => choice.isOff())
      .map(({ convention }) => convention.name);
    const values = conventions.map(({ convention, choice }) => [
      convention.name,
      convention.isNumber ? Number(choice.read()) || 0 : choice.read(),
    ]);
    return {
      ...Object.fromEntries(values),
      config: layout.choice.read(),
      off: layout.choice.isOff() ? [...off, "format"] : off,
    };
  };

  const formatter = learned?.formatter;
  const nodes = [
    table(columns, [...rows, layoutRow]),
    html`
      <div class="pad">
        ${layout.editor}
        ${
          formatter?.config &&
          html`
            <details>
              <summary>Learned ${language.formatterFile}</summary>
              ${codeBlock(formatter.config)}
            </details>
          `
        }
      </div>
    `,
  ];
  return { nodes, read };
}

// ---- what was found ----------------------------------------------------------------------------

const small = (...content) => html`<div class="small">${content}</div>`;
const tooLittle = () => html`<span class="small">Too little to tell</span>`;

/** The repository's own files count first, then what most of the code does. */
function whatWasFound(convention, learned) {
  if (!learned) return tooLittle();
  const { name } = convention;
  const inRepository = learned.repository?.[name];
  const inCode = learned.values?.[name];
  const mixed = learned.mixed?.[name];
  const exceptions = !inRepository && inCode?.against?.length > 0 && inCode.against;
  return [
    foundValue(convention, { learned, inRepository, inCode, mixed }),
    exceptions &&
      html`
        <div class="small wrap">
          Exceptions: ${exceptions.slice(0, MOST_EXCEPTIONS).join(", ")}
        </div>
      `,
  ];
}

function foundValue(convention, { learned, inRepository, inCode, mixed }) {
  const inWords = (value) => describeValue(convention, value);
  const files = learned.defined || [];

  if (inRepository) return [html`<code>${inWords(inRepository)}</code>`, small(files.join(", "))];
  if (learned.names_elsewhere && convention.isNaming) {
    const checker = files.find((file) => /tidy|toml/.test(file)) || "another tool";
    return small(`Checked by ${checker}`);
  }
  if (inCode) {
    const { value, share, seen } = inCode;
    const support = `Existing code, ${wholePercent(share)} of ${seen.toLocaleString()}`;
    return [html`<code>${inWords(value)}</code>`, small(support)];
  }
  if (mixed) {
    const { value, share, seen } = mixed;
    const most = `Mostly ${inWords(value)}, ${wholePercent(share)} of ${seen.toLocaleString()}.`;
    return [html`<span>Mixed</span>`, small(`${most} Too mixed for a rule.`)];
  }
  return tooLittle();
}

function foundLayout(learned) {
  if (learned?.native) {
    return [html`<code>${learned.defined[0]}</code>`, small("In the repository")];
  }
  if (!learned?.formatter) return tooLittle();
  const { use: isUsed, fit } = learned.formatter;
  return isUsed
    ? [
        "Learned settings",
        small(`They keep ${(100 * fit).toFixed(0)}% of the existing lines as they are.`),
      ]
    : [
        "Not checked",
        small(
          `The best settings would still change ${(100 - 100 * fit).toFixed(0)}% of the existing lines, so they would only cause noise.`,
        ),
      ];
}

// ---- what the team sets ------------------------------------------------------------------------

function conventionChoice(convention, own, hasLearned) {
  const { name, title, isNaming, isNumber, options } = convention;
  const value = own[name] || "";
  const namingOptions = NAMING_STYLES.map((style) => ({ value: style, text: style }));
  return styleChoice({
    label: `Your style: ${title}`,
    value,
    isOff: own.off.includes(name),
    options: isNaming ? namingOptions : (options ?? []),
    own: (isNaming && ownPattern(title, value)) || (isNumber && ownLimit(title, value)),
    hasLearned,
  });
}

function ownPattern(title, value) {
  const isPattern = !NAMING_STYLES.includes(value);
  const node = html`
    <input
      class="code"
      value=${isPattern ? value : ""}
      placeholder="g_{snake_case} or /^x_/"
      aria-label="${title}, own pattern"
      spellcheck="false"
    />
  `;
  return ownValue("Own pattern", node);
}

const ownLimit = (title, value) =>
  ownValue(
    "Own limit",
    html`
      <input type="number" min="20" max="500" value=${value} aria-label="${title}, characters" />
    `,
  );

const ownValue = (text, node) => ({
  text,
  node,
  focus: () => node.focus(),
  read: () => node.value.trim(),
});

/** The layout is set as a whole, with the formatter's own configuration file. */
function layoutChoice({ formatterFile }, own, learned, hasLearned) {
  const learnedConfig = learned?.formatter?.config;
  const text = html`
    <textarea
      class="code tall"
      value=${own.config}
      aria-label="Your ${formatterFile}"
      spellcheck="false"
    ></textarea>
  `;
  const startFromLearned = () => {
    text.value = learnedConfig;
    text.dispatchEvent(new Event("input", { bubbles: true })); // counts as typed, so it can be saved
  };
  const editor = html`
    <div class="own-file">
      <p class="small">
        Paste a whole ${formatterFile}.${" "}
        ${
          learned?.formatter &&
          textButton("Start from the learned settings", startFromLearned, { isSmall: true })
        }
      </p>
      ${text}
    </div>
  `;

  const choice = styleChoice({
    label: "Your style: Layout",
    value: own.config && OWN_FILE,
    isOff: own.off.includes("format"),
    options: [],
    own: {
      text: `Own ${formatterFile}`,
      focus: () => text.focus(),
      read: () => text.value.trim(),
    },
    hasLearned,
  });
  const showEditor = () => (editor.hidden = !choice.isOwn());
  choice.node.addEventListener("change", showEditor);
  showEditor();
  return { choice, editor };
}

const OWN_FILE = "a file"; // any text that is not one of the options

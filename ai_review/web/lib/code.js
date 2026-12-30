// Code with colours, and a button to copy it.
import { copyText } from "./dialogs.js";
import { html } from "./dom.js";
import { icon } from "./icons.js";

const KEYWORDS =
  "if|else|for|while|do|return|break|continue|switch|case|default|struct|union|enum|typedef|static|" +
  "const|volatile|extern|inline|sizeof|goto|void|int|char|float|double|long|short|unsigned|signed|" +
  "bool|u?int(?:8|16|32|64)_t|size_t|def|class|import|from|as|with|try|except|finally|raise|lambda|" +
  "None|True|False|not|and|or|in|is|function|let|var|new|await|async|export|null|true|false|" +
  "undefined|public|private|protected|namespace|template|using|auto|nullptr|this|throw|catch";

// The same few patterns for every language: enough to read a short example, not a real parser.
// The name of each group is the end of its CSS class.
const TOKENS = new RegExp(
  [
    // Comments. A # starts one too, unless it is a preprocessor line.
    /(?<comment>\/\*[\s\S]*?\*\/|\/\/[^\n]*|(?<![\w&])#(?!\s*(?:include|define|if|ifdef|ifndef|endif|else|elif|pragma|undef)\b)[^\n]*)/,
    /(?<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')/,
    /\b(?<number>0x[\da-fA-F]+|\d[\d.]*[uUlLfF]*)\b/,
    new RegExp(`\\b(?<keyword>${KEYWORDS})\\b`),
    /\b(?<function>[A-Za-z_]\w*)(?=\()/,
  ]
    .map((pattern) => pattern.source)
    .join("|"),
  "g",
);

function highlight(text) {
  const parts = [];
  let end = 0;
  for (const match of text.matchAll(TOKENS)) {
    const [kind] = Object.entries(match.groups).find(([, found]) => found !== undefined);
    parts.push(text.slice(end, match.index));
    parts.push(html`<span class="code-${kind}">${match[0]}</span>`);
    end = match.index + match[0].length;
  }
  return [...parts, text.slice(end)];
}

export const codeBlock = (text, { canCopy = true } = {}) => html`
  <div class="codebox">
    <pre tabindex="0"><code>${highlight(text)}</code></pre>
    ${
      canCopy &&
      html`<button
        type="button"
        class="ghost"
        aria-label="Copy this code"
        title="Copy"
        onclick=${() => copyText(text)}
      >${icon("copy")}</button>`
    }
  </div>
`;

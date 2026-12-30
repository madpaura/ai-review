// The languages and conventions that ai-review can learn and check.

export const LANGUAGES = [
  { name: "c", title: "C", formatterFile: ".clang-format" },
  { name: "cpp", title: "C++", formatterFile: ".clang-format" },
  { name: "python", title: "Python", formatterFile: "ruff.toml" },
  { name: "javascript", title: "JavaScript, TypeScript", formatterFile: "biome.json" },
];

/** The naming styles the server knows. Anything else is a pattern of the team's own. */
export const NAMING_STYLES = [
  "snake_case",
  "camelCase",
  "PascalCase",
  "UPPER_CASE",
  "Module_PascalCase",
];

const spaces = (count) => ({ value: String(count), text: `${count} spaces` });

/** Those without `languages` are for all of them. */
const CONVENTIONS = [
  {
    name: "indent",
    title: "Indentation",
    options: [{ value: "tab", text: "Tabs" }, ...[2, 3, 4, 8].map(spaces)],
  },
  { name: "line_length", title: "Line length", isNumber: true },
  {
    name: "quotes",
    title: "Quotes",
    options: [
      { value: "single", text: "Single" },
      { value: "double", text: "Double" },
    ],
    languages: ["python", "javascript"],
  },
  { name: "functions", title: "Functions", isNaming: true },
  { name: "types", title: "Types", isNaming: true },
  { name: "tags", title: "Struct, union and enum tags", isNaming: true, languages: ["c"] },
  { name: "variables", title: "Variables and parameters", isNaming: true },
  { name: "globals", title: "Global variables", isNaming: true, languages: ["c", "cpp"] },
  {
    name: "constants",
    title: "Macros and enum values",
    isNaming: true,
    languages: ["c", "cpp"],
  },
];

export const conventionsOf = (language) =>
  CONVENTIONS.filter(({ languages }) => !languages || languages.includes(language));

/** A value in words, such as "4 spaces". Names of styles stay as they are. */
export function describeValue({ name, options }, value) {
  if (name === "line_length") return `${value} characters`;
  return options?.find((option) => option.value === String(value))?.text ?? value;
}

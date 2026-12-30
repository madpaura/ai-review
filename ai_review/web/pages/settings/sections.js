// The settings pages of a project or a group, in the order they are listed.
//
// A page without `fields` shows every field that the server's schema has in the section of the same
// name, except those that another page lists. So a new option on the server needs no work here.

const CONNECTIONS = [
  { name: "host", title: "Git repo", icon: "branch" },
  { name: "webhook", title: "Webhook", icon: "webhook" },
  {
    name: "confluence",
    title: "Confluence",
    icon: "wiki",
    fields: ["knowledge.confluence_url", "knowledge.confluence_rate"],
  },
  {
    name: "jira",
    title: "Jira",
    icon: "check",
    fields: ["knowledge.jira_url", "knowledge.jira_rate"],
  },
  {
    name: "model",
    title: "Language model",
    icon: "spark",
    fields: ["review.ai", "review.model", "review.effort", "monthly_budget_usd"],
  },
];

const REVIEWS = [
  {
    name: "review",
    title: "What to review and post",
    icon: "reviews",
    about: "What to post, guidelines, chat name, ignored paths",
  },
  {
    name: "comments",
    title: "Comments and summary",
    icon: "chat",
    about: "Length, tone, code examples, parts of the summary",
  },
  {
    name: "features",
    title: "Optional features",
    icon: "plus",
    about: "Silent mode, descriptions, noise control, group settings",
  },
  {
    name: "gate",
    title: "Merge gate",
    icon: "gate",
    about: "When a pull request passes or fails",
  },
  { name: "checks", title: "Checks", icon: "check", about: "Which tools run" },
  {
    name: "style",
    title: "Code style",
    icon: "file",
    about: "Learned from your code, or set by you: names, layout, own rules",
    fields: ["checks.style", "style.from_code"],
  },
  {
    name: "build",
    title: "Build, tests and leak checks",
    icon: "hammer",
    about: "Commands to build, test and look for leaks",
  },
  {
    name: "embedded",
    title: "Embedded memory fitment",
    icon: "chip",
    about: "ITCM and DTCM use, stack, growth limits",
  },
  {
    name: "firmware",
    title: "Interrupts, tasks and DMA",
    icon: "activity",
    about: "Names of your handlers, tasks, locks and DMA functions",
  },
  {
    name: "knowledge",
    title: "Wiki updates",
    icon: "wiki",
    about: "How often it updates, and how much it reads",
  },
  {
    name: "sandbox",
    title: "Container",
    icon: "projects",
    about: "Image, processor and memory limits",
  },
  { name: "prompts", title: "Prompts", icon: "edit", about: "What the model is told" },
  {
    name: "custom",
    title: "Other tools",
    icon: "settings",
    about: "Your own analyzers",
    fields: ["custom"],
  },
];

const GENERAL = {
  name: "general",
  title: "General",
  icon: "box",
  about: "Name, group, on or off, clear reviews, delete",
};

/** The pages in the parts of the list. */
export const PROJECT_PARTS = [
  { title: "Project", sections: [GENERAL] },
  { title: "Connections", sections: CONNECTIONS },
  { title: "Reviews", sections: REVIEWS },
];

/** A group has no repository of its own, so of the connections only the model is left. */
export const GROUP_PARTS = [
  { title: "Group", sections: [GENERAL] },
  { title: "Model", sections: CONNECTIONS.filter(({ name }) => name === "model") },
  { title: "Reviews", sections: REVIEWS },
];

const sectionsOf = (parts) => parts.flatMap(({ sections }) => sections);
export const PROJECT_SECTIONS = sectionsOf(PROJECT_PARTS);
export const GROUP_SECTIONS = sectionsOf(GROUP_PARTS);

const listedFields = new Set(PROJECT_SECTIONS.flatMap(({ fields }) => fields ?? []));

/** The fields of one page, as "section.name", or "name" for those at the top of the schema. */
export function fieldsOf(section, schema) {
  if (section.fields) return section.fields;
  return Object.keys(schema.section(section.name).properties)
    .map((name) => `${section.name}.${name}`)
    .filter((path) => !listedFields.has(path));
}

# The dashboard

Plain JavaScript modules and CSS. There is no build step: the browser loads the files as they are here, so you edit one and reload the page.

## Where to find things

| Folder | Holds |
|---|---|
| `app.js`, `index.html` | the start |
| `app/` | what is always there: the list of addresses, the sidebar, the header, the finder, sign-in, and the calls to the server |
| `pages/` | one file or folder for each page |
| `components/` | parts that several pages use: buttons, cards, tables, form fields, a job with its log |
| `lib/` | tools that know nothing about ai-review: markup, dates, dialogs, charts, icons |
| `styles/` | the CSS, one file for each kind of thing |
| `fonts/`, `vendor/` | files from others, with their licenses |

A file uses only its own folder and the ones below it in this order: `pages`, `components`, `lib`. All of them may use `app/`, except `lib/`.

To find the code of a page, look up its address in `app/routes.js`. `#/projects/3/wiki` is `/projects/:projectId/wiki` there, and that line names `wikiPage` from `pages/wiki/wiki.js`.

## How a page works

A page is a function. It gets the place it is shown for, asks the server for what it needs, and returns what to show:

```js
export async function reviewsPage(place) {
  const { runs } = await api.get(`/runs?${scopeQuery(place)}`);
  return card({ title: "Reviews" }, runs.map(reviewRow));
}
```

The place holds the ids from the address (`projectId`, `groupId`, `params`), and its `query`. A page can set `place.trail` and `place.actions`, which the header shows. `app/router.js` calls the page, shows the loading shapes while it waits, and shows the message if it fails. After a change, call `refresh()` to draw the page again with new data.

## Markup

`html` from `lib/dom.js` turns markup into DOM nodes:

```js
html`<button class="main" onclick=${save}>Save ${name}</button>`;
```

- A value is never read as HTML, so text from a pull request cannot run as code. Keep it that way and do not use `innerHTML`.
- `null`, `undefined` and `false` show nothing, so `${isAdmin() && deleteButton}` works. For classes use `classNames("card", isOpen && "open")`.
- Spaces next to a line break are dropped. Write `${" "}` where one is needed.
- `style="..."` does not work, because the server's Content-Security-Policy forbids it. Add a class.

Behind it is [htm](https://github.com/developit/htm) 3.1.1, one small file in `vendor/`.

## Common changes

- **A new page:** write its function under `pages/`, add a line to `app/routes.js`, and for a tab or a sidebar entry one to `app/places.js`.
- **A new setting:** add the field in `ai_review/schema.py`. It gets an input by itself. Put it on a page in `pages/settings/sections.js` and give it a name in `pages/settings/labels.js`.
- **A colour:** `styles/tokens.css`, for light and dark.
- **A new stylesheet:** add it to `index.html`. The order there counts.

## Names

- What returns something to show is named after it: `card`, `reviewRow`, `overviewPage`.
- What does something starts with a verb: `openFinder`, `startReview`.
- What is true or false starts with `is`, `has` or `can`.

`tests/test_web_files.py` finds a wrong import or a missing stylesheet. To format the files, run `npx prettier --write "ai_review/web/**/*.js"` from the repository. The settings are in `.prettierrc.json`.

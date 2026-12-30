# ai-review

Self-hosted code review for GitHub, Bitbucket Cloud and Bitbucket Data Center. It reviews each pull request in a container made for that project, comments on the changed lines, answers questions in the comments, and reports a pass or fail status.

![Overview](docs/overview.png)

## Try it without any account

Needs Docker, Python 3.12 or newer, and git.

```bash
docker build -t ai-review/analyzer analyzer
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python tests/demo.py                          # http://localhost:8080, admin / demo-password
```

The demo reviews a small Cortex-M7 firmware with planted defects. The containers, tools and memory numbers are real. The Git host is simulated and the AI answers come from a script.

## Install

1. `cp .env.example .env` and fill it in.
2. `sudo mkdir -p /var/lib/ai-review`
3. `docker compose build analyzer && docker compose up -d --build`
4. Put a TLS proxy in front of port 8080, so that Git hosts can reach `https://your-address/hooks/...`.
5. Sign in as `admin` and set the language model under **Server settings**.
6. Choose **Projects, Add project**, then add the webhook it shows you to the repository.

To update, pull and run step 3 again. Existing projects, logins and reviews are kept.

### Everything, groups and projects

![Projects](docs/projects.png)

The dashboard has three levels: all projects, a group, and a project. Each has its own overview with statistics and its own list of reviews. A group holds projects that belong together, such as those of one team. Add one under **Projects**, and choose a project's group under its **Settings, General**. Deleting a group keeps its projects.

The sidebar lists every group and project, with a red dot where the last review failed or asks for changes, and the tabs show the pages of the one you are in. Press Ctrl+K or `/` and type a few letters to jump to any project, page or setting, such as `flash jira`, or to start a review. `J` and `K` move through a list, Enter opens the row, and `?` shows every key. The buttons at the bottom of the sidebar switch between light, dark and what your computer uses. A project's **Settings** starts with a list of its connections and which ones still need something.

| To | Do |
|---|---|
| Delete a project | **Delete** in the **Projects** list, or **Settings, General**. Its settings, reviews, wiki and statistics go. The repository is not touched |
| Clear a project's reviews | **Clear reviews** on its **Reviews** page. Settings, wiki, preferences and model costs stay. The next review of an open pull request may repeat comments that are already there |

### Settings in the dashboard

![Settings](docs/settings.png)

| Where | What |
|---|---|
| **Server settings** | Model provider, key, model and server address. A Claude key saved here takes the place of `ANTHROPIC_API_KEY` |
| **Server settings, Pictures** | The vision model that turns pictures into text, and an optional Docling server. See [Diagrams and pictures](#diagrams-and-pictures) |
| **Server settings, Certificates** | Certificates of your own servers. See below |
| Project, **Git repo** | The HTTPS clone URL and a token. The host, the repository and the API address follow from the URL |
| Project, **Webhook** | Address, secret, events, and when the last event arrived |
| Project, **Confluence** | Address and login. Pages are picked on the **Wiki** page |
| Project, **Jira** | Address and login, separate from Confluence |
| Project, **Language model** | Model, effort and monthly budget, where they differ from the server's |
| Project, **What to review and post** | Guidelines, chat name, and what to post |
| Project, **Prompts** | The text the model gets for reviewing, double-checking, chat and wiki writing. **Try on a pull request** shows the result in the dashboard and posts nothing |

**Save and test** on each connection's page tries that connection alone. Keys and tokens are stored encrypted with `AI_REVIEW_SECRET_KEY` and are never sent back to the browser. `.env` holds only what the server needs to start.

### Servers with a company or self-signed certificate

Public authorities and those installed in the container are trusted. For any other server, **Save and test** says what is wrong with its certificate:

| Message | What to do |
|---|---|
| From an authority that ai-review does not know | Add the authority's certificate under **Server settings, Certificates**. It then counts for the model, Git, Confluence and Jira |
| Made for another name | Use the name in the certificate as the address |
| The server does not use encryption | Start the address with `http://` |
| Out of date | Renew it on the server |

**Check the server's certificate** can be turned off for the model server alone. Without it, another machine on the network could read the key and the code.

### Models

| Provider | Uses | Notes |
|---|---|---|
| Claude | Messages API | The default. Costs are estimated from built-in prices |
| OpenAI | Responses API | Pick this for OpenAI's own models |
| OpenAI-compatible server | Chat Completions | vLLM, Ollama, LM Studio, LiteLLM, OpenRouter and others |

- The model must support tool calls. For vLLM, start the server with `--enable-auto-tool-choice` and a `--tool-call-parser`. The connection test sends a tool, so it reports a server that refuses them.
- Reviews send large prompts. Use a model with at least 128K tokens of context and set the server to allow it (Ollama's default is much smaller), or lower **Lines to review** in the project.
- For a model on the same machine as Docker, use `http://host.docker.internal:PORT/v1`, not `localhost`.
- Enter the prices to get costs and to make the monthly budget work. Without them, usage counts as free.
- If a server refuses a reasoning effort or a JSON schema, the review goes on without it. An answer that does not fit the expected format gets one more try.

### Access each host needs

| Host | Credential | Permissions |
|---|---|---|
| GitHub | Fine-grained token | Contents: read. Pull requests, Issues and Commit statuses: read and write |
| Bitbucket Cloud | Repository access token, or an Atlassian API token entered as `email:token` | Repositories: read. Pull requests: write |
| Bitbucket Data Center | HTTP access token for the repository | Repository write (needed for build status) |

### Signing in to Confluence and Jira

An address that opens in your browser can still answer ai-review with 401, because the browser is already signed in and ai-review is not. What it needs depends on the server:

| Server | Email or user name | Token |
|---|---|---|
| Cloud (`*.atlassian.net`) | Email of the Atlassian account | API token from id.atlassian.com, with or without scopes |
| Your own Jira 8.14 or later, Confluence 7.9 or later | Leave empty | [Personal access token](https://confluence.atlassian.com/enterprise/using-personal-access-tokens-1026032365.html) made in that product. A Jira token does not work in Confluence, and the other way round |
| Older servers | User name | Its password |

If a single sign-on service stands in front of the server, it must let calls to `/rest/` through.

Use a separate bot account, so comments do not appear under a person's name. To block merging, make the `ai-review` status required in the host's branch rules.

## What a review does

1. Fetches the change and brings the code graph up to date with the base branch.
2. **Static container:** lint, style, static analysis and security checks. No code from the pull request runs here.
3. **Dynamic container:** build, tests, coverage, valgrind and the firmware memory check. It is separate, so code under test cannot alter the static results.
4. Collects context: callers and callees from the graph, the best-matching wiki pages, every wiki rule, Jira tickets named in the title, branch or description, and team preferences.
5. The model reviews the change and can look up code, symbols and wiki pages. A second pass tries to disprove each finding, and only those that survive are posted.
6. Posts inline comments and one summary that is edited on later pushes. Findings that are gone get a "Fixed" reply. Nothing is posted twice.

| Area | What is covered |
|---|---|
| Lint and style | ruff, biome, shellcheck, hadolint, yamllint, clang-format, naming and layout [learned from your code or set by you](#code-style) |
| Static analysis | cppcheck (optional MISRA), clang-tidy (again with the real flags after a build), complexity that the change adds, callers left behind by a changed signature |
| What a change takes away | Checks, locks, alignment, `volatile` and cache calls that were there before and are still needed |
| Security | semgrep with the rules in `analyzer/review_analyzer/rules` and your own in `.semgrep/`, bandit, committed secrets, vulnerable dependencies (osv.dev) |
| Memory | Allocations used without a check, leaks on early returns, use after free and double free, also for the allocators of Zephyr, FreeRTOS and RT-Thread and your own. cppcheck and clang analyzer on the source, valgrind on your programs, AddressSanitizer and UBSan output from your tests |
| Embedded | ITCM, DTCM, RAM and flash use against the base branch, placement plan, worst-case stack (for Zephyr of each thread and of interrupts), DMA buffers in DTCM, blocking calls in interrupts or under a spinlock, returns with a lock held |
| Interrupts and tasks | Lost updates, torn 64-bit values and missing `volatile` in data shared between interrupts, RTOS tasks and the main loop |
| Cache and DMA | Missing cache clean or invalidate, shared cache lines, missing barriers, DMA buffers on the stack |
| Requirements | Each requirement in the linked ticket marked met, partial, missing or unclear |
| Whole change | Risk, review time, suggested reviewers, missing tests, size limit, conflict markers, large binaries |
| Anything else | Any command that writes SARIF, set under **Other tools** |

## Chat

Reply in a finding's thread, or write `@ai-review` and a question anywhere in the pull request. `@help` lists every command:

| Command | What it does |
|---|---|
| `agree`, or a reply such as "good catch" | Keeps the comment as knowledge for later reviews |
| `dismiss <reason>` | Closes the finding and remembers the reason |
| `ignore rule <reason>` | Stops that rule for this project |
| `@ai-review review` | Reviews the latest commit now |
| `@ai-review remember <preference>` | Teaches a preference |
| `@ai-review pause`, `@ai-review resume` | Turns automatic reviews of this pull request off and on |

A like on a comment counts as agreement too. Hosts send no event for likes, so they are read at the next review and when the pull request closes. This works on GitHub and Bitbucket Data Center. Bitbucket Cloud has [no API for likes](https://jira.atlassian.com/browse/BCLOUD-21086), so reply "agreed" there. What was learned is listed under **Team preferences**, where an administrator can remove it.

Only repository members can use the chat, and only their likes count. On Bitbucket the events do not say who is a member, so in public repositories list people under **Maintainers**.

## Length and tone

A comment is at most two lines of text (about 220 characters), plus a code example. The full text of a finding stays in the dashboard. Under **Settings**, **Comments and summary**, an administrator sets the length and tone of comments, the length of the summary and which parts it has.

## Code style

Reviews hold new lines in C, C++, Python, JavaScript and TypeScript against a style. For each convention the first of these that says something counts:

1. **Your own style**, set by an administrator under **Settings**, **Code style**, for a project or a group.
2. **The repository's config files**: `.clang-format`, `ruff.toml`, `biome.json`, `.editorconfig`, and the settings of Black and Prettier. If `.clang-tidy` or ruff already checks names, learned names stay out of the way.
3. **The existing code.** When a project is added, or at its next review, ai-review reads up to 300 files per language, starting with those the team changes most, and keeps the result as a template. It uses no language model. The template stays the same until someone presses **Learn again**.

What is learned: indentation, line length, quotes, the naming of functions, types, variables, globals and macros, and settings for the formatter. A convention counts only if at least 90% of the code follows it. Formatter settings count only if they leave at least 95% of the existing lines as they are. Lint rules of low severity that 30% of the files break are left out, unless the repository configures that linter. The page shows all of this with the numbers behind it, and each part can be changed or turned off.

Your own style can hold:

| Part | Example |
|---|---|
| A naming style | `snake_case`, `g_{snake_case}`, `{snake_case}_t`, or a regular expression such as `/^drv_/` |
| A whole formatter file | The text of a `.clang-format`, `ruff.toml` or `biome.json`. The learned one can be the start |
| Patterns that new code must not contain | `\bprintf\(` with the comment "Use LOG_INF instead." |
| Rules in plain words | "Error codes are negative errno values." The language model checks these |

A break of your own style gets a comment of its own, of low severity. A break of a learned or repository style is only listed in the summary. Names that the code used before the change, such as a vendor's callbacks, are left alone.

## Optional features

Each has its own switch under **Settings**, **Optional features**, for a project or for a whole group.

| Feature | Default | What it does |
|---|---|---|
| Follow the group's settings | On | A group has settings of its own. Projects follow them, and a value set on a project wins. Connections and logins stay with each project. A project that leaves its group keeps the settings it has |
| Silent mode | Off, offered when you add a project | Reviews show only in the dashboard. Nothing is posted, and comments get no answer. If the `ai-review` status is required for merging, turn silent mode off first, since no status is sent. Once it is off, the next review posts what is open |
| What changed since the last review | On | One line in the summary: how many findings are fixed, new and still open |
| Write the title and description | Off | Adds a description below the author's text and updates it on each review. The title changes only if it says nothing, such as a branch name, and ticket keys stay. Needs the language model |
| Suggest silencing noisy rules | On | Lists rules with at least 5 dismissals in 90 days that were dismissed at least 4 times out of 5. An administrator silences or keeps each one under **Team preferences** |

## Embedded projects

Turn on **Embedded memory fitment**, then set the firmware build command and the ELF path. Memory regions come from the linker script's `MEMORY` block, or from **Regions** if you do not use GNU ld.

- The build must find `arm-none-eabi-gcc` through `PATH`. A wrapper adds `-g -fcallgraph-info=su`, which gives source lines and stack use.
- The placement plan uses interrupt call paths and names. Give it a CSV of `symbol,cycles` from a target run under **Cycle profile** to use measurements instead.
- With Zephyr, set the ELF to `build/zephyr/zephyr.elf`. The regions come from the `linker.cmd` that the build writes next to it.
- Stack depth leaves out calls through function pointers and into prebuilt libraries. It names the library calls it skipped.

### Shared data and DMA

These two checks read the source, so they need no firmware build. They cover Cortex-M and Cortex-R and run on every C and C++ change. A finding is posted only if the change touches one side of the problem.

- **Interrupts** are found by name (`X_IRQHandler`, `HAL_..._Callback`), by attribute or pragma (`interrupt("FIQ")`, `__irq`, `#pragma INTERRUPT`), and by registration (`XScuGic_Connect`, `NVIC_SetVector`, `IRQ_CONNECT`). **Tasks** come from FreeRTOS, CMSIS-RTOS, Zephyr, ThreadX, uC/OS, RT-Thread and pthread calls. In Zephyr drivers, `dev->data` is followed as shared data, and interrupt handlers, work items, DMA and timer callbacks and the functions of a driver's API table are told apart.
- On Cortex-R, IRQ and FIQ are separate: turning off IRQ does not protect data that a FIQ handler changes. If several cores share memory, turn on **Several cores share memory**. Leave it off for lockstep cores.
- Cache rules run only for a core with a data cache. CMSIS, Xilinx, TI Hercules and Zephyr cache calls are known, as are the CP15 instructions in your own assembly helpers.
- Enter your own names under **Interrupts, tasks and DMA**: handlers, lock pairs, DMA start functions, cache functions and non-cacheable sections.

The checks stay silent when they cannot tell. They do not follow calls through function pointers, C++ class members, function-like macros, array elements at a variable index, handlers entered only from assembly, or one interrupt preempting another. They do not read the MPU setup, so name your non-cacheable sections.

## A container per project

Each run gets new containers with no network, no credentials, a read-only system, no privileges, and CPU, memory and process limits. For another toolchain, build your own image and enter it under **Container image**:

```dockerfile
FROM ai-review/analyzer:latest
USER root
COPY my-toolchain /opt/my-toolchain
ENV PATH=/opt/my-toolchain/bin:$PATH
USER 10001
```

The containers have no network, so dependencies must be in the image or the repository. Submodules and Git LFS files are not fetched.

## Wiki and graph

The **wiki** is written by the model from uploads (PDF, Word, draw.io, HTML, Markdown, text) and from what you pick in Confluence and Jira. It holds no source code: the code graph covers that. Reviews read the wiki and never change it.

![Picking in Confluence](docs/wiki-confluence.png)

1. On the project's **Wiki** page, open **Confluence**, **Jira** or **Files**. Confluence shows its spaces and pages as a tree. Jira shows projects, epics and issues, or takes a query. Tick a space, a subtree or a single page and press **Add to wiki**. Reading uses no model.
2. The page shows how many documents wait and an estimate of the cost. Press **Build wiki**. This happens once per project.
3. After that, the wiki reads Confluence and Jira again every week and takes in only documents that are new or changed. Set **Update the wiki** to monthly or off in the project's settings, or press **Update wiki** at any time.

Documents are merged into topic pages with sources and checkable rules. Pages you edit are kept as you left them. If the key or the monthly budget runs out, the remaining documents wait. A document that is deleted in Confluence or Jira stays in the wiki until you remove it.

**Clearing** works at every level: tick a page or subtree and press **Remove from wiki**, remove one document, everything from Confluence or Jira, or the whole wiki. You see first what goes. Nothing changes in Confluence or Jira. Wiki pages that came only from removed documents are deleted. Pages that also rest on other documents are deleted and written again from those at the next update. Pages you edited stay, except when you clear the whole wiki. A removed subtree stays out of later reads until you add it again.

### Rate limits

ai-review asks Confluence and Jira at most 300 times a minute each. Change **Requests per minute** in the project's **Confluence** or **Jira** settings. A project's reads and the dashboard share that speed. When the server answers "too many requests", ai-review waits as long as the server says, then goes on more slowly. The job's log shows each longer wait. Data Center also tells how fast its limit refills, and ai-review keeps to that before the limit is reached.

Every document is kept as soon as it is read. After a pause, a failure or a cancelled read, **Resume** or **Run again** goes on with the documents that are missing, for up to a day.

### Diagrams and pictures

**draw.io** diagrams on Confluence pages, in Jira issues and in uploads are read directly: their parts, nesting, connections and labels become text. This needs no model.

**Other pictures**, such as architecture drawings, need a vision model. Under **Server settings, Pictures**, enter the address and model id of an OpenAI-compatible server, for example Qwen-VL on vLLM. Pictures go only to the servers entered there, never to the model that reviews code. A [Docling](https://github.com/docling-project/docling-serve) server can read the words and tables first, which helps with small text: `docker compose --profile pictures up -d docling`, then enter `http://docling:5001`. Each picture is read once, until a new version is uploaded. Open a document on the Wiki page to see its text as the model reads it.

With personal access tokens, attachments can be downloaded from Confluence 7.13 and Jira 8.17 on. Pictures inside uploaded PDF and Word files are not read.

### In a review

**Every rule** in the wiki is held against the change. If the rules are too long for one request (about 40,000 characters), the model first goes through all of them in parts and keeps the ones that could apply, which costs extra calls. Pages are chosen by word search, with more weight for pages that name a changed symbol and some for its callers and callees. A finding that rests on a rule, page or ticket links to it, and the second pass checks the finding against what the source says. The report shows the pages used and each rule the change touches.

The **code graph** covers C, C++, Python, JavaScript, TypeScript, Go and Java. For each change it spreads out from the changed symbols over calls, types and includes, and combines that with word search. Choose its branch, such as `main` or `develop`, on the **Code graph** page. Pull requests into another branch are still compared with that branch.

### The Blood graph builder

The graph can also be built by a program written in [Blood](https://github.com/anomalyco/blood), under `graph_blood/`. It gives the same files, symbols and links as the Python code and takes less time. Python stays the default. To switch:

1. Set `BLOOD_GRAPH=on` in `.env` and run `docker compose up -d --build`. The build downloads the Blood 0.0.27 compiler and the tree-sitter sources from GitHub and PyPI, and checks each against its SHA-256.
2. Turn on **Build the code graph with Blood** under **Settings, Optional features**, for a project or a group.

The job log of a code graph build says which one built it. Blood is an early pre-alpha language, so if its program is missing, stops, or takes more than two minutes for one answer, the log says so and Python builds the graph. The program gets source text and nothing else: no tokens, no environment, and its package may only use standard input and output. The C code of tree-sitter in it is the same code that the Python builder runs.

## Jobs

Reviews, wiki builds, Confluence and Jira reads and code graph builds run as jobs. Each shows its status, a progress bar and a live log where you started it, and all of them are listed under **Activity** for a project, a group or everything. A job can be cancelled, and a failed or cancelled one run again. A wiki build or a read of Confluence or Jira can also be paused and goes on where it stopped. A job stops after the step it is in, such as one answer of the model, so this can take a moment. Failed jobs are tried up to three times, except for answers to comments. Logs are kept for 30 days.

## Security

- The worker controls Docker on its host, which equals root there. Run it on a machine of its own.
- Code from forks is not built or run unless you allow it per project.
- Pull request text cannot switch checks off: settings live in the dashboard only, the model can only write comments, and it cannot lower high, security or memory findings from the tools.
- With AI review on, diffs, related code, tickets and wiki pages go to the model provider you chose. Claude Opus 5.6 needs 30-day data retention. Under zero data retention choose `claude-opus-5-5` under **Server settings**, or turn AI review off to use the tools alone.
- If the model declines a request, the API may answer with another Claude model . Turn that off under **Server settings**.

## Development

```bash
.venv/bin/pytest          # the flow tests need Docker and the analyzer image, and are skipped without them
.venv/bin/ruff check .
```

| Path | Holds |
|---|---|
| `ai_review/pipeline.py` | one review from start to end |
| `ai_review/llm.py`, `ai_review/openai_api.py` | Claude, and the two OpenAI formats |
| `ai_review/prompts.py` | the built-in prompts |
| `ai_review/review.py` | what the model is given and its answer formats |
| `ai_review/knowledge/` | code graph, wiki, Confluence and Jira |
| `ai_review/providers/` | the Git hosts |
| `ai_review/api.py` | webhooks and the dashboard's API |
| `ai_review/web/` | the dashboard. [Its own guide](ai_review/web/README.md) says where everything is |
| `analyzer/` | the review container |
| `graph_blood/` | the optional graph builder in Blood. It follows `parse.py` and `link` in `graph.py`, so change them together |
| `tests/fakes.py` | simulated hosts and model |
| `quality/` | planted defects and real bugs in Zephyr, to measure what a review finds. Run it after a change to a check or a prompt |

Tables are created at first start, and `db.init()` adds the columns that came later. There is no migration tool, so a new column needs a line there.

To work on the Blood program, install Blood 0.0.27 and Clang 16 or later, then:

```bash
cd graph_blood && python3 fetch.py && blood test && blood lint
blood build graph.main -o ~/.local/bin/ai-review-graph   # on PATH, so that tests/test_graph_builder.py compares it with Python
```

When you update a `tree-sitter` package in Python, update `graph_blood/sources.txt` too, or the two may read some code differently.

"""Per-project settings. The dashboard form is generated from this same model."""
from __future__ import annotations

import json
import re
import tomllib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Severity = Literal["info", "low", "medium", "high", "critical"]
SEVERITIES = ("info", "low", "medium", "high", "critical")


def rank(sev: str) -> int:
    return SEVERITIES.index(sev) if sev in SEVERITIES else 0


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class Review(Strict):
    ai: bool = Field(True, description="Use the language model. Off means tools only.")
    model: str = Field("", description="Model id. Empty uses the server default.")
    effort: Literal["low", "medium", "high", "xhigh"] = Field("high", description="How hard the model thinks per review.")
    verify: bool = Field(True, description="Second pass that tries to disprove each AI finding before it is posted.")
    drafts: bool = Field(False, description="Also review draft pull requests.")
    on_push: bool = Field(True, description="Review again when commits are pushed.")
    inline_from: Severity = Field("low", description="Lowest severity posted as an inline comment. The rest go in the summary.")
    max_inline: int = Field(25, ge=0, le=100, description="Most inline comments per review.")
    ignore: list[str] = Field(default_factory=lambda: ["**/vendor/**", "**/node_modules/**", "**/third_party/**", "**/*.min.js", "**/*.lock", "**/package-lock.json"], description="Paths to leave out, one glob per line.")
    guidelines: str = Field("", description="Team conventions, in plain words, given to the model on every review.")
    trigger: str = Field("@ai-review", description="What to type in a comment to talk to the reviewer.")
    maintainers: list[str] = Field(default_factory=list, description="Accounts that may always use chat commands. Repository members already can.")
    max_diff_lines: int = Field(6000, ge=100, description="Largest change the model reviews in full. The biggest files beyond it are listed as not reviewed.")


class Comments(Strict):
    """How the reviewer writes. Applies to the next review."""
    lines: int = Field(2, ge=0, le=20, description="Longest text of a review comment, in lines of about 110 characters. Code examples come on top. 0 means no limit.")
    code: bool = Field(True, description="Show a code example of the fix when there is one. One-click suggestions stay either way.")
    tone: Literal["natural", "direct", "teaching"] = Field("natural", description="Natural reads like a colleague. Direct states the problem and the fix. Teaching adds why it matters.")
    learn: bool = Field(True, description="When a team member agrees with or likes a comment, remember it for later reviews. Bitbucket Cloud does not let tools read likes, so a reply such as \"agreed\" counts there.")
    summary_lines: int = Field(2, ge=0, le=20, description="Longest description of the change at the top of the summary, in lines. 0 means no limit.")
    risk: bool = Field(True, description="Summary: risk, review time and suggested reviewers, in one line.")
    requirements: bool = Field(True, description="Summary: requirements from the ticket that are not met yet.")
    wiki_rules: bool = Field(True, description="Summary: wiki rules that this change breaks or may break.")
    callers: bool = Field(True, description="Summary: callers that this change does not update.")
    memory: bool = Field(True, description="Summary: memory fitment table.")
    coverage: bool = Field(True, description="Summary: coverage of the changed lines.")
    questions: bool = Field(True, description="Summary: questions for the author, three at most.")
    walkthrough: bool = Field(False, description="Summary: what changed in each file.")
    more_findings: bool = Field(True, description="Summary: list the findings that got no comment of their own. Off leaves their number and a link to the report.")


class Features(Strict):
    """Helpers that a team turns on or off."""
    group_settings: bool = Field(True, description="Follow the settings of the project's group. A value set on the project itself still wins.")
    silent: bool = Field(False, description="Reviews show only in the dashboard. No comments, no merge status, no answers in the pull request, until you turn this off.")
    since_last: bool = Field(True, description="After a push, the summary says what is fixed, what is new and what is still open since the last review.")
    describe: bool = Field(False, description="Write the description of a pull request below the author's own text, and replace a title that says nothing. On Bitbucket Data Center this needs a token with repository write.")
    noise: bool = Field(True, description="Suggest silencing rules that the team mostly dismisses. An administrator decides under Team preferences.")
    blood_graph: bool = Field(False, description="Experimental: build the code graph with the program written in Blood, which gives the same graph in less time. The server must be built with BLOOD_GRAPH=on. If the program is missing or fails, Python builds the graph.")


class Checks(Strict):
    lint: bool = Field(True, description="ruff, biome, shellcheck, hadolint, yamllint")
    style: Literal["auto", "always", "off"] = Field("auto", description="Auto follows your own style, then the repository's config files, then what the existing code does. Always also formats code that has no style of its own.")
    static: bool = Field(True, description="cppcheck, clang-tidy, complexity")
    security: bool = Field(True, description="semgrep, bandit, committed secrets")
    dependencies: bool = Field(True, description="Known vulnerabilities in changed lock files, looked up at osv.dev.")
    leaks: bool = Field(True, description="Run the leak commands under valgrind.")
    coverage: bool = Field(True, description="Coverage of the changed lines.")
    races: bool = Field(True, description="C and C++: data shared between interrupts, tasks and the main loop without protection. Runs when interrupt handlers or tasks are found.")
    dma: bool = Field(True, description="C and C++: DMA buffers with missing cache maintenance, alignment or barriers, or on the stack.")
    misra: bool = Field(False, description="cppcheck's MISRA C addon (reports rule numbers).")
    max_complexity: int = Field(15, ge=1)
    allocators: list[str] = Field(default_factory=list, description="C and C++: your own functions that allocate and free memory, one pair per line, e.g. pool_alloc pool_free. The usual ones of C, Zephyr, FreeRTOS and RT-Thread are built in.")


NAME_PATTERN = re.compile(r"(snake_case|camelCase|PascalCase|UPPER_CASE|Module_PascalCase)|\w*\{(snake_case|camelCase|PascalCase|UPPER_CASE|Module_PascalCase)\}\w*|/.+/")
Followed = Literal["indent", "line_length", "quotes", "functions", "types", "tags", "variables", "globals", "constants", "format"]


def regex(v: str) -> str:
    try:
        re.compile(v)
    except re.error as e:
        raise ValueError(f"{v} is not a valid regular expression: {e}") from None
    return v


class LanguageStyle(Strict):
    """What the team sets for one language. Empty follows the repository's config files, then the existing code."""
    indent: Literal["", "tab", "2", "3", "4", "8"] = ""
    line_length: int = Field(0, ge=0, le=500)
    quotes: Literal["", "single", "double"] = ""
    functions: str = Field("", max_length=300)
    types: str = Field("", max_length=300)
    tags: str = Field("", max_length=300)
    variables: str = Field("", max_length=300)
    globals: str = Field("", max_length=300)
    constants: str = Field("", max_length=300)
    config: str = Field("", max_length=50_000, description="A whole .clang-format, ruff.toml or biome.json.")
    off: list[Followed] = Field(default_factory=list, description="What is not checked.")

    @field_validator("functions", "types", "tags", "variables", "globals", "constants")
    @classmethod
    def pattern(cls, v: str) -> str:
        v = v.strip()
        if v and not NAME_PATTERN.fullmatch(v):
            raise ValueError(f"{v} is not a naming style. Use a case such as snake_case, a case with something around it such as g_{{snake_case}}, or a regular expression between slashes")
        return regex(v[1:-1]) and v if v.startswith("/") else v


class StyleRule(Strict):
    name: str = Field(min_length=1, max_length=80)
    pattern: str = Field(min_length=1, max_length=1000)
    message: str = Field("", max_length=1000)
    paths: str = Field("", max_length=300)

    @field_validator("pattern")
    @classmethod
    def valid(cls, v: str) -> str:
        return regex(v)


class Style(Strict):
    from_code: bool = Field(True, description="Where neither you nor the repository sets a style, follow what most of the existing code does.")
    c: LanguageStyle = Field(default_factory=LanguageStyle)
    cpp: LanguageStyle = Field(default_factory=LanguageStyle)
    python: LanguageStyle = Field(default_factory=LanguageStyle)
    javascript: LanguageStyle = Field(default_factory=LanguageStyle)
    rules: list[StyleRule] = Field(default_factory=list, max_length=200, description="Text that new lines must not contain, as regular expressions.")
    words: str = Field("", max_length=20_000, description="Rules in plain words, one per line. The language model holds each change against them.")
    lint_off: list[str] = Field(default_factory=list, description="Lint rules to leave out, one per line, as tool/rule. A * stands for anything, e.g. ruff/SIM*")
    lint_keep: list[str] = Field(default_factory=list, description="Lint rules to keep although much of the existing code breaks them, one per line, as tool/rule.")

    @field_validator("python", "javascript")
    @classmethod
    def config(cls, v: LanguageStyle, info) -> LanguageStyle:
        if v.config.strip():
            try:
                tomllib.loads(v.config) if info.field_name == "python" else json.loads(v.config)
            except ValueError as e:
                raise ValueError(f"the {'ruff.toml' if info.field_name == 'python' else 'biome.json'} cannot be read: {e}") from None
        return v


class Build(Strict):
    command: str = Field("", description="Build command for the host build.")
    test_command: str = Field("", description="Test command. Sanitizer output in it is picked up.")
    leak_commands: list[str] = Field(default_factory=list, description="Programs to run under valgrind, one per line, e.g. ./build/tests")
    coverage_file: str = Field("", description="Cobertura XML or lcov .info written by the tests.")
    include_dirs: list[str] = Field(default_factory=list, description="C/C++ include folders. Empty finds them from the headers.")
    defines: list[str] = Field(default_factory=list, description="Compiler flags for clang-tidy, e.g. -DSTM32F7")
    timeout: int = Field(900, ge=10, le=7200, description="Seconds allowed per command.")


class MemoryRegion(Strict):
    name: str
    origin: str
    length: str


class Embedded(Strict):
    enabled: bool = Field(False, description="Check how the firmware fits into ITCM, DTCM, RAM and flash.")
    build_command: str = Field("", description="Firmware build. Empty uses the host build command.")
    elf: str = Field("", description="Path of the linked ELF, e.g. build/firmware.elf")
    linker_script: str = Field("", description="Linker script with the MEMORY block. Empty searches for *.ld.")
    regions: list[MemoryRegion] = Field(default_factory=list, description="Memory regions, if there is no GNU linker script.")
    warn_pct: float = Field(85, description="Region fill that gives a medium finding.")
    fail_pct: float = Field(95, description="Region fill that gives a high finding.")
    max_growth_bytes: int = Field(4096, description="Most a TCM region may grow in one pull request.")
    reserve_pct: float = Field(10, description="Part of ITCM the placement plan keeps free.")
    hot_patterns: list[str] = Field(default_factory=list, description="Regular expressions for time-critical functions.")
    profile: str = Field("", description="CSV of symbol,cycles from a target run. Replaces the heuristics.")
    entry: str = Field("main", description="Function that runs on the main stack.")
    stack_size: str = Field("", description="Main stack size, e.g. 4K. Empty reads the linker symbol.")
    dma_reaches_dtcm: bool = Field(False, description="The part's DMA can access DTCM.")

    @field_validator("elf", "linker_script", "profile")
    @classmethod
    def inside(cls, v: str) -> str:
        if v.startswith("/") or ".." in v.split("/"):
            raise ValueError("must be a path inside the repository")
        return v


class Firmware(Strict):
    """The names a project uses. The usual CMSIS, FreeRTOS, Zephyr, ThreadX, STM32 HAL, Xilinx and TI Hercules names are built in."""
    interrupt_handlers: list[str] = Field(default_factory=list, description="Your interrupt handlers or callbacks, one regular expression per line, e.g. ^nand_.*_isr_cb$. Names like X_IRQHandler, interrupt attributes and registered handlers are found without this.")
    task_functions: list[str] = Field(default_factory=list, description="Functions that a scheduler of your own calls, one regular expression per line.")
    lock_functions: list[str] = Field(default_factory=list, description="Pairs that keep interrupts out, one pair per line, e.g. hal_lock hal_unlock")
    multi_core: bool = Field(False, description="Two or more cores run this code and share memory. Turning interrupts off is then not enough. Leave it off for lockstep cores.")
    atomic_bytes: Literal[1, 2, 4, 8] = Field(4, description="Largest value the processor reads or writes in one step.")
    data_cache: Literal["auto", "on", "off"] = Field("auto", description="Auto looks for a cached core (Cortex-M7, M55, M85, R or A) in the build files, or code that turns the cache on.")
    cache_line: Literal[0, 16, 32, 64, 128] = Field(0, description="Automatic picks 64 for Cortex-R52, R82 and A, otherwise 32.")
    uncached_sections: list[str] = Field(default_factory=list, description="Sections or macros that put a buffer in non-cacheable memory, one regular expression per line.")
    dma_transmit: list[str] = Field(default_factory=list, description="Your functions that start a DMA read from memory, one name per line. The first buffer in the call is checked.")
    dma_receive: list[str] = Field(default_factory=list, description="Your functions that start a DMA write to memory, one name per line.")
    cache_clean: list[str] = Field(default_factory=list, description="Your functions that write the data cache back, one name per line.")
    cache_invalidate: list[str] = Field(default_factory=list, description="Your functions that invalidate the data cache, one name per line.")

    @field_validator("interrupt_handlers", "task_functions", "uncached_sections", "dma_transmit", "dma_receive", "cache_clean", "cache_invalidate")
    @classmethod
    def patterns(cls, v: list[str]) -> list[str]:
        for x in v:
            try:
                re.compile(x)
            except re.error as e:
                raise ValueError(f"{x} is not a valid regular expression: {e}") from None
        return v


class Custom(Strict):
    name: str
    command: str
    sarif: str
    category: Literal["lint", "static", "security", "memory", "embedded"] = "static"


class Gate(Strict):
    enabled: bool = Field(True, description="Report a pass or fail status on the commit.")
    fail_on: Severity = Field("high", description="Lowest severity that fails the status.")
    require_ticket: bool = Field(False, description="Fail when no Jira key is found in the title, branch or description.")
    max_lines: int = Field(0, ge=0, description="Warn above this many changed lines. 0 turns it off.")


class Sandbox(Strict):
    image: str = Field("", description="Container image for this project, e.g. one with your toolchain. Empty uses the default.")
    cpus: float = Field(2, gt=0, le=64)
    memory_mb: int = Field(4096, ge=256)
    run_fork_code: bool = Field(False, description="Also build and run code from forks.")


class Knowledge(Strict):
    confluence_url: str = Field("", description="e.g. https://confluence.example.com or https://example.atlassian.net/wiki")
    jira_url: str = Field("", description="e.g. https://jira.example.com or https://example.atlassian.net")
    confluence_rate: int = Field(300, ge=1, le=6000, description="The most that ai-review asks of Confluence. It slows down by itself when Confluence says so.")
    jira_rate: int = Field(300, ge=1, le=6000, description="The most that ai-review asks of Jira. It slows down by itself when Jira says so.")
    max_documents: int = Field(1000, ge=1, le=20000, description="Counted for Confluence and Jira separately.")
    update: Literal["off", "weekly", "monthly"] = Field("weekly", description="How often the wiki reads what you picked in Confluence and Jira again and takes in what changed. Starts after the first build, which you start on the Wiki page.")


class Prompts(Strict):
    """Empty means the built-in text from prompts.py."""
    review: str = Field("", max_length=20000, description="Finds the defects. Decides what is worth reporting and how severe it is.")
    verify: str = Field("", max_length=20000, description="The second pass, which tries to disprove each finding before it is posted.")
    chat: str = Field("", max_length=20000, description="Answers questions in pull request comments.")
    wiki: str = Field("", max_length=20000, description="Turns documents, Confluence pages and Jira issues into wiki pages.")


class LlmServer(Strict):
    """One model connection for the whole installation, set on the Settings page."""
    provider: Literal["anthropic", "openai", "compatible"] = Field("anthropic", description="Compatible covers any server with OpenAI's Chat Completions format, such as vLLM, Ollama, LM Studio, LiteLLM or OpenRouter.")
    model: str = Field("", description="Model id that projects use unless they name their own.")
    base_url: str = Field("", description="Needed for a compatible server, e.g. http://10.0.0.5:8000/v1. Otherwise only for a gateway.")
    key_type: Literal["bearer", "x_api_key"] = Field("bearer", description="Change this only if your gateway asks for the x-api-key header.")
    check_certificate: bool = Field(True, description="Turn this off only for a server on a network you trust. Without the check, another machine could pose as the server and read your key and code. Adding its certificate below is safer.")
    fallback: bool = Field(True, description="If the model declines a request, let another Claude model answer. Turn off if your gateway rejects it.")
    price_input: float = Field(0, ge=0, description="USD per million tokens. At 0, cost shows as zero and the monthly budget has no effect.")
    price_output: float = Field(0, ge=0, description="USD per million tokens.")


class Images(Strict):
    """How pictures in Confluence and Jira become text. Nothing is read until one of the two addresses is set."""
    base_url: str = Field("", description="An OpenAI-compatible server with a model that can see, such as Qwen-VL on vLLM or Ollama, e.g. http://10.0.0.5:8000/v1")
    model: str = Field("", max_length=200, description="The model's id on that server, e.g. Qwen/Qwen3-VL-32B-Instruct")
    docling_url: str = Field("", description="Optional. A Docling server that reads words and tables first, which helps the model with small text, e.g. http://docling:5001")
    check_certificate: bool = Field(True, description="Turn this off only for servers on a network you trust.")
    price_input: float = Field(0, ge=0, description="USD per million tokens.")
    price_output: float = Field(0, ge=0, description="USD per million tokens.")

    @field_validator("base_url", "docling_url")
    @classmethod
    def address(cls, v: str) -> str:
        if v and not re.match(r"https?://[^/\s]+", v):
            raise ValueError("must start with http:// or https://")
        return v.rstrip("/")


class ProjectSettings(Strict):
    review: Review = Field(default_factory=Review)
    comments: Comments = Field(default_factory=Comments)
    features: Features = Field(default_factory=Features)
    gate: Gate = Field(default_factory=Gate)
    checks: Checks = Field(default_factory=Checks)
    style: Style = Field(default_factory=Style)
    build: Build = Field(default_factory=Build)
    embedded: Embedded = Field(default_factory=Embedded)
    firmware: Firmware = Field(default_factory=Firmware)
    knowledge: Knowledge = Field(default_factory=Knowledge)
    sandbox: Sandbox = Field(default_factory=Sandbox)
    prompts: Prompts = Field(default_factory=Prompts)
    custom: list[Custom] = Field(default_factory=list, description="Any other tool that writes SARIF.")
    api_url: str = Field("", description="API address for GitHub Enterprise or Bitbucket Data Center.")
    branch: str = Field("", max_length=200, description="Branch the code graph is built from. Empty follows the repository's default branch.")
    monthly_budget_usd: float = Field(100, ge=0, description="The model stops for the month at this spend. 0 means no limit. Models outside Claude need their prices under Server settings.")


def split_logins(held: dict) -> dict:
    """Confluence and Jira used to share one login unless Jira had its own. Now each has its own."""
    held = dict(held)
    mail, token = held.pop("atlassian_email", None), held.pop("atlassian_token", None)
    for service in ("confluence", "jira"):
        if token and not held.get(f"{service}_token"):
            held[f"{service}_token"] = token
            held.pop(f"{service}_email", None)
            if mail:
                held[f"{service}_email"] = mail
    return held


# What belongs to one Git host and must not follow the project to another.
HOST_LOGIN = ("token", "email", "app_id", "app_private_key")
SECRET_NAMES = {
    "token": "Access token for the Git host",
    "email": "Atlassian account email (only for Bitbucket Cloud API tokens)",
    "app_id": "GitHub App id (instead of a token)",
    "app_private_key": "GitHub App private key (PEM)",
    "webhook_secret": "Webhook secret",
    "confluence_email": "Confluence email or user name",
    "confluence_token": "Confluence API token",
    "jira_email": "Jira email or user name",
    "jira_token": "Jira API token",
}

"""Findings and summaries as pull request comments."""
from __future__ import annotations

from .config import settings
from .knowledge.cite import link
from .schema import rank
from .security import clean_markdown as clean

ICON = {"critical": "🛑", "high": "🔴", "medium": "🟠", "low": "🟡", "info": "⚪"}


def inline(f: dict, trigger: str) -> str:
    body = f"{ICON[f['severity']]} **{f['severity'].capitalize()}** · {f['category']}\n\n{clean(f['message'])}"
    if f.get("fix"):
        body += f"\n\n**How to fix:** {clean(f['fix'])}"
    src = "AI finding" if f["tool"] == "ai" else f"{f['tool']} `{f['rule']}`"
    also = f", also {', '.join(f['also'])}" if f.get("also") else ""
    return body + f"\n\n{src}{also}. Reply with a question, or with `{trigger} dismiss`."


def size(n: int) -> str:
    return f"{n / 1024:.1f} KB" if abs(n) >= 1024 else f"{n} B"


def memory(m: dict) -> str:
    rows = ["| Region | Used | Size | Fill | This change |", "|---|---:|---:|---:|---:|"]
    for r in m["regions"]:
        delta = "no base build" if r["delta"] is None else ("+" if r["delta"] > 0 else "") + size(r["delta"]) if r["delta"] else "0"
        rows.append(f"| {r['name']} | {size(r['used'])} | {size(r['size'])} | {r['pct']}% | {delta} |")
    out = "\n".join(rows)
    if st := m.get("stack"):
        out += f"\n\nWorst-case stack: **{size(st['worst'])}**" + (f" of {size(st['size'])} reserved" if st["size"] else "") + f", through `{' → '.join(st['path'][:8])}`."
        if st.get("uncounted"):
            out += f" Not counted, because their stack use is unknown: {', '.join(f'`{x}`' for x in st['uncounted'])}."
        if st.get("unbounded"):
            out += f" No static limit for: {', '.join(f'`{x}`' for x in st['unbounded'])}."
    if m.get("moves"):
        basis = "measured cycles" if m.get("profiled") else "names and interrupt call paths, so confirm with a profile"
        out += f"\n\nPlacement plan, based on {basis}:\n\n| Symbol | Size | From | To | Why |\n|---|---:|---|---|---|\n"
        out += "\n".join(f"| `{x['symbol']}` | {size(x['size'])} | {x['from']} | {x['to']} | {x['why']} |" for x in m["moves"][:10])
    return out


def fold(title: str, body: str, html: bool) -> str:
    return f"<details><summary>{title}</summary>\n\n{body}\n\n</details>" if html else f"### {title}\n\n{body}"


def summary(run_id: int, data: dict, findings: list[dict], verdict: str, cfg, html: bool, sha: str) -> str:
    """`html` is False for Bitbucket, which does not render <details>."""
    count = {s: sum(f["severity"] == s for f in findings) for s in ICON}
    total = ", ".join(f"{n} {s}" for s, n in count.items() if n) or "no findings"
    out = [f"## {'✅ Ready for human review' if verdict == 'pass' else '❌ Needs changes'}", f"Reviewed `{sha[:10]}`: {total}."]
    if data.get("notes"):
        out.append("\n".join(f"> ⚠️ {clean(n)}" for n in data["notes"]))
    if data.get("summary"):
        out.append(clean(data["summary"]))
        out.append(f"**Risk:** {data['risk']}. {clean(data['risk_reason'])}\n\n**Review time:** about {data['review_minutes']} min"
                   + (f"\n\n**Suggested reviewers:** {', '.join(clean(r) for r in data['reviewers'])}" if data.get("reviewers") else ""))
    blockers = [f for f in findings if rank(f["severity"]) >= rank(cfg.gate.fail_on)]
    if blockers:
        out.append("### Fix before merging\n\n" + "\n".join(f"- {ICON[f['severity']]} {where(f)}{clean(f['message'].split(chr(10))[0])[:220]}" for f in blockers[:15])
                   + (f"\n- and {len(blockers) - 15} more" if len(blockers) > 15 else ""))
    if data.get("requirements"):
        mark = {"met": "✅", "partial": "🟠", "missing": "❌", "unclear": "❔"}
        out.append("### Requirements\n\n| | Requirement | Note |\n|---|---|---|\n" + "\n".join(f"| {mark[r['status']]} | {cell(r['item'])} | {cell(r['note'])} |" for r in data["requirements"]))
    if rules := [r for r in data.get("rules") or [] if r["status"] != "followed"]:
        mark = {"broken": "❌", "unclear": "❔"}
        out.append("### Wiki rules to look at\n\n| | Rule | Page | Note |\n|---|---|---|---|\n" + "\n".join(
            f"| {mark[r['status']]} | {cell(r['rule'])} | {cell(link(r['page'], r['url']))} | {cell(r['note'])} |" for r in sorted(rules, key=lambda r: r["status"])[:20]))
    if data.get("impact"):
        out.append("### Callers this change does not update\n\n" + "\n".join(
            f"- `{i['symbol']}` {'was removed' if i['state'] == 'removed' else 'changed its signature'}: {', '.join(f'`{c}`' for c in i['callers'][:5])}" for i in data["impact"][:10]))
    if data.get("memory"):
        out.append("### Memory fitment\n\n" + clean(memory(data["memory"])))
    if data.get("diff_coverage") is not None:
        out.append(f"**Coverage of changed lines:** {data['diff_coverage']}%")
    if data.get("questions"):
        out.append("### Questions for the author\n\n" + "\n".join(f"- {clean(q)}" for q in data["questions"]))
    if data.get("walkthrough"):
        out.append(fold("Walkthrough", "| File | Change |\n|---|---|\n" + "\n".join(f"| `{w['path']}` | {cell(w['change'])} |" for w in data["walkthrough"][:60]), html))
    rest = [f for f in findings if not f.get("posted") and f not in blockers]
    if rest:
        out.append(fold(f"{len(rest)} more finding{'s' if len(rest) > 1 else ''} not posted inline",
                        "\n".join(f"- {ICON[f['severity']]} {where(f)}{clean(f['message'].split(chr(10))[0])[:200]} ({f['tool']})" for f in rest[:40]), html))
    out.append(f"[Full report]({settings.public_url}/#/runs/{run_id}). Ask me anything with `{cfg.review.trigger}`, or `{cfg.review.trigger} help`.")
    return "\n\n".join(out)[:60000]


def cell(text: str) -> str:
    return clean(text).replace("|", "\\|").replace("\n", " ")


def where(f: dict) -> str:
    return f"`{f['path']}:{f['line']}` " if f.get("path") and f.get("line") else f"`{f['path']}` " if f.get("path") else ""


def help_text(t: str) -> str:
    return f"""Write `{t}` and a question, or reply in one of my threads. I also understand:

- `{t} review` reviews the latest commit now
- `{t} dismiss <reason>` in a finding's thread closes that finding
- `{t} ignore rule <reason>` in a finding's thread stops that rule for this project
- `{t} remember <preference>` teaches me something for later reviews
- `{t} pause` and `{t} resume` turn automatic reviews of this pull request off and on"""

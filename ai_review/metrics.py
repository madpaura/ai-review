"""Numbers for the dashboard."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import median

from sqlalchemy import func, select

from .db import FindingRow, Project, PullRequest, Run, Usage, now, session


def before(projects: list[int] | None, since: datetime, days: int) -> dict:
    """The same length of time just before, for the numbers that can be compared fairly."""
    start = since - timedelta(days=days)
    mine = lambda q, t: q.where(t.project_id.in_(projects)) if projects is not None else q  # noqa: E731
    with session() as s:
        done = s.scalars(mine(select(Run).where(Run.created_at >= start, Run.created_at < since, Run.status == "done"), Run)).all()
        cost = s.scalar(mine(select(func.sum(Usage.cost_usd)).where(Usage.created_at >= start, Usage.created_at < since), Usage))
        merged = s.scalars(mine(select(PullRequest).where(PullRequest.closed_at >= start, PullRequest.closed_at < since, PullRequest.state == "merged"), PullRequest)).all()
    return {"reviews": len(done), "pass_rate": round(100 * sum(r.verdict == "pass" for r in done) / len(done)) if done else None,
            "median_seconds": round(median((r.finished_at - r.created_at).total_seconds() for r in done), 1) if done else None,
            "median_hours_to_merge": round(median((p.closed_at - p.opened_at).total_seconds() / 3600 for p in merged), 1) if merged else None, "cost": round(cost or 0, 2)}


def overview(projects: list[int] | None, days: int) -> dict:
    since = (now() - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    mine = lambda q, t: q.where(t.project_id.in_(projects)) if projects is not None else q  # noqa: E731
    with session() as s:
        runs = s.scalars(mine(select(Run).where(Run.created_at >= since), Run).order_by(Run.created_at)).all()
        found = s.execute(mine(select(FindingRow.tool, FindingRow.rule, FindingRow.category, FindingRow.severity, FindingRow.status, FindingRow.created_at,
                                      FindingRow.closed_at, FindingRow.project_id).where((FindingRow.created_at >= since) | (FindingRow.closed_at >= since)), FindingRow)).all()
        use = s.scalars(mine(select(Usage).where(Usage.created_at >= since), Usage)).all()
        prs = s.scalars(mine(select(PullRequest).where(PullRequest.closed_at >= since), PullRequest)).all()
        names = dict(s.execute(select(Project.id, Project.name)).all())
    dates = [(since + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
    raised, fixed, spend = Counter(), Counter(), Counter()
    for f in found:
        if f.created_at >= since:
            raised[f.created_at.strftime("%Y-%m-%d")] += 1
        if f.status == "fixed" and f.closed_at and f.closed_at >= since:
            fixed[f.closed_at.strftime("%Y-%m-%d")] += 1
    for u in use:
        spend[u.created_at.strftime("%Y-%m-%d")] += u.cost_usd
    fresh = [f for f in found if f.created_at >= since]
    rules: dict[tuple, Counter] = defaultdict(Counter)
    for f in fresh:
        rules[(f.tool, f.rule)][f.status] += 1
    done = [r for r in runs if r.status == "done"]
    held, passed = Counter(r.created_at.strftime("%Y-%m-%d") for r in done), Counter(r.created_at.strftime("%Y-%m-%d") for r in done if r.verdict == "pass")
    took = [(r.finished_at - r.created_at).total_seconds() for r in done]
    closed = Counter(f.status for f in fresh)
    decided = closed["fixed"] + closed["dismissed"]
    merged = [(p.closed_at - p.opened_at).total_seconds() / 3600 for p in prs if p.state == "merged"]
    memory = []
    for r in done:
        if r.metrics.get("memory"):
            memory.append({"run": r.id, "at": r.created_at.isoformat(), "project": names.get(r.project_id, ""),
                           "regions": {x["name"]: x["pct"] for x in r.metrics["memory"]["regions"]}})
    # Counts only, so that the dashboard can add projects up to groups without averaging averages.
    parts: dict[int, Counter] = defaultdict(Counter)
    for r in runs:
        parts[r.project_id].update(reviews=r.status == "done", passed=r.status == "done" and r.verdict == "pass", failed=r.status == "failed")
    for f in fresh:
        parts[f.project_id].update(raised=1, fixed=f.status == "fixed", dismissed=f.status == "dismissed", open_blocking=f.status == "open" and f.severity in ("critical", "high"))
    for u in use:
        parts[u.project_id].update(cost=u.cost_usd)
    keys = ("reviews", "passed", "failed", "raised", "fixed", "dismissed", "open_blocking", "cost")
    proposed = sum(r.metrics.get("ai_proposed", 0) for r in done)
    return {
        "days": dates, "before": before(projects, since, days), "reviews": [held[d] for d in dates], "passed": [passed[d] for d in dates],
        "raised": [raised[d] for d in dates], "fixed": [fixed[d] for d in dates], "spend": [round(spend[d], 4) for d in dates],
        "kpi": {
            "reviews": len(done), "failed_runs": sum(r.status == "failed" for r in runs), "pull_requests": len({r.pr_id for r in done}),
            "median_seconds": round(median(took), 1) if took else None, "pass_rate": round(100 * sum(r.verdict == "pass" for r in done) / len(done)) if done else None,
            "raised": len(fresh), "open_blocking": sum(f.status == "open" and f.severity in ("critical", "high") for f in fresh),
            "accepted": round(100 * closed["fixed"] / decided) if decided else None, "decided": decided,
            "ai_filtered": round(100 * (1 - sum(r.metrics.get("ai_kept", 0) for r in done) / proposed)) if proposed else None,
            "cost": round(sum(u.cost_usd for u in use), 2), "tokens": sum(u.input_tokens + u.cached_tokens + u.output_tokens for u in use),
            "median_hours_to_merge": round(median(merged), 1) if merged else None,
        },
        "categories": Counter(f.category for f in fresh).most_common(), "severities": dict(Counter(f.severity for f in fresh)),
        "rules": [{"tool": t, "rule": r, "total": sum(c.values()), "fixed": c["fixed"], "dismissed": c["dismissed"], "open": c["open"]}
                  for (t, r), c in sorted(rules.items(), key=lambda x: -sum(x[1].values()))[:25]],
        "memory": memory[-60:],
        "projects": [{"id": i, **{k: round(c[k], 4) for k in keys}} for i, c in parts.items()],
    }

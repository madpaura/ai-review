"""Tables and sessions. SQLite for a trial, PostgreSQL for real use."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import settings


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON, list: JSON, datetime: DateTime, str: Text}


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(String(10), default="viewer")  # admin | viewer
    created_at: Mapped[datetime] = mapped_column(default=now)


class LoginSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime]


class Group(Base):
    """Projects that belong together, such as those of one team or product."""
    __tablename__ = "groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=now)
    settings: Mapped[dict] = mapped_column(default=dict, server_default="{}")  # only what the group sets


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    provider: Mapped[str] = mapped_column(String(20))  # github | bitbucket_cloud | bitbucket_dc
    repo: Mapped[str] = mapped_column(String(200))  # owner/name, workspace/slug or PROJ/slug
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    settings: Mapped[dict] = mapped_column(default=dict)  # only what differs from its group and the built-in values
    secrets: Mapped[str] = mapped_column(default="")  # encrypted JSON
    created_at: Mapped[datetime] = mapped_column(default=now)
    graph_sha: Mapped[str] = mapped_column(String(40), default="")
    graph_branch: Mapped[str] = mapped_column(default="", server_default="")  # the branch the code graph was built from
    group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="SET NULL"))


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))  # review | chat | index | sync | wiki | style
    key: Mapped[str] = mapped_column(String(200), default="", index=True)
    payload: Mapped[dict] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued", index=True)  # queued | running | paused | done | failed | cancelled
    wish: Mapped[str] = mapped_column(String(8), default="", server_default="")  # cancel | pause: what a running job should do next
    step: Mapped[str] = mapped_column(default="", server_default="")  # what it does now
    done: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 0: not known
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(default="")
    run_after: Mapped[datetime] = mapped_column(default=now)
    claimed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=now)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class JobLog(Base):
    __tablename__ = "job_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    level: Mapped[str] = mapped_column(String(8), default="info")  # info | warning | error
    text: Mapped[str]
    at: Mapped[datetime] = mapped_column(default=now, index=True)


class Delivery(Base):
    """Webhook ids already handled, so a redelivery does nothing."""
    __tablename__ = "deliveries"
    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=now)


class PullRequest(Base):
    __tablename__ = "pull_requests"
    __table_args__ = (UniqueConstraint("project_id", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    number: Mapped[int]
    title: Mapped[str] = mapped_column(default="")
    author: Mapped[str] = mapped_column(String(120), default="")
    url: Mapped[str] = mapped_column(default="")
    state: Mapped[str] = mapped_column(String(12), default="open")
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    summary_comment_id: Mapped[str] = mapped_column(String(60), default="")
    opened_at: Mapped[datetime] = mapped_column(default=now)
    closed_at: Mapped[datetime | None]


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    pr_id: Mapped[int] = mapped_column(ForeignKey("pull_requests.id", ondelete="CASCADE"), index=True)
    head_sha: Mapped[str] = mapped_column(String(40))
    base_sha: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[str] = mapped_column(String(12), default="running")  # running | done | failed | cancelled | trial
    job_id: Mapped[int | None]
    verdict: Mapped[str] = mapped_column(String(10), default="")  # pass | fail
    summary: Mapped[dict] = mapped_column(default=dict)
    tools: Mapped[list] = mapped_column(default=list)
    metrics: Mapped[dict] = mapped_column(default=dict)
    error: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=now, index=True)
    finished_at: Mapped[datetime | None]


class FindingRow(Base):
    __tablename__ = "findings"
    __table_args__ = (Index("ix_findings_pr_fp", "pr_id", "fingerprint"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    pr_id: Mapped[int] = mapped_column(ForeignKey("pull_requests.id", ondelete="CASCADE"))
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(24))
    tool: Mapped[str] = mapped_column(String(60))
    rule: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(20))
    severity: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(default="")
    line: Mapped[int] = mapped_column(Integer, default=0)
    end_line: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str]
    fix: Mapped[str] = mapped_column(default="")
    suggestion: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | fixed | dismissed
    comment_id: Mapped[str] = mapped_column(String(60), default="")
    agreed_by: Mapped[str] = mapped_column(String(120), default="", server_default="")  # stays, so a removed preference does not come back
    created_at: Mapped[datetime] = mapped_column(default=now)
    closed_at: Mapped[datetime | None]


class Usage(Base):
    __tablename__ = "usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(60))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(default=now, index=True)


class Learning(Base):
    """Team preferences: taught in chat, by dismissing, agreeing with or liking a finding, or in the dashboard."""
    __tablename__ = "learnings"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    text: Mapped[str]
    rule: Mapped[str] = mapped_column(String(220), default="")  # "tool/rule" to silence, if any
    path_glob: Mapped[str] = mapped_column(String(300), default="")
    author: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(default=now)
    kind: Mapped[str] = mapped_column(String(12), default="note", server_default="note")  # note | agreed
    finding_id: Mapped[int | None] = mapped_column(ForeignKey("findings.id", ondelete="SET NULL"))  # the comment they agreed with


class KeptRule(Base):
    """An administrator wants to keep this rule although it was often dismissed. Only later dismissals count again."""
    __tablename__ = "kept_rules"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    rule: Mapped[str] = mapped_column(String(220), primary_key=True)
    at: Mapped[datetime] = mapped_column(default=now)


class StyleTemplate(Base):
    """The style of a project's existing code, learned once and then kept until someone asks to learn it again."""
    __tablename__ = "style_templates"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    sha: Mapped[str] = mapped_column(String(40), default="")
    at: Mapped[datetime] = mapped_column(default=now)
    data: Mapped[dict] = mapped_column(default=dict)
    error: Mapped[str] = mapped_column(default="")


class Node(Base):
    __tablename__ = "graph_nodes"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # file | function | type | macro
    name: Mapped[str] = mapped_column(String(300), index=True)
    path: Mapped[str]
    line: Mapped[int] = mapped_column(Integer, default=0)
    end_line: Mapped[int] = mapped_column(Integer, default=0)
    signature: Mapped[str] = mapped_column(default="")
    body: Mapped[str] = mapped_column(default="")
    refs: Mapped[list] = mapped_column(default=list)  # names this node calls or includes
    community: Mapped[int] = mapped_column(Integer, default=-1)


class Edge(Base):
    __tablename__ = "graph_edges"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    src: Mapped[int] = mapped_column(ForeignKey("graph_nodes.id", ondelete="CASCADE"), index=True)
    dst: Mapped[int] = mapped_column(ForeignKey("graph_nodes.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # defines | calls | includes | uses


class Source(Base):
    """A raw document. The wiki is written from these and always cites them."""
    __tablename__ = "sources"
    __table_args__ = (UniqueConstraint("project_id", "kind", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # upload | confluence | jira
    external_id: Mapped[str] = mapped_column(String(300))
    title: Mapped[str]
    url: Mapped[str] = mapped_column(default="")
    text: Mapped[str]
    digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="new")  # new | compiled | failed
    trail: Mapped[list] = mapped_column(default=list, server_default="[]")  # what it lies under in Confluence or Jira, outermost first
    pictures: Mapped[list] = mapped_column(default=list, server_default="[]")  # id, v(ersion), name and url of each [[image]] in the text
    note: Mapped[str] = mapped_column(default="", server_default="")  # what could not be read when it was fetched
    unread: Mapped[str] = mapped_column(default="", server_default="")  # pictures the last wiki build could not read

    @property
    def missing(self) -> str:
        return "; ".join(x for x in (self.note, self.unread) if x)
    updated_at: Mapped[datetime] = mapped_column(default=now)
    read_at: Mapped[datetime | None]  # when Confluence or Jira was last asked for it


class Pick(Base):
    """What a person chose in the Confluence or Jira tree. The decision nearest to a page counts."""
    __tablename__ = "picks"
    __table_args__ = (UniqueConstraint("project_id", "kind", "node"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # confluence | jira
    node: Mapped[str] = mapped_column(String(1000))  # space:DES, a page id, project:FW, loose:FW, query:<JQL> or an issue key
    title: Mapped[str] = mapped_column(default="")
    trail: Mapped[list] = mapped_column(default=list)
    mode: Mapped[str] = mapped_column(String(4), default="tree")  # tree: with all below it | one: it alone | none: left out
    note: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=now)


class Picture(Base):
    """What a picture shows, in words. Read once per version."""
    __tablename__ = "pictures"
    __table_args__ = (UniqueConstraint("project_id", "kind", "ref", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    ref: Mapped[str] = mapped_column(String(100))  # the attachment's id
    version: Mapped[int] = mapped_column(Integer, default=1)
    sha: Mapped[str] = mapped_column(String(64), index=True)
    text: Mapped[str]


class WikiPage(Base):
    __tablename__ = "wiki_pages"
    __table_args__ = (UniqueConstraint("project_id", "slug"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(120))
    title: Mapped[str]
    body: Mapped[str]
    rules: Mapped[list] = mapped_column(default=list)  # checkable statements reviews enforce
    source_ids: Mapped[list] = mapped_column(default=list)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)  # edited by a person; the model leaves it alone
    updated_at: Mapped[datetime] = mapped_column(default=now)


class ServerSettings(Base):
    """One row: what the dashboard sets for the whole installation."""
    __tablename__ = "server_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    llm: Mapped[dict] = mapped_column(default=dict)
    llm_key: Mapped[str] = mapped_column(default="")  # encrypted JSON: a key per provider, and "vision" and "docling"
    images: Mapped[dict] = mapped_column(default=dict, server_default="{}")


class Certificate(Base):
    """An authority or server certificate to trust, besides the public ones."""
    __tablename__ = "certificates"
    id: Mapped[int] = mapped_column(primary_key=True)
    pem: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(default=now)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=now, index=True)


settings.data_dir.mkdir(parents=True, exist_ok=True)
_sqlite = settings.database_url.startswith("sqlite")
engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args={"timeout": 30} if _sqlite else {})
if _sqlite:
    @event.listens_for(engine, "connect")
    def _pragmas(conn, _):
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")

SessionLocal = sessionmaker(engine, expire_on_commit=False)


def init() -> None:
    with engine.begin() as c:
        if not _sqlite:  # the server and the worker start together, so one waits for the other
            c.execute(text("SELECT pg_advisory_xact_lock(7201)"))
        there = inspect(c)
        whole = there.has_table("projects") and not (there.has_table("groups") and "settings" in {x["name"] for x in there.get_columns("groups")})
        typed = there.has_table("projects") and not there.has_table("picks")
        Base.metadata.create_all(c)
        # create_all makes new tables but leaves existing ones alone, so a column added later is added here.
        for table, column, kind in (("projects", "group_id", "INTEGER REFERENCES groups(id) ON DELETE SET NULL"),
                                    ("findings", "agreed_by", "VARCHAR(120) NOT NULL DEFAULT ''"),
                                    ("groups", "settings", "JSON NOT NULL DEFAULT '{}'"),
                                    ("learnings", "kind", "VARCHAR(12) NOT NULL DEFAULT 'note'"),
                                    ("learnings", "finding_id", "INTEGER REFERENCES findings(id) ON DELETE SET NULL"),
                                    ("sources", "trail", "JSON NOT NULL DEFAULT '[]'"), ("sources", "pictures", "JSON NOT NULL DEFAULT '[]'"), ("sources", "note", "TEXT NOT NULL DEFAULT ''"), ("sources", "unread", "TEXT NOT NULL DEFAULT ''"), ("sources", "read_at", "TIMESTAMP"),
                                    ("server_settings", "images", "JSON NOT NULL DEFAULT '{}'"),
                                    ("jobs", "wish", "VARCHAR(8) NOT NULL DEFAULT ''"), ("jobs", "step", "TEXT NOT NULL DEFAULT ''"), ("jobs", "done", "INTEGER NOT NULL DEFAULT 0"), ("jobs", "total", "INTEGER NOT NULL DEFAULT 0"),
                                    ("jobs", "started_at", "TIMESTAMP"), ("jobs", "finished_at", "TIMESTAMP"), ("runs", "job_id", "INTEGER"), ("projects", "graph_branch", "TEXT NOT NULL DEFAULT ''")):
            if column not in {x["name"] for x in inspect(c).get_columns(table)}:
                c.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {kind}"))
        if typed:  # spaces and a query used to be typed into the settings; now they are picked in the tree
            for pid, held in c.execute(select(Project.id, Project.settings)).all():
                know = dict((held or {}).get("knowledge") or {})
                spaces, jql = know.pop("confluence_spaces", None) or [], know.pop("jira_jql", None) or ""
                c.execute(update(Project).where(Project.id == pid).values(settings={**{k: v for k, v in (held or {}).items() if k != "knowledge"}, **({"knowledge": know} if know else {})}))
                new = {"confluence": {f"space:{x}": x for x in spaces}, "jira": {f"query:{jql}": jql} if jql else {}}
                for kind, nodes in new.items():
                    for node, title in nodes.items():
                        c.execute(Pick.__table__.insert().values(project_id=pid, kind=kind, node=node[:1000], title=title, trail=[], mode="tree", note="", created_at=now()))
                    if len(nodes) == 1:  # with more, the next read tells which page belongs where
                        c.execute(update(Source).where(Source.project_id == pid, Source.kind == kind).values(trail=list(nodes)))
        if whole:  # projects used to store every setting, which would hide what their group sets
            from .scope import defaults, differing, flat, nest
            for pid, held in c.execute(select(Project.id, Project.settings)).all():
                c.execute(update(Project).where(Project.id == pid).values(settings=nest(differing(flat(held or {}), defaults()))))


@contextmanager
def session():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()

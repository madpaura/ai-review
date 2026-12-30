"""Webhooks, the dashboard's API, and the dashboard itself."""
from __future__ import annotations

import json
import logging
import os
import re
import secrets as pysecrets
import subprocess
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi import Path as Path_
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from . import db, gitops, jobs, learn, metrics, net, prompts, scope
from .chat import event_payload
from .config import settings
from .db import (
    Audit,
    Certificate,
    Delivery,
    Edge,
    FindingRow,
    Group,
    Job,
    JobLog,
    KeptRule,
    Learning,
    LoginSession,
    Node,
    Pick,
    Picture,
    Project,
    PullRequest,
    Run,
    ServerSettings,
    Source,
    StyleTemplate,
    User,
    WikiPage,
    now,
    session,
)
from .gitops import GitError, default_branch
from .jobs import ACTIVE, enqueue, last, last_read, next_wiki_update
from .knowledge import pictures, sources, wiki
from .knowledge.graph import Graph
from .llm import LLM, LLMUnavailable, price, server
from .providers import PROVIDERS, ProviderError, address, connect, is_ours
from .schema import HOST_LOGIN, SECRET_NAMES, Images, LlmServer, ProjectSettings, Prompts, split_logins
from .security import check_password, hash_password, seal, token_hash, unseal, verify_signature

log = logging.getLogger(__name__)
WEB = Path(__file__).parent / "web"
COOKIE = "ai_review_session"


def bootstrap() -> None:
    """Make the first administrator."""
    with session() as s:
        if s.scalar(select(func.count(User.id))):
            return
        pw = settings.admin_password or pysecrets.token_urlsafe(12)
        s.add(User(name="admin", password_hash=hash_password(pw), role="admin"))
        if not settings.admin_password:
            f = settings.data_dir / "initial-admin-password"
            f.touch(0o600)
            f.write_text(pw + "\n")
            log.warning("Created user 'admin'. The password is in %s. Change it and delete the file.", f)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    bootstrap()
    yield


app = FastAPI(title="ai-review", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    # Browsers cannot add this header across sites without permission, which we never give.
    if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD") and request.headers.get("x-ai-review") != "1":
        return JSONResponse({"detail": "missing X-AI-Review header"}, 403)
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    return r


# ---- webhooks --------------------------------------------------------------------------------

@app.post("/hooks/{slug}")
async def webhook(slug: str, request: Request):
    body = await request.body()
    if len(body) > 25 * 1024 * 1024:
        raise HTTPException(413)
    return handle_hook(slug, {k.lower(): v for k, v in request.headers.items()}, body)


def handle_hook(slug: str, headers: dict, body: bytes) -> dict:
    with session() as s:
        p = s.scalar(select(Project).where(Project.slug == slug))
    secret = unseal(p.secrets).get("webhook_secret", "") if p else ""
    if not verify_signature(secret, body, headers.get("x-hub-signature-256") or headers.get("x-hub-signature")):
        raise HTTPException(401, "bad signature")
    if not p.enabled:
        return {"status": "project is off"}
    try:
        ev = PROVIDERS[p.provider].parse(headers, json.loads(body))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise HTTPException(400, f"cannot read this event: {type(e).__name__}") from None
    delivery = headers.get("x-github-delivery") or headers.get("x-request-uuid") or headers.get("x-request-id")
    if delivery:
        try:
            with session() as s:
                s.add(Delivery(id=f"{p.id}:{delivery}"[:120]))
        except IntegrityError:
            return {"status": "already handled"}
    if not ev:
        return {"status": "ignored"}
    cfg = scope.of(p)
    if ev.kind == "closed":
        with session() as s:
            row = s.scalar(select(PullRequest).where(PullRequest.project_id == p.id, PullRequest.number == ev.number))
            if row:
                row.state, row.closed_at = "merged" if ev.merged else "closed", now()
        if row and cfg.comments.learn:
            enqueue(p.id, "likes", f"pr-{ev.number}", {"number": ev.number})
        if ev.merged:
            enqueue(p.id, "index", "index")
    elif ev.kind == "comment":
        if is_ours(ev.text):
            return {"status": "ignored"}
        enqueue(p.id, "chat", f"pr-{ev.number}-{ev.comment_id}", {"event": event_payload(ev)})
    elif ev.kind == "opened" or cfg.review.on_push:
        enqueue(p.id, "review", f"pr-{ev.number}", {"number": ev.number})
    return {"status": "queued"}


# ---- sign-in ---------------------------------------------------------------------------------

_tries: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


class Login(BaseModel):
    name: str = Field(max_length=80)
    password: str = Field(max_length=200)


def throttle(key: str) -> None:
    with _lock:
        q, t = _tries[key], time.time()
        while q and q[0] < t - 300:
            q.popleft()
        if len(q) >= 10:
            raise HTTPException(429, "Too many attempts. Wait five minutes.")
        q.append(t)


DUMMY = hash_password("x")


@app.post("/api/login")
def login(data: Login, request: Request, response: Response):
    who = f"{data.name.lower()} {request.client.host if request.client else ''}"
    throttle(who)
    with session() as s:
        u = s.scalar(select(User).where(User.name == data.name))
        if not check_password(data.password, u.password_hash if u else DUMMY) or not u:
            raise HTTPException(401, "Wrong name or password.")
        token = pysecrets.token_urlsafe(32)
        s.execute(delete(LoginSession).where(LoginSession.expires_at < now()))
        s.add(LoginSession(token_hash=token_hash(token), user_id=u.id, expires_at=now() + timedelta(days=7)))
    _tries.pop(who, None)
    response.set_cookie(COOKIE, token, max_age=7 * 86400, httponly=True, secure=settings.secure_cookies, samesite="strict")
    return {"name": u.name, "role": u.role}


def user(request: Request) -> User:
    token = request.cookies.get(COOKIE, "")
    with session() as s:
        u = s.scalar(select(User).join(LoginSession, LoginSession.user_id == User.id).where(LoginSession.token_hash == token_hash(token), LoginSession.expires_at > now()))
    if not u:
        raise HTTPException(401, "Sign in first.")
    return u


def admin(u: User = Depends(user)) -> User:
    if u.role != "admin":
        raise HTTPException(403, "Only an administrator can do this.")
    return u


def audit(u: User, action: str, target: str = "") -> None:
    with session() as s:
        s.add(Audit(actor=u.name, action=action, target=target))


@app.post("/api/logout")
def logout(request: Request, response: Response, u: User = Depends(user)):
    with session() as s:
        s.execute(delete(LoginSession).where(LoginSession.token_hash == token_hash(request.cookies[COOKIE])))
    response.delete_cookie(COOKIE)
    return {}


@app.get("/api/me")
def me(u: User = Depends(user)):
    return {"name": u.name, "role": u.role}


class NewUser(BaseModel):
    name: str = Field(pattern=r"^[\w.@-]{1,80}$")
    password: str = Field(min_length=10, max_length=200)
    role: str = Field("viewer", pattern="^(admin|viewer)$")


@app.get("/api/users")
def users(_: User = Depends(admin)):
    with session() as s:
        return [{"id": u.id, "name": u.name, "role": u.role} for u in s.scalars(select(User).order_by(User.name))]


@app.post("/api/users")
def add_user(data: NewUser, u: User = Depends(admin)):
    try:
        with session() as s:
            s.add(User(name=data.name, password_hash=hash_password(data.password), role=data.role))
    except IntegrityError:
        raise HTTPException(409, "This name is taken.") from None
    audit(u, "added user", data.name)
    return {}


@app.delete("/api/users/{uid}")
def drop_user(uid: int, u: User = Depends(admin)):
    if uid == u.id:
        raise HTTPException(400, "You cannot remove yourself.")
    with session() as s:
        s.execute(delete(LoginSession).where(LoginSession.user_id == uid))
        s.execute(delete(User).where(User.id == uid))
    audit(u, "removed user", str(uid))
    return {}


class Password(BaseModel):
    old: str = Field(max_length=200)
    new: str = Field(min_length=10, max_length=200)


@app.post("/api/password")
def password(data: Password, request: Request, u: User = Depends(user)):
    throttle(u.name.lower())
    if not check_password(data.old, u.password_hash):
        raise HTTPException(400, "The current password is wrong.")
    with session() as s:
        s.get(User, u.id).password_hash = hash_password(data.new)
        s.execute(delete(LoginSession).where(LoginSession.user_id == u.id, LoginSession.token_hash != token_hash(request.cookies[COOKIE])))
    return {}


@app.get("/api/audit")
def audit_log(_: User = Depends(admin)):
    with session() as s:
        return [{"actor": a.actor, "action": a.action, "target": a.target, "at": a.created_at} for a in s.scalars(select(Audit).order_by(Audit.id.desc()).limit(200))]


# ---- the model connection ---------------------------------------------------------------------

class LlmIn(BaseModel):
    settings: LlmServer
    key: str | None = Field("", max_length=1000)  # empty keeps the saved one; null removes it


@app.get("/api/llm")
def get_llm(_: User = Depends(admin)):
    with session() as s:
        row = s.get(ServerSettings, 1)
    held = unseal(row.llm_key) if row else {}
    keys = {p: "saved" if held.get(p) else "" for p in ("anthropic", "openai", "compatible")}
    if not keys["anthropic"] and os.environ.get("ANTHROPIC_API_KEY"):
        keys["anthropic"] = "environment"
    return {"settings": server()[0].model_dump(), "schema": LlmServer.model_json_schema(), "keys": keys, "default_model": settings.default_model}


@app.put("/api/llm")
def save_llm(data: LlmIn, u: User = Depends(admin)):
    if data.settings.base_url and not re.match(r"https?://[^/\s]+", data.settings.base_url):
        raise HTTPException(422, f"{data.settings.base_url} is not a web address")
    who = data.settings.provider
    if who == "compatible" and not data.settings.base_url:
        raise HTTPException(422, "A compatible server needs its address, e.g. http://10.0.0.5:8000/v1")
    if who != "anthropic" and not data.settings.model:
        raise HTTPException(422, "Name the model to use.")
    with session() as s:
        row = s.get(ServerSettings, 1) or ServerSettings(id=1, llm_key="")
        row.llm = data.settings.model_dump()
        if data.key != "":
            row.llm_key = seal({**unseal(row.llm_key), who: (data.key or "").strip()})
        s.add(row)
    audit(u, "changed the model connection", who + (", key changed" if data.key != "" else ""))
    return {}


@app.post("/api/llm/test")
def test_llm(_: User = Depends(admin)):
    return attempt("Language model", lambda: f"Connected. {LLM(0, ProjectSettings()).probe()} answered.")


class ImagesIn(BaseModel):
    settings: Images
    keys: dict[str, str | None] = {}  # "vision" and "docling"; empty keeps the saved one, null removes it


@app.get("/api/images")
def get_images(_: User = Depends(admin)):
    im, held = pictures.setup()
    return {"settings": im.model_dump(), "schema": Images.model_json_schema(), "keys": {k: bool(held.get(k)) for k in ("vision", "docling")}}


@app.put("/api/images")
def save_images(data: ImagesIn, u: User = Depends(admin)):
    if data.settings.base_url and not data.settings.model:
        raise HTTPException(422, "Name the model that reads the pictures.")
    if bad := set(data.keys) - {"vision", "docling"}:
        raise HTTPException(422, f"unknown keys: {sorted(bad)}")
    with session() as s:
        row = s.get(ServerSettings, 1) or ServerSettings(id=1, llm={}, llm_key="")
        if data.settings.model_dump() != Images.model_validate(row.images or {}).model_dump() or any(v != "" for v in data.keys.values()):
            again(s)  # what could not be read before may work now
        old = Images.model_validate(row.images or {})
        held = unseal(row.llm_key)
        for name, url in (("vision", "base_url"), ("docling", "docling_url")):
            if data.keys.get(name, "") != "":
                held[name] = (data.keys[name] or "").strip()
            elif urlsplit(getattr(old, url)).netloc != urlsplit(getattr(data.settings, url)).netloc:
                held.pop(name, None)  # a key never goes to another server
        row.images, row.llm_key = data.settings.model_dump(), seal(held)
        s.add(row)
    audit(u, "changed how pictures are read")
    return {}


def again(s, pid: int | None = None) -> int:
    """Let documents with parts that could not be read wait for the next wiki update."""
    n = 0
    for x in s.scalars(select(Source).where(Source.unread != "", *([Source.project_id == pid] if pid else []))):
        x.status, n = "new", n + 1
    return n


@app.post("/api/images/test")
def test_images(_: User = Depends(admin)):
    return attempt("Pictures", pictures.check)


# ---- certificates ----------------------------------------------------------------------------

class CertIn(BaseModel):
    pem: str = Field(max_length=200_000)


class CertFrom(BaseModel):
    url: str = Field(max_length=500)


@app.get("/api/certificates")
def certificates(_: User = Depends(admin)):
    with session() as s:
        return [{"id": c.id, **net.describe(net.read_pem(c.pem)[0])} for c in s.scalars(select(Certificate).order_by(Certificate.id))]


@app.post("/api/certificates")
def add_certificate(data: CertIn, u: User = Depends(admin)):
    if "PRIVATE KEY" in data.pem:
        raise HTTPException(422, "This holds a private key. Paste only the certificate, and treat the key as leaked if it went anywhere else.")
    try:
        new = [(net.to_pem(c), net.describe(c)) for c in net.read_pem(data.pem)]
    except ValueError as e:
        raise HTTPException(422, f"Could not read this certificate: {e}"[:300]) from None
    with session() as s:
        known = set(s.scalars(select(Certificate.pem)))
        for pem, about in new:
            if pem not in known:
                s.add(Certificate(pem=pem))
                s.add(Audit(actor=u.name, action="trusted a certificate", target=f"{about['subject']} {about['fingerprint']}"))
    return {}


@app.delete("/api/certificates/{cid}")
def drop_certificate(cid: int, u: User = Depends(admin)):
    with session() as s:
        s.execute(delete(Certificate).where(Certificate.id == cid))
    audit(u, "removed a certificate", str(cid))
    return {}


@app.post("/api/certificates/show")
def show_certificate(data: CertFrom, _: User = Depends(admin)):
    """What a server presents, for a person to compare before they trust it. The last one covers renewals of the first."""
    try:
        chain = net.presented(data.url)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, OSError, KeyError) as e:
        raise HTTPException(422, f"Could not read the certificate: {net.reason(e)}"[:400]) from None
    return [{**net.describe(c), "pem": net.to_pem(c)} for c in chain]


# ---- groups ----------------------------------------------------------------------------------

class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=1000)


def one_group(gid: int) -> Group:
    with session() as s:
        g = s.get(Group, gid)
    if not g:
        raise HTTPException(404, "No such group.")
    return g


def members(project: int | None, group: int | None) -> list[int] | None:
    """The projects a page covers. None means all, and group 0 the projects without one."""
    if project:
        return [project]
    if group is None:
        return None
    with session() as s:
        return list(s.scalars(select(Project.id).where(Project.group_id == group if group else Project.group_id.is_(None))))


@app.get("/api/groups")
def groups(_: User = Depends(user)):
    with session() as s:
        return [{"id": g.id, "name": g.name, "description": g.description} for g in s.scalars(select(Group).order_by(Group.name))]


@app.post("/api/groups")
def add_group(data: GroupIn, u: User = Depends(admin)):
    try:
        with session() as s:
            s.add(g := Group(name=data.name.strip(), description=data.description))
            s.flush()
            gid = g.id
    except IntegrityError:
        raise HTTPException(409, "A group with this name exists.") from None
    audit(u, "created group", data.name)
    return {"id": gid}


@app.put("/api/groups/{gid}")
def save_group(gid: int, data: GroupIn, u: User = Depends(admin)):
    one_group(gid)
    try:
        with session() as s:
            g = s.get(Group, gid)
            g.name, g.description = data.name.strip(), data.description
    except IntegrityError:
        raise HTTPException(409, "A group with this name exists.") from None
    audit(u, "changed group", data.name)
    return {}


def group_view(g: Group) -> dict:
    held = {k: v for k, v in scope.flat(g.settings or {}).items() if k not in scope.OWN_ONLY}
    return {"id": g.id, "name": g.name, "settings": ProjectSettings.model_validate(scope.nest(held)).model_dump(), "own": sorted(held), "not_here": sorted(scope.OWN_ONLY)}


@app.get("/api/groups/{gid}/settings")
def get_group_settings(gid: int, _: User = Depends(admin)):
    return group_view(one_group(gid))


class GroupPatch(BaseModel):
    settings: dict = {}


@app.patch("/api/groups/{gid}/settings")
def save_group_settings(gid: int, data: GroupPatch, u: User = Depends(admin)):
    g, sent = one_group(gid), scope.flat(data.settings)
    if bad := scope.OWN_ONLY & set(sent):
        raise HTTPException(422, f"{', '.join(sorted(bad))} can only be set on a project.")
    values = scope.flat(check_settings(scope.nest(scope.flat(g.settings or {}) | sent), "github"))
    held = {k: values[k] for k in {**scope.flat(g.settings or {}), **sent}}
    with session() as s:
        g = s.get(Group, gid)
        g.settings = scope.nest(scope.differing(held, scope.defaults()))
    audit(u, "changed group settings", g.name)
    return group_view(g)


@app.delete("/api/groups/{gid}")
def drop_group(gid: int, u: User = Depends(admin)):
    """Only the group goes. Its projects stay, without a group, and keep working with the settings they have now."""
    g = one_group(gid)
    with session() as s:
        now_ = {p.id: scope.keep(p) for p in s.scalars(select(Project).where(Project.group_id == gid))}
    with session() as s:
        for pid, held in now_.items():
            s.get(Project, pid).settings = held
        s.execute(update(Project).where(Project.group_id == gid).values(group_id=None))
        s.execute(delete(Group).where(Group.id == gid))
    audit(u, "deleted group", g.name)
    return {}


# ---- projects --------------------------------------------------------------------------------

class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    clone_url: str = Field("", max_length=500)  # or the provider, the repository and settings.api_url
    provider: str = Field("", pattern="^(|github|bitbucket_cloud|bitbucket_dc)$")
    repo: str = Field("", pattern=r"^(|[~\w.-]+/[\w.-]+)$", max_length=200)
    enabled: bool = True
    settings: dict = {}
    secrets: dict[str, str | None] = {}
    group_id: int | None = None


class ProjectPatch(BaseModel):
    """Only what one settings page changes. The rest stays as it is."""
    name: str | None = Field(None, min_length=1, max_length=120)
    clone_url: str = Field("", max_length=500)
    provider: str | None = Field(None, pattern="^(github|bitbucket_cloud|bitbucket_dc)$")
    repo: str | None = Field(None, pattern=r"^[~\w.-]+/[\w.-]+$", max_length=200)
    enabled: bool | None = None
    settings: dict = {}  # a section may hold only some of its fields
    secrets: dict[str, str | None] = {}  # null removes one
    group_id: int | None = None  # null takes it out of its group, if sent


def place(data: ProjectIn | ProjectPatch) -> None:
    """Fill in what the clone URL and the token say about the host."""
    if data.clone_url:
        try:
            a = address.read(data.clone_url)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        data.provider, data.repo, data.settings = a.provider, a.repo, {**data.settings, "api_url": a.api_url}
    if token := data.secrets.get("token"):
        # One login at a time: a new token replaces a GitHub App or an account email.
        mail, colon, rest = token.partition(":")
        both = colon and "@" in mail and data.clone_url
        data.secrets = {"email": mail if both else None, "app_id": None, "app_private_key": None, **data.secrets, "token": rest if both else token}


def check_settings(raw: dict, provider: str) -> dict:
    try:
        cfg = ProjectSettings.model_validate(raw)
    except ValidationError as e:
        raise HTTPException(422, "; ".join(f"{'.'.join(str(x) for x in i['loc'])}: {i['msg']}" for i in e.errors()[:5])) from None
    for url in (cfg.api_url, cfg.knowledge.confluence_url, cfg.knowledge.jira_url):
        if url and not re.match(r"https?://[^/\s]+", url):
            raise HTTPException(422, f"{url} is not a web address")
    if provider == "bitbucket_dc" and not cfg.api_url:
        raise HTTPException(422, "Bitbucket Data Center needs its server address.")
    return cfg.model_dump()


def own_settings(own: dict, sent: dict, group: int | None, provider: str) -> dict:
    """What to store for a project. A value that matches its group, or the built-in one, is not stored, so it follows later changes there."""
    held, sent = scope.flat(own), scope.flat(sent)
    held |= sent
    theirs = scope.shared(group, scope.nest(held))
    values = scope.flat(check_settings(scope.nest(theirs | held), provider))
    above = scope.defaults() | theirs
    return scope.nest({k: values[k] for k in held if k not in sent or values[k] != above.get(k)})


def one(pid: int) -> Project:
    with session() as s:
        p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "No such project.")
    return p


def view(p: Project) -> dict:
    held = split_logins(unseal(p.secrets))
    with session() as s:  # each delivery id starts with the project's id
        picked = dict(s.execute(select(Pick.kind, func.count(Pick.id)).where(Pick.project_id == p.id, Pick.mode != "none").group_by(Pick.kind)).all())
        event = s.scalar(select(func.max(Delivery.created_at)).where(Delivery.id.startswith(f"{p.id}:"), Delivery.created_at >= p.created_at))
    return {"id": p.id, "group_id": p.group_id, "last_event": event, "picked": picked, "slug": p.slug, "name": p.name, "provider": p.provider, "repo": p.repo, "clone_url": address.clone_url(p.provider, p.repo, scope.of(p).api_url), "enabled": p.enabled, "hook": f"{settings.public_url}/hooks/{p.slug}",
            "settings": scope.of(p).model_dump(), "own": sorted(scope.flat(p.settings or {})), "from_group": scope.shared(p.group_id, p.settings or {}), "secrets": {k: bool(held.get(k)) for k in SECRET_NAMES}, "indexed": p.graph_sha[:10]}


@app.get("/api/schema")
def schema(_: User = Depends(user)):
    return {"settings": ProjectSettings.model_json_schema(), "secrets": SECRET_NAMES, "prompts": prompts.DEFAULTS, "default_model": LLM(0, ProjectSettings()).model, "default_image": settings.default_image}


@app.get("/api/projects")
def projects(_: User = Depends(user)):
    with session() as s:
        rows = s.scalars(select(Project).order_by(Project.name)).all()
        last = {r.project_id: r for r in s.scalars(select(Run).where(Run.id.in_(select(func.max(Run.id)).where(Run.status != "trial").group_by(Run.project_id))))}
    return [{"id": p.id, "name": p.name, "slug": p.slug, "provider": p.provider, "repo": p.repo, "enabled": p.enabled, "group_id": p.group_id, "indexed": bool(p.graph_sha),
             "last": {"id": r.id, "status": r.status, "verdict": r.verdict, "at": r.created_at} if (r := last.get(p.id)) else None} for p in rows]


@app.post("/api/projects")
def create_project(data: ProjectIn, u: User = Depends(admin)):
    place(data)
    if not data.provider or not data.repo:
        raise HTTPException(422, "The clone URL is missing.")
    if data.group_id:
        one_group(data.group_id)
    cfg = own_settings({}, data.settings, data.group_id, data.provider)
    base = re.sub(r"[^a-z0-9]+", "-", data.name.lower()).strip("-")[:40] or "project"
    held = {k: v for k, v in data.secrets.items() if k in SECRET_NAMES and v}
    held.setdefault("webhook_secret", pysecrets.token_urlsafe(32))
    with session() as s:
        slug = base
        while s.scalar(select(Project.id).where(Project.slug == slug)):
            slug = f"{base}-{pysecrets.token_hex(3)}"
        p = Project(slug=slug, name=data.name, provider=data.provider, repo=data.repo, enabled=data.enabled, settings=cfg, secrets=seal(held), group_id=data.group_id)
        s.add(p)
        s.flush()
    audit(u, "created project", p.name)
    if held.get("token") or held.get("app_id"):
        enqueue(p.id, "index", "index")
        enqueue(p.id, "style", "style")
    return {**view(p), "webhook_secret": held["webhook_secret"]}  # shown this one time


@app.get("/api/projects/{pid}")
def get_project(pid: int, _: User = Depends(admin)):
    return view(one(pid))


@app.patch("/api/projects/{pid}")
def save_project(pid: int, data: ProjectPatch, u: User = Depends(admin)):
    p = one(pid)
    place(data)
    held, new = split_logins(unseal(p.secrets)), dict(data.secrets)
    group = data.group_id if "group_id" in data.model_fields_set else p.group_id
    if group:
        one_group(group)
    own = dict(scope.keep(p) if p.group_id and not group else p.settings or {})  # on leaving a group nothing changes
    provider = data.provider or p.provider
    was = scope.of(p).api_url
    if provider != p.provider or urlsplit(data.settings.get("api_url", was)).netloc != urlsplit(was).netloc:  # another host's login must not go to the new one
        new = {**dict.fromkeys(HOST_LOGIN), **new}
    if provider != p.provider:
        own.pop("api_url", None)
    cfg = own_settings(own, data.settings, group, provider)
    for k, v in new.items():
        if k in SECRET_NAMES:
            held.pop(k, None) if v is None else held.__setitem__(k, v)
    if not held.get("webhook_secret"):
        raise HTTPException(422, "The webhook needs a secret.")
    with session() as s:
        p = s.get(Project, pid)
        p.name, p.provider, p.repo = data.name or p.name, provider, data.repo or p.repo
        p.enabled = p.enabled if data.enabled is None else data.enabled
        p.group_id = group
        p.settings, p.secrets = cfg, seal(held)
    audit(u, "changed settings", p.name + (f" (secrets: {', '.join(sorted(data.secrets))})" if data.secrets else ""))
    return view(p)


@app.post("/api/projects/{pid}/webhook-secret")
def renew_webhook_secret(pid: int, u: User = Depends(admin)):
    p = one(pid)
    secret = pysecrets.token_urlsafe(32)
    with session() as s:
        s.get(Project, pid).secrets = seal({**split_logins(unseal(p.secrets)), "webhook_secret": secret})
    audit(u, "made a new webhook secret", p.name)
    return {"webhook_secret": secret}  # shown this one time


@app.delete("/api/projects/{pid}")
def drop_project(pid: int, u: User = Depends(admin)):
    p = one(pid)
    with session() as s:
        for t in (Job, Edge, Node, FindingRow, db.Usage, KeptRule, Learning, StyleTemplate, Source, Pick, Picture, WikiPage, Run, PullRequest):
            s.execute(delete(t).where(t.project_id == pid))
        s.execute(delete(Delivery).where(Delivery.id.startswith(f"{pid}:")))
        s.execute(delete(Project).where(Project.id == pid))
    gitops.remove(gitops.settings.data_dir / "repos" / f"{pid}.git")  # where the worker runs elsewhere, it does this itself
    audit(u, "deleted project", p.name)
    return {}


@app.delete("/api/projects/{pid}/reviews")
def clear_reviews(pid: int, u: User = Depends(admin)):
    """Forget the reviews. Open pull requests stay known, so the next review updates its summary comment and a pause stays on."""
    p = one(pid)
    with session() as s:
        if s.scalar(select(Job.id).where(Job.project_id == pid, Job.kind == "review", Job.status == "running").limit(1)):
            raise HTTPException(409, "A review is running. Try again when it is done.")
        s.execute(delete(FindingRow).where(FindingRow.project_id == pid))
        n = s.execute(delete(Run).where(Run.project_id == pid)).rowcount
        s.execute(delete(PullRequest).where(PullRequest.project_id == pid, PullRequest.state != "open"))
        s.execute(delete(Job).where(Job.project_id == pid, Job.kind == "review", Job.status.in_(("done", "failed", "cancelled"))))
    audit(u, "cleared reviews", f"{p.name} ({n})")
    return {"removed": n}


@app.post("/api/projects/{pid}/test")
def test_project(pid: int, only: str = "", _: User = Depends(admin)):
    """Try the connections this project uses, or one of them, with the saved settings."""
    p = one(pid)
    cfg, held = scope.of(p), split_logins(unseal(p.secrets))
    docs = sources.Atlassian(cfg.knowledge, held)
    steps = {"code": ("Git repo", lambda: f"Connected. The default branch is {default_branch(connect(p.provider, p.repo, held, cfg.api_url))}."),
             "model": ("Language model", (lambda: f"Connected. {LLM(pid, cfg).probe()} answered.") if cfg.review.ai else None),
             "confluence": ("Confluence", docs.check_confluence if cfg.knowledge.confluence_url else None),
             "jira": ("Jira", docs.check_jira if cfg.knowledge.jira_url else None)}
    if only and only not in steps:
        raise HTTPException(404)
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(lambda x: attempt(*x), [steps[only]] if only else steps.values()))


def attempt(name: str, step) -> dict:
    if not step:
        return {"name": name, "ok": None, "message": "Not set up."}
    try:
        return {"name": name, "ok": True, "message": step()}
    except (ProviderError, GitError, LLMUnavailable, httpx.HTTPError, httpx.InvalidURL, RuntimeError, ValueError, KeyError, OSError) as e:
        kind, _ = net.explain(e)
        return {"name": name, "ok": False, "message": (str(e) if isinstance(e, LLMUnavailable) else net.reason(e))[:600], **({"tls": kind} if kind else {})}


class ReviewIn(BaseModel):
    number: int = Field(ge=1)
    trial: Prompts | None = None  # prompts to try without posting anything


@app.post("/api/projects/{pid}/review")
def start_review(pid: int, data: ReviewIn, u: User = Depends(admin)):
    p = one(pid)
    if data.trial:
        enqueue(pid, "review", f"trial-{data.number}", {"number": data.number, "trial": data.trial.model_dump()})
    else:
        enqueue(pid, "review", f"pr-{data.number}", {"number": data.number, "forced": True})
    audit(u, "tried prompts" if data.trial else "started a review", f"{p.name} #{data.number}")
    return {}


@app.post("/api/projects/{pid}/index")
def start_index(pid: int, _: User = Depends(admin)):
    one(pid)
    enqueue(pid, "index", "index")
    return {}


# ---- code style ------------------------------------------------------------------------------

@app.get("/api/projects/{pid}/style")
def get_style(pid: int, _: User = Depends(user)):
    """What was learned from the existing code. What the team sets is part of the project's settings."""
    one(pid)
    with session() as s:
        t = s.get(StyleTemplate, pid)
    return {"learned": t.data if t else {}, "sha": t.sha[:10] if t else "", "at": t.at if t else None, "error": t.error if t else "", "job": job_view(last(pid, "style"))}


@app.post("/api/projects/{pid}/style/learn")
def learn_style(pid: int, u: User = Depends(admin)):
    p = one(pid)
    enqueue(pid, "style", "style")
    audit(u, "started learning the code style", p.name)
    return {}


# ---- jobs ------------------------------------------------------------------------------------

def job_title(j: Job) -> str:
    n = j.payload.get("number") or (j.payload.get("event") or {}).get("number")
    return {"review": f"{'Prompt trial' if j.payload.get('trial') else 'Review'} of #{n}", "chat": f"Answer to a comment on #{n}", "likes": f"Reading likes on #{n}", "index": "Code graph", "style": "Learning the code style",
            "sync": f"Reading {str(j.payload.get('kind', '')).capitalize()}", "wiki": "Wiki update" if j.payload.get("sync") else "Wiki build"}.get(j.kind, j.kind)


def job_view(j: Job | None, project: str = "") -> dict | None:
    """`state` is the status, or what is about to happen: pausing, cancelling or retrying."""
    if not j:
        return None
    state = {"pause": "pausing", "cancel": "cancelling"}.get(j.wish, "running") if j.status == "running" else "retrying" if j.status == "queued" and j.error else j.status
    can = {"pause": j.kind in ("wiki", "sync") and state in ("queued", "running", "retrying"), "resume": state in ("paused", "pausing"), "cancel": state in ("queued", "running", "retrying", "paused", "pausing"),
           "retry": state in ("failed", "cancelled", "retrying") and j.kind != "chat"}
    return {"id": j.id, "kind": j.kind, "title": job_title(j), "project_id": j.project_id, "project": project, "state": state, "active": j.status in ("queued", "running"), "step": j.step, "done": j.done, "total": j.total,
            "error": j.error, "attempts": j.attempts, "at": j.created_at, "started": j.started_at, "finished": j.finished_at, "next_try": j.run_after if state == "retrying" else None, "can": [k for k, v in can.items() if v]}


@app.get("/api/jobs")
def list_jobs(project: int | None = None, group: int | None = None, _: User = Depends(user)):
    ids = members(project, group)
    q = select(Job, Project.name).join(Project, Project.id == Job.project_id)
    q = q if ids is None else q.where(Job.project_id.in_(ids))
    with session() as s:
        active = s.execute(q.where(Job.status.in_(ACTIVE)).order_by(Job.id.desc()).limit(200)).all()
        ended = s.execute(q.where(Job.status.not_in(ACTIVE)).order_by(Job.id.desc()).limit(100)).all()
    order = {"running": 0, "paused": 1, "queued": 2}
    return [job_view(j, name) for j, name in [*sorted(active, key=lambda x: (order[x[0].status], x[0].id)), *ended]]


@app.get("/api/jobs/{jid}")
def get_job(jid: int, after: int = 0, _: User = Depends(user)):
    """A job and the lines of its log after the one with this id: the newest 500 at first."""
    with session() as s:
        j = s.get(Job, jid)
        if not j:
            raise HTTPException(404, "This job is no longer here.")
        q = select(JobLog).where(JobLog.job_id == jid, JobLog.id > after)
        lines = s.scalars(q.order_by(JobLog.id).limit(500)).all() if after else s.scalars(q.order_by(JobLog.id.desc()).limit(500)).all()[::-1]
        name = s.scalar(select(Project.name).where(Project.id == j.project_id))
    return {**job_view(j, name), "log": [{"id": x.id, "at": x.at, "level": x.level, "text": x.text} for x in lines]}


@app.post("/api/jobs/{jid}/{do}")
def steer_job(jid: int, do: str = Path_(pattern="^(pause|resume|cancel|retry)$"), u: User = Depends(admin)):
    with session() as s:
        j = s.get(Job, jid)
    if not j or do not in job_view(j)["can"]:
        raise HTTPException(409, "This is no longer possible. The job has moved on.")
    if do == "retry" and jobs.now_please(jid):
        new = jid
    elif do == "retry":
        goes_on = {"since": j.payload.get("since") or j.started_at.isoformat()} if j.kind in ("sync", "wiki") and j.started_at else {}
        new = enqueue(j.project_id, j.kind, j.key.split(":", 2)[2] if j.key else "", {**j.payload, **goes_on, **({"forced": True} if j.kind == "review" else {})})
    elif not getattr(jobs, do)(jid):
        raise HTTPException(409, "This is no longer possible. The job has moved on.")
    else:
        new = jid
    audit(u, {"pause": "paused", "resume": "resumed", "cancel": "cancelled", "retry": "started again"}[do] + " a job", job_title(j))
    return get_job(new, 0, u)


# ---- runs ------------------------------------------------------------------------------------

@app.get("/api/runs")
def runs(project: int | None = None, group: int | None = None, _: User = Depends(user)):
    ids = members(project, group)
    mine = lambda q, t: q if ids is None else q.where(t.project_id.in_(ids))  # noqa: E731
    with session() as s:
        rows = s.execute(mine(select(Run, PullRequest, Project.name).join(PullRequest, PullRequest.id == Run.pr_id).join(Project, Project.id == Run.project_id), Run).order_by(Run.id.desc()).limit(100)).all()
        waiting = s.scalar(mine(select(func.count(Job.id)).where(Job.status == "queued"), Job))
        failed = s.execute(mine(select(Job, Project.name).join(Project, Project.id == Job.project_id).where(Job.status == "failed"), Job).order_by(Job.id.desc()).limit(5)).all()
    return {"waiting": waiting, "failed": [{"kind": j.kind, "project": name, "error": j.error, "at": j.created_at} for j, name in failed],
            "runs": [{"id": r.id, "project": name, "project_id": r.project_id, "number": pr.number, "title": pr.title, "author": pr.author, "pr_state": pr.state, "status": r.status, "verdict": r.verdict,
                      "at": r.created_at, "trial": bool(r.summary.get("trial")), "seconds": r.metrics.get("seconds"), "open": r.metrics.get("open")} for r, pr, name in rows]}


@app.get("/api/runs/{rid}")
def run_detail(rid: int, _: User = Depends(user)):
    with session() as s:
        r = s.get(Run, rid)
        if not r:
            raise HTTPException(404, "No such run.")
        pr, p = s.get(PullRequest, r.pr_id), s.get(Project, r.project_id)
        rows = s.scalars(select(FindingRow).where(FindingRow.pr_id == r.pr_id).order_by(FindingRow.id)).all()
        job = s.get(Job, r.job_id) if r.job_id else None
    trial = bool(r.summary.get("trial"))
    keys = ("id", "tool", "rule", "category", "severity", "path", "line", "end_line", "message", "fix", "suggestion", "status")
    found = [{"status": "open", **{k: f.get(k) for k in keys if k not in ("id", "status")}} for f in r.summary.get("findings", [])] if trial else [{k: getattr(f, k) for k in keys} for f in rows]
    return {"id": r.id, "project": p.name, "project_id": p.id, "number": pr.number, "title": pr.title, "url": pr.url if pr.url.startswith(("https://", "http://")) else "", "author": pr.author, "sha": r.head_sha, "status": r.status,
            "verdict": r.verdict, "summary": {k: v for k, v in r.summary.items() if k != "findings"}, "trial": trial, "tools": r.tools, "metrics": r.metrics, "error": r.error, "at": r.created_at,
            "findings": found, "job": job_view(job)}


class FindingPatch(BaseModel):
    status: str = Field(pattern="^(open|dismissed)$")


@app.patch("/api/findings/{fid}")
def patch_finding(fid: int, data: FindingPatch, u: User = Depends(admin)):
    with session() as s:
        f = s.get(FindingRow, fid)
        if not f:
            raise HTTPException(404)
        f.status, f.closed_at = data.status, now() if data.status == "dismissed" else None
        if data.status == "dismissed":
            learn.withdraw(s, f.id)
    audit(u, f"set a finding to {data.status}", f"{f.tool}/{f.rule} {f.path}")
    return {}


@app.get("/api/metrics")
def get_metrics(project: int | None = None, group: int | None = None, days: int = 30, _: User = Depends(user)):
    return metrics.overview(members(project, group), min(max(days, 7), 365))


# ---- knowledge -------------------------------------------------------------------------------

def wiki_state(p: Project) -> dict:
    cfg = scope.of(p)
    job, built = last(p.id, "wiki"), last(p.id, "wiki", status="done")
    with session() as s:
        waiting = s.scalars(select(Source).where(Source.project_id == p.id, Source.status != "compiled")).all()
        unread = s.scalar(select(func.count(Source.id)).where(Source.project_id == p.id, or_(Source.note != "", Source.unread != "")))
    sizes, pics = [len(x.text) for x in waiting], pictures.unread(p.id, waiting)
    tokens, seeing = wiki.estimate(sizes), [n * pics for n in pictures.TOKENS]
    rate, im = price(LLM(p.id, cfg).model, server()[0]), pictures.setup()[0]
    return {"job": job_view(job), "built_at": built.finished_at or built.claimed_at if built else None, "waiting": len(sizes), "pictures": pics, "unread": unread,
            "tokens": sum(tokens) + sum(seeing), "cost": round((tokens[0] * rate[0] + tokens[1] * rate[1] + seeing[0] * im.price_input + seeing[1] * im.price_output) / 1e6, 2) if any(rate) else None,
            "every": cfg.knowledge.update, "next": next_wiki_update(p.id, cfg.knowledge.update)}


@app.post("/api/projects/{pid}/build-wiki")
def build_wiki(pid: int, u: User = Depends(admin)):
    """Take in the documents that wait. The first time this builds the wiki."""
    p = one(pid)
    if not wiki.waiting(pid):
        raise HTTPException(422, "No documents are waiting. Add files, or pick pages from Confluence or Jira first.")
    enqueue(pid, "wiki", "wiki")
    audit(u, "started a wiki build", p.name)
    return {}


@app.get("/api/projects/{pid}/wiki")
def get_wiki(pid: int, _: User = Depends(user)):
    p = one(pid)
    with session() as s:
        src = s.scalars(select(Source).where(Source.project_id == pid).order_by(Source.id.desc())).all()
    return {"build": wiki_state(p), "pages": [{"id": p.id, "slug": p.slug, "title": p.title, "body": p.body, "rules": p.rules, "sources": p.source_ids, "locked": p.locked, "at": p.updated_at} for p in wiki.all_pages(pid).values()],
            "sources": [{"id": x.id, "kind": x.kind, "title": x.title, "url": x.url if x.url.startswith("http") else "", "status": x.status, "size": len(x.text), "at": x.updated_at, "pictures": len(x.pictures), "note": x.missing} for x in src]}


# Confluence and Jira are browsed, picked, read and cleared separately, in the same way.
SERVICE = Path_(pattern="^(confluence|jira)$")


class Item(BaseModel):
    node: str = Field(min_length=1, max_length=620)
    title: str = Field("", max_length=500)
    trail: list[str] = Field(default_factory=list, max_length=100)


class PicksIn(BaseModel):
    items: list[Item] = Field(default_factory=list, max_length=500)
    mode: str = Field("tree", pattern="^(tree|one)$")
    dry: bool = False


def checked(kind: str, items: list[Item]) -> list[Item]:
    for i in items:
        if bad := [x for x in (i.node, *i.trail) if not sources.NODE[kind].fullmatch(x)]:
            raise HTTPException(422, f"{bad[0][:80]} is not a place in {kind.capitalize()}")
    return items


def service(p: Project, kind: str) -> sources.Atlassian:
    a = sources.Atlassian(scope.of(p).knowledge, split_logins(unseal(p.secrets)))
    if not a.site(kind).url:
        raise HTTPException(409, f"{kind.capitalize()} is not set up. Add its address and token in this project's settings.")
    return a


@app.get("/api/projects/{pid}/browse/{kind}")
def browse(pid: int, kind: str = SERVICE, node: str = "", _: User = Depends(admin)):
    """One level of the Confluence or Jira tree, straight from there, with what the wiki has of it."""
    p = one(pid)
    if node:
        checked(kind, [Item(node=node)])
    a = service(p, kind)
    try:
        rows, more = a.children(kind, node)
    except (RuntimeError, httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as e:
        raise HTTPException(502, (net.reason(e) if not isinstance(e, KeyError | TypeError) else f"{kind.capitalize()} sent an answer in an unknown form")[:600]) from None
    with session() as s:
        have = s.execute(select(Source.external_id, Source.status, Source.trail).where(Source.project_id == pid, Source.kind == kind)).all()
        modes = wiki.modes(s, pid, kind)
    status, inside = {i: st for i, st, _ in have}, defaultdict(int)
    for _, _, trail in have:
        for x in set(trail):
            inside[x] += 1
    return {"more": more, "rows": [{**n.view(), "status": status.get(n.id, ""), "inside": inside[n.id], "mode": modes.get(n.id, "")} for n in rows]}


@app.get("/api/projects/{pid}/picks/{kind}")
def get_picks(pid: int, kind: str = SERVICE, _: User = Depends(user)):
    p = one(pid)
    job = last_read(pid, kind)
    with session() as s:
        rows = s.scalars(select(Pick).where(Pick.project_id == pid, Pick.kind == kind).order_by(Pick.id)).all()
        docs = s.execute(select(Source.external_id, Source.trail).where(Source.project_id == pid, Source.kind == kind)).all()
    return {"set_up": bool(getattr(scope.of(p).knowledge, f"{kind}_url")), "job": job_view(job), "rate": getattr(scope.of(p).knowledge, f"{kind}_rate"),
            "picks": [{"node": x.node, "title": x.title or x.node, "trail": x.trail, "mode": x.mode, "note": x.note, "documents": sum(x.node == i or x.node in t for i, t in docs)} for x in rows]}


@app.post("/api/projects/{pid}/picks/{kind}")
def add_picks(pid: int, data: PicksIn, kind: str = SERVICE, u: User = Depends(admin)):
    """Choose what goes into the wiki, and read it. The documents then wait for a wiki build."""
    p = one(pid)
    service(p, kind)
    if not data.items:
        raise HTTPException(422, "Tick something first.")
    for i in checked(kind, data.items):
        wiki.pick(pid, kind, i.node, i.title, i.trail, data.mode)
    enqueue(pid, "sync", kind, {"kind": kind})
    audit(u, f"picked {kind} pages for the wiki", f"{p.name}: {', '.join(i.title or i.node for i in data.items)}"[:500])
    return {}


@app.post("/api/projects/{pid}/clear/{kind}")
def clear_picks(pid: int, data: PicksIn, kind: str = SERVICE, u: User = Depends(admin)):
    """Take places out of the wiki, with what it holds from there. Without items, all of Confluence or Jira. Nothing changes there."""
    p = one(pid)
    done = wiki.clear(pid, kind, [(i.node, i.title, i.trail) for i in checked(kind, data.items)], data.dry)
    if not data.dry:
        audit(u, f"cleared {kind} pages from the wiki", f"{p.name}: {', '.join(i.title or i.node for i in data.items) or 'all'}"[:500])
    return done


@app.post("/api/projects/{pid}/sync/{kind}")
def start_sync(pid: int, kind: str = SERVICE, _: User = Depends(admin)):
    service(one(pid), kind)
    enqueue(pid, "sync", kind, {"kind": kind})
    return {}


@app.post("/api/projects/{pid}/clear-wiki")
def clear_wiki(pid: int, u: User = Depends(admin)):
    p = one(pid)
    wiki.clear_all(pid)
    audit(u, "cleared the wiki", p.name)
    return {}


@app.post("/api/projects/{pid}/read-pictures")
def read_pictures(pid: int, _: User = Depends(admin)):
    one(pid)
    with session() as s:
        return {"documents": again(s, pid)}


@app.get("/api/sources/{sid}")
def get_source(sid: int, _: User = Depends(user)):
    """A document as the model reads it."""
    with session() as s:
        x = s.get(Source, sid)
    if not x:
        raise HTTPException(404, "This document is no longer here.")
    return {"id": x.id, "project_id": x.project_id, "kind": x.kind, "title": x.title, "url": x.url if x.url.startswith("http") else "", "note": x.missing, "at": x.updated_at, "text": pictures.shown(x)}


@app.post("/api/projects/{pid}/documents")
async def upload(pid: int, file: UploadFile, u: User = Depends(admin)):
    p = one(pid)
    data = await file.read(sources.MAX_UPLOAD + 1)
    if len(data) > sources.MAX_UPLOAD:
        raise HTTPException(413, "The file is over 25 MB.")
    try:
        doc = sources.read_upload(file.filename or "document.txt", data)
    except Exception as e:  # damaged files fail in many ways inside the parsers
        raise HTTPException(422, f"Could not read {file.filename}: {e}"[:300]) from None
    sid, fresh = wiki.add_source(pid, doc)
    audit(u, "added document", f"{p.name}: {doc.title}")
    return {"id": sid, "new": fresh}


@app.delete("/api/sources/{sid}")
def drop_source(sid: int, dry: bool = False, u: User = Depends(admin)):
    """Remove a document and what the wiki says because of it."""
    with session() as s:
        x = s.get(Source, sid)
    if not x:
        raise HTTPException(404, "This document is no longer here.")
    if x.kind in ("confluence", "jira"):
        done = wiki.clear(x.project_id, x.kind, [(x.external_id, x.title, x.trail)], dry)
    else:
        with session() as s:
            wiki.alone(s, x.project_id)
            done = wiki.forget(s, x.project_id, {sid})
            if dry:
                s.rollback()
    if not dry:
        audit(u, "removed document", x.title)
    return done


class PageIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(max_length=200_000)
    rules: list[str] = Field(default_factory=list, max_length=200)
    locked: bool = True


@app.put("/api/projects/{pid}/wiki/{slug}")
def save_page(pid: int, slug: str, data: PageIn, u: User = Depends(admin)):
    p = one(pid)
    slug = wiki.slugify(slug)
    with session() as s:
        row = s.scalar(select(WikiPage).where(WikiPage.project_id == pid, WikiPage.slug == slug))
        if not row:
            row = WikiPage(project_id=pid, slug=slug, source_ids=[])
            s.add(row)
        row.title, row.body, row.rules, row.locked, row.updated_at = data.title, data.body, [r for r in data.rules if r.strip()], data.locked, now()
    audit(u, "edited wiki page", f"{p.name}: {slug}")
    return {}


@app.delete("/api/projects/{pid}/wiki/{slug}")
def drop_page(pid: int, slug: str, u: User = Depends(admin)):
    with session() as s:
        s.execute(delete(WikiPage).where(WikiPage.project_id == pid, WikiPage.slug == slug))
    audit(u, "deleted wiki page", slug)
    return {}


@app.get("/api/projects/{pid}/graph")
def graph_view(pid: int, q: str = "", _: User = Depends(user)):
    p, g = one(pid), Graph(pid)
    ref = lambda n: {"name": n.name, "kind": n.kind, "path": n.path, "line": n.line}  # noqa: E731
    hits = [n for name, ns in g.by_name.items() if q and q.lower() in name.lower() for n in ns][:20]
    return {"job": job_view(last(pid, "index")), "branch": scope.of(p).branch, "built_from": p.graph_branch, "sha": p.graph_sha[:10], "nodes": len(g.nodes), "edges": sum(len(x) for x in g.out.values()), "groups": g.groups(),
            "hits": [{**ref(n), "signature": n.signature, "callers": [ref(c) for c in g.callers(n.id)[:30]], "callees": [ref(c) for c in g.callees(n.id)[:30]]} for n in hits]}


@app.get("/api/projects/{pid}/branches")
def list_branches(pid: int, _: User = Depends(admin)):
    p = one(pid)
    cfg = scope.of(p)
    try:
        names, default = gitops.branches(connect(p.provider, p.repo, split_logins(unseal(p.secrets)), cfg.api_url))
    except (ProviderError, GitError, httpx.HTTPError, OSError, subprocess.TimeoutExpired) as e:
        raise HTTPException(502, net.reason(e)[:600]) from None
    return {"branches": names, "default": default, "chosen": cfg.branch}


class BranchIn(BaseModel):
    branch: str = Field("", max_length=200, pattern=r"^$|^[^\s~^:?*\[\\-][^\s~^:?*\[\\]*$")


@app.put("/api/projects/{pid}/branch")
def set_branch(pid: int, data: BranchIn, u: User = Depends(admin)):
    """Choose the branch of the code graph, and build the graph from it."""
    one(pid)
    with session() as s:
        p = s.get(Project, pid)
        own = {k: v for k, v in (p.settings or {}).items() if k != "branch"}
        p.settings = {**own, **({"branch": data.branch} if data.branch else {})}
    enqueue(pid, "index", "index")
    audit(u, "chose the code graph's branch", f"{p.name}: {data.branch or 'the default one'}")
    return {}


class LearningIn(BaseModel):
    text: str = Field(min_length=3, max_length=2000)
    rule: str = Field("", max_length=220)
    path_glob: str = Field("", max_length=300)


@app.get("/api/projects/{pid}/learnings")
def learnings(pid: int, _: User = Depends(user)):
    with session() as s:
        return [{"id": x.id, "text": x.text, "rule": x.rule, "path_glob": x.path_glob, "author": x.author, "at": x.created_at, "kind": x.kind}
                for x in s.scalars(select(Learning).where(Learning.project_id == pid).order_by(Learning.id.desc()))]


@app.post("/api/projects/{pid}/learnings")
def add_learning(pid: int, data: LearningIn, u: User = Depends(admin)):
    one(pid)
    with session() as s:
        if data.rule:
            learn.silence(s, pid, data.rule, data.text, u.name, data.path_glob)
        else:
            s.add(Learning(project_id=pid, text=data.text, path_glob=data.path_glob, author=u.name))
    audit(u, "added preference", data.text[:80])
    return {}


@app.get("/api/projects/{pid}/noise")
def get_noise(pid: int, _: User = Depends(user)):
    on = scope.of(one(pid)).features.noise
    return {"on": on, "rules": learn.noisy(pid) if on else []}


class NoiseIn(BaseModel):
    rule: str = Field(min_length=3, max_length=220)
    silence: bool


@app.post("/api/projects/{pid}/noise")
def decide_noise(pid: int, data: NoiseIn, u: User = Depends(admin)):
    one(pid)
    found = next((x for x in learn.noisy(pid) if x["rule"] == data.rule), None)
    if not found:
        raise HTTPException(409, "This suggestion is no longer open.")
    with session() as s:
        if data.silence:
            learn.silence(s, pid, data.rule, f"Do not report {data.rule}. The team dismissed {found['dismissed']} of {found['decided']}.", u.name)
        else:
            s.merge(KeptRule(project_id=pid, rule=data.rule, at=now()))
    audit(u, "silenced a rule" if data.silence else "kept a rule", data.rule)
    return {}


@app.delete("/api/learnings/{lid}")
def drop_learning(lid: int, u: User = Depends(admin)):
    with session() as s:
        s.execute(delete(Learning).where(Learning.id == lid))
    audit(u, "removed preference", str(lid))
    return {}


# ---- pages -----------------------------------------------------------------------------------

@app.get("/healthz")
def health():
    with session() as s:
        s.execute(select(1))
    return {"ok": True}


@app.get("/{name}")
def asset(name: str):
    if name in ("app.js", "ui.js", "charts.js", "style.css", "inter.woff2", "inter-license.txt"):
        # Asked for again each time (a 304 if nothing changed), so an update never mixes old and new files.
        return FileResponse(WEB / name, headers={"Cache-Control": "no-cache"})
    raise HTTPException(404)


@app.get("/")
def home():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

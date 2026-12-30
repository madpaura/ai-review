"""Models behind the OpenAI formats: OpenAI's own Responses API, and Chat Completions as most other servers speak it."""
from __future__ import annotations

import base64
import json
import logging
import re
import time
from dataclasses import dataclass, field

import httpx
from pydantic import BaseModel

from . import net

log = logging.getLogger(__name__)
OPENAI_URL = "https://api.openai.com/v1"
RETRY = {429, 500, 502, 503, 504, 529}
# Options that some servers or models refuse, and the words their refusal contains. We go on without the option.
OPTIONAL = {"format": ("response_format", "json_schema", "text.format", "schema"), "effort": ("reasoning", "effort", "think"), "include": ("include", "encrypted")}


class ApiError(RuntimeError):
    pass


@dataclass
class Call:
    id: str
    name: str
    input: object


@dataclass
class Reply:
    model: str
    text: str = ""
    calls: list[Call] = field(default_factory=list)
    refused: bool = False
    cut_off: bool = False
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0


def strict_schema(model: type[BaseModel]) -> dict:
    """The JSON schema in the form strict mode accepts: closed objects, every field required, no titles."""
    def walk(x):
        if isinstance(x, list):
            return [walk(i) for i in x]
        if not isinstance(x, dict):
            return x
        out = {k: ({n: walk(s) for n, s in v.items()} if k in ("properties", "$defs") else walk(v)) for k, v in x.items() if k not in ("title", "default")}
        if "properties" in out:
            out |= {"additionalProperties": False, "required": list(out["properties"])}
        return out
    return walk(model.model_json_schema())


def find_json(text: str) -> str:
    """The object in a reply that may have a fence or a sentence around it."""
    a, b = text.find("{"), text.rfind("}")
    return text[a:b + 1] if 0 <= a < b else text


class Talk:
    """One exchange with the model. `send` returns its next move, `result` answers a tool call."""

    def __init__(self, provider: str, base_url: str, key: str, model: str, system: str, prompt: str, schema: type[BaseModel] | None, tools: list[dict], effort: str,
                 tries: int = 4, timeout: float = 1200, verify: bool = True, images: list[bytes] = ()):
        self.responses = provider == "openai"
        self.url = (base_url or OPENAI_URL).rstrip("/") + ("/responses" if self.responses else "/chat/completions")
        self.http = net.client(verify, timeout=httpx.Timeout(timeout, connect=15), headers={"Authorization": f"Bearer {key}"} if key else {})
        self.model, self.system, self.effort, self.tries = model, system, effort, tries
        self.tools = [{"name": t["name"], "description": t["description"], "parameters": t["input_schema"]} for t in tools]
        self.schema = strict_schema(schema) if schema else None
        urls = ["data:image/png;base64," + base64.b64encode(i).decode() for i in images]
        seen = [{"type": "input_image", "image_url": u} if self.responses else {"type": "image_url", "image_url": {"url": u}} for u in urls]
        self.items: list[dict] = [{"role": "user", "content": [*seen, {"type": "input_text" if self.responses else "text", "text": prompt}] if seen else prompt}]
        self.final = False  # no more lookups
        self.dropped: set[str] = set()
        if self.schema and not self.responses:
            # Many servers cannot offer tools and enforce a schema in one request, so the schema is also in the text.
            self.system += f"\n\nWhen you are done, reply with one JSON object and nothing else. It must match this JSON schema:\n<schema>{json.dumps(self.schema)}</schema>"

    def body(self) -> dict:
        tools = [] if self.final else self.tools
        fmt = {"name": "answer", "schema": self.schema, "strict": True} if self.schema and "format" not in self.dropped else None
        effort = self.effort if "effort" not in self.dropped else ""
        if self.responses:
            return {"model": self.model, "instructions": self.system, "input": self.items, "store": False,
                    **({"include": ["reasoning.encrypted_content"]} if "include" not in self.dropped else {}),
                    **({"tools": [{"type": "function", "strict": True, **t} for t in tools]} if tools else {}),
                    **({"text": {"format": {"type": "json_schema", **fmt}}} if fmt else {}), **({"reasoning": {"effort": effort}} if effort else {})}
        return {"model": self.model, "messages": [{"role": "system", "content": self.system}, *self.items],
                **({"tools": [{"type": "function", "function": t} for t in tools]} if tools else {}),
                **({"response_format": {"type": "json_schema", "json_schema": fmt}} if fmt and not tools else {}), **({"reasoning_effort": effort} if effort else {})}

    def send(self) -> Reply:
        d = self.post()
        try:
            return self.read_response(d) if self.responses else self.read_chat(d)
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            raise ApiError(f"the model server sent an answer in an unknown format ({type(e).__name__})") from None

    def post(self) -> dict:
        tried = 0
        while True:
            tried += 1
            try:
                r = self.http.post(self.url, json=self.body())
            except httpx.ReadTimeout:
                raise ApiError("the model did not answer in time") from None
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                if tried >= self.tries or isinstance(e, httpx.UnsupportedProtocol | httpx.InvalidURL) or net.explain(e)[0] not in ("", "other"):
                    raise ApiError(f"cannot reach the model: {net.reason(e)}") from e
                time.sleep(2 ** tried)
                continue
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError:
                    raise ApiError("the server address does not answer like a model API") from None
            text = message(r)
            if r.status_code in (400, 422) and (off := self.refused_option(text)):
                log.info("%s does not accept %s, going on without it", self.model, off)
                self.dropped.add(off)
                tried -= 1
                continue
            if r.status_code in RETRY and tried < self.tries and "insufficient_quota" not in r.text:
                wait = r.headers.get("retry-after", "")
                time.sleep(min(float(wait) if wait.replace(".", "", 1).isdigit() else 2 ** tried, 60))
                continue
            if r.status_code in (401, 403):
                raise ApiError("the model server rejected the key")
            hint = " Choose OpenAI as the provider for this model." if not self.responses and "/v1/responses" in text else ""
            raise ApiError(f"model error {r.status_code}: {text[:300]}{hint}")

    def refused_option(self, text: str) -> str:
        sent = self.body()
        there = {"format": "response_format" in sent or "text" in sent, "effort": "reasoning_effort" in sent or "reasoning" in sent, "include": "include" in sent}
        return next((k for k, words in OPTIONAL.items() if there[k] and any(w in text.lower() for w in words)), "")

    def read_chat(self, d: dict) -> Reply:
        c = d["choices"][0]
        m, u = c["message"], d.get("usage") or {}
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        self.items.append({k: v for k, v in m.items() if v is not None})  # whole, since some servers need their extra fields back
        text = re.sub(r"^\s*<think>.*?</think>", "", m.get("content") or "", flags=re.S).strip()
        return Reply(d.get("model") or self.model, text, [Call(t["id"], t["function"]["name"], arguments(t["function"].get("arguments"))) for t in m.get("tool_calls") or []],
                     bool(m.get("refusal")) or c.get("finish_reason") == "content_filter", c.get("finish_reason") == "length",
                     (u.get("prompt_tokens") or 0) - cached, cached, u.get("completion_tokens") or 0)

    def read_response(self, d: dict) -> Reply:
        if d.get("status") == "failed":
            raise ApiError(f"model error: {(d.get('error') or {}).get('message', 'unknown')[:300]}")
        u = d.get("usage") or {}
        cached = (u.get("input_tokens_details") or {}).get("cached_tokens") or 0
        self.items += d["output"]
        parts = [p for i in d["output"] if i["type"] == "message" for p in i["content"]]
        why = (d.get("incomplete_details") or {}).get("reason")
        return Reply(d.get("model") or self.model, "".join(p["text"] for p in parts if p["type"] == "output_text").strip(),
                     [Call(i["call_id"], i["name"], arguments(i.get("arguments"))) for i in d["output"] if i["type"] == "function_call"],
                     any(p["type"] == "refusal" for p in parts) or why == "content_filter", d.get("status") == "incomplete",
                     (u.get("input_tokens") or 0) - cached, cached, u.get("output_tokens") or 0)

    def result(self, call: Call, text: str) -> None:
        self.items.append({"type": "function_call_output", "call_id": call.id, "output": text} if self.responses else {"role": "tool", "tool_call_id": call.id, "content": text})

    def repair(self, problem: str) -> None:
        self.final = True
        self.items.append({"role": "user", "content": f"That answer could not be used: {problem[:1500]}\nReply again" + (" with only the complete JSON object." if self.schema else ".")})


def arguments(raw: object) -> object:
    try:
        return json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None


def message(r: httpx.Response) -> str:
    try:
        d = r.json()
        e = d.get("error", d)
        return str(e.get("message") or e.get("detail") or e) if isinstance(e, dict) else str(e)
    except (ValueError, AttributeError):
        return r.text[:300]

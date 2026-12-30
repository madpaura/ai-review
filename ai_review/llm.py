"""The language model, with a spending limit per project and every token recorded."""
from __future__ import annotations

import base64
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

import anthropic
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select

from . import net, openai_api
from .config import settings
from .db import ServerSettings, Usage, now, session
from .schema import LlmServer, ProjectSettings
from .security import unseal

log = logging.getLogger(__name__)

# USD per million tokens: input, cache read, output. Used for the budget and the dashboard, not for billing.
PRICES = {
    "claude-fable-5-2": (8, 0.20, 40), "claude-opus-5-6": (4, 0.20, 20), "claude-opus-5-5": (4, 0.20, 20),
    "claude-sonnet-5-6": (2, 0.10, 10), "claude-sonnet-5-5": (2, 0.10, 10), "claude-haiku-5-5": (0.10, 0.01, 0.50),
}


class LLMUnavailable(RuntimeError):
    """The model cannot be used now. The caller carries on without it and says so."""


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, str]  # name -> description; all are strings
    run: Callable[..., str]

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "strict": True, "input_schema": {
            "type": "object", "additionalProperties": False, "required": list(self.params),
            "properties": {k: {"type": "string", "description": v} for k, v in self.params.items()}}}


def month_spend(project_id: int) -> float:
    start = now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    with session() as s:
        return s.scalar(select(func.coalesce(func.sum(Usage.cost_usd), 0.0)).where(Usage.project_id == project_id, Usage.created_at >= start)) or 0.0


def price(model: str, cfg: LlmServer) -> tuple[float, float]:
    """USD per million input and output tokens. Zero means not known."""
    if cfg.provider != "anthropic":
        return cfg.price_input, cfg.price_output
    p = PRICES.get(model) or PRICES["claude-opus-5-6"]
    return p[0], p[2]


def server() -> tuple[LlmServer, str]:
    """The connection saved in the dashboard, with the key for its provider. Claude can also take its key from the environment."""
    with session() as s:
        row = s.get(ServerSettings, 1)
    if not row:
        return LlmServer(), ""
    cfg = LlmServer.model_validate(row.llm)
    return cfg, unseal(row.llm_key).get(cfg.provider, "")  # a key never goes to another provider


class LLM:
    def __init__(self, project_id: int, cfg: ProjectSettings, conn: tuple[LlmServer, str] | None = None):
        """`conn` is a server and key other than the one for reviews. The project's own choice of model does not apply there."""
        self.project_id, self.cfg = project_id, cfg
        self.server, self.key = conn or server()
        self.model = (not conn and cfg.review.model) or self.server.model or (settings.default_model if self.server.provider == "anthropic" else "")
        self._client: anthropic.Anthropic | None = None

    def client(self) -> anthropic.Anthropic:
        if not self._client:
            try:
                own = {"api_key": self.key} if self.key else {}  # without it the SDK looks in the environment
                if self.key and self.server.key_type == "x_api_key":
                    own["default_headers"] = {"X-Api-Key": self.key, "Authorization": anthropic.Omit()}
                self._client = anthropic.Anthropic(max_retries=4, base_url=self.server.base_url or None,
                                                   http_client=anthropic.DefaultHttpxClient(verify=net.context(self.server.check_certificate)), **own)
            except anthropic.AnthropicError as e:
                raise LLMUnavailable(f"no model credentials: {e}") from None
        return self._client

    def check(self) -> None:
        if not self.cfg.review.ai:
            raise LLMUnavailable("AI review is turned off for this project")
        if not self.model:
            raise LLMUnavailable("no model is named under Server settings")
        limit = self.cfg.monthly_budget_usd
        if limit and month_spend(self.project_id) >= limit:
            raise LLMUnavailable(f"the monthly budget of ${limit:g} is used up")

    def probe(self) -> str:
        """One small request, made the way reviews make theirs. Returns the model that answered."""
        if self.server.provider != "anthropic":
            self.check()
            ping = Tool("ping", "Does nothing.", {"word": "Any word"}, str)  # reviews need tools, so a server without them should fail here
            return self._ask(self._talk("This is a connection test. Do not use the tool.", "Reply with OK.", None, [ping], "low", tries=1, timeout=90)).model
        self._client = self.client().with_options(max_retries=1, timeout=40)
        return self._send("This is a connection test.", [{"role": "user", "content": "Reply with OK."}], {"effort": "low"}, [], 2000).model

    def run(self, purpose: str, system: str, prompt: str, schema: type[BaseModel] | None = None, tools: list[Tool] = (), max_turns: int = 16, effort: str = "", images: list[bytes] = ()):
        """Let the model work, using read-only tools if given, and return its text or a validated `schema` object."""
        if self.server.provider != "anthropic":
            return self._run_openai(purpose, system, prompt, schema, tools, max_turns, effort, images)
        out: dict = {"effort": effort or self.cfg.review.effort}
        if schema:
            out["format"] = {"type": "json_schema", "schema": anthropic.transform_schema(schema)}
        seen = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(i).decode()}} for i in images]
        messages: list[dict] = [{"role": "user", "content": [*seen, {"type": "text", "text": prompt}] if seen else prompt}]
        by_name = {t.name: t for t in tools}
        redo = 0
        for turn in range(max_turns + 2):
            self.check()
            resp = self._send(system, messages, out, [t.spec() for t in tools])
            self._record(purpose, resp)
            if resp.stop_reason == "tool_use":
                messages.append({"role": "assistant", "content": resp.content})
                last = turn >= max_turns - 1
                results = [{"type": "tool_result", "tool_use_id": b.id, **self._call(by_name, b, last)} for b in resp.content if b.type == "tool_use"]
                messages.append({"role": "user", "content": results})
                continue
            if resp.stop_reason == "refusal":
                raise LLMUnavailable("the model declined this request")
            text = next((b.text for b in reversed(resp.content) if b.type == "text"), "")
            if resp.stop_reason == "end_turn" and text:
                if not schema:
                    return text
                try:
                    return schema.model_validate_json(text)
                except ValidationError as e:
                    log.warning("model output did not validate: %s", e)
            if redo:
                raise LLMUnavailable(f"no usable answer from the model ({resp.stop_reason})")
            redo += 1  # the same request can succeed the second time
        raise LLMUnavailable("the model did not finish within its turn limit")

    def _send(self, system: str, messages: list[dict], output: dict, tools: list[dict], max_tokens: int = 64000):
        try:
            with self.client().beta.messages.stream(
                model=self.model, max_tokens=max_tokens, system=system, messages=messages, output_config=output, cache_control={"type": "ephemeral"},
                **({"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if self.server.fallback else {}), **({"tools": tools} if tools else {}),
            ) as stream:
                return stream.get_final_message()
        except anthropic.AuthenticationError:
            raise LLMUnavailable("the model rejected the API key") from None
        except anthropic.APIStatusError as e:
            raise LLMUnavailable(f"model error {e.status_code}: {e.message[:200]}") from None
        except anthropic.APIConnectionError as e:
            raise LLMUnavailable(f"cannot reach the model: {net.reason(e)}") from e
        except AssertionError:  # the SDK got a complete answer that holds no message
            raise LLMUnavailable("the server address does not answer like a model API") from None
        except (TypeError, anthropic.AnthropicError) as e:  # raised when no credentials are configured
            raise LLMUnavailable(f"model client error: {str(e)[:200]}") from None

    def _talk(self, system: str, prompt: str, schema: type[BaseModel] | None, tools: list[Tool], effort: str, **kw) -> openai_api.Talk:
        s = self.server
        return openai_api.Talk(s.provider, s.base_url, self.key, self.model, system, prompt, schema, [t.spec() for t in tools], effort, verify=s.check_certificate, **kw)

    @staticmethod
    def _ask(talk: openai_api.Talk) -> openai_api.Reply:
        try:
            return talk.send()
        except openai_api.ApiError as e:
            raise LLMUnavailable(str(e)) from e

    def _run_openai(self, purpose: str, system: str, prompt: str, schema: type[BaseModel] | None, tools: list[Tool], max_turns: int, effort: str, images: list[bytes] = ()):
        talk = self._talk(system, prompt, schema, tools, effort or self.cfg.review.effort, images=images)
        by_name = {t.name: t for t in tools}
        redo = 0
        for turn in range(max_turns + 2):
            self.check()
            r = self._ask(talk)
            s = self.server
            self._save_usage(purpose, r.model, r.input_tokens, r.cached_tokens, r.output_tokens, ((r.input_tokens + r.cached_tokens) * s.price_input + r.output_tokens * s.price_output) / 1e6)
            if r.calls:
                talk.final = turn >= max_turns - 1
                for c in r.calls:
                    talk.result(c, self._call(by_name, c, talk.final)["content"])
                continue
            if r.refused:
                raise LLMUnavailable("the model declined this request")
            problem = "it was cut off" if r.cut_off else "it was empty"
            if r.text and not r.cut_off:
                if not schema:
                    return r.text
                try:
                    return schema.model_validate_json(openai_api.find_json(r.text))
                except ValidationError as e:
                    problem = str(e)
                    log.warning("model output did not validate: %s", e)
            if redo:
                raise LLMUnavailable("no usable answer from the model" + (", it was cut off" if r.cut_off else ""))
            redo += 1
            talk.repair(problem)
        raise LLMUnavailable("the model did not finish within its turn limit")

    @staticmethod
    def _call(tools: dict[str, Tool], block, last: bool) -> dict:
        if last:
            return {"content": "No lookups are left. Answer now with what you have.", "is_error": True}
        tool = tools.get(block.name)
        args = block.input if isinstance(block.input, dict) else {}
        if not tool or set(args) != set(tool.params) or not all(isinstance(v, str) for v in args.values()):
            return {"content": json.dumps({"error": "unknown tool or wrong arguments"}), "is_error": True}
        try:
            return {"content": tool.run(**args)[:20000] or "nothing found"}
        except Exception as e:
            log.exception("tool %s failed", block.name)
            return {"content": f"error: {type(e).__name__}", "is_error": True}

    def _record(self, purpose: str, resp) -> None:
        u = resp.usage
        write, read = u.cache_creation_input_tokens or 0, u.cache_read_input_tokens or 0
        p = PRICES.get(resp.model) or PRICES["claude-opus-5-6"]
        cost = (u.input_tokens * p[0] + write * p[0] * 1.25 + read * p[1] + u.output_tokens * p[2]) / 1e6
        self._save_usage(purpose, resp.model, u.input_tokens + write, read, u.output_tokens, cost)

    def _save_usage(self, purpose: str, model: str, new: int, cached: int, output: int, cost: float) -> None:
        with session() as s:
            s.add(Usage(project_id=self.project_id, purpose=purpose, model=model[:60], input_tokens=new, cached_tokens=cached, output_tokens=output, cost_usd=cost))

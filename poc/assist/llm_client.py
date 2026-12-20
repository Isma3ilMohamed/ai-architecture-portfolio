"""LLMClient: the only way out to a model provider.

Callers say what they need (task) and pass messages. The client picks the model for the task,
masks phone numbers, retries, keeps a circuit breaker, and records tokens, cost and latency of
every call. One adapter (Groq) is enough for the PoC; provider B would be one more adapter class.

There are two circuit breakers, because the design has two upstreams. Answers come from the external
provider. The guards, intent and summary run on the in-country Model serving node, which Groq only
stands in for here. A healthy guard call must not hide a provider that is down.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

from . import pii


PROVIDER_TASKS = {"answer", "judge"}  # every other task belongs to the Model serving node


class LLMError(RuntimeError):
    pass


class ProviderDown(LLMError):
    pass


class CircuitOpen(LLMError):
    pass


class RateLimited(LLMError):
    """The provider said 429. retry_after is how long it asked us to wait, in seconds."""

    def __init__(self, message: str, retry_after: float):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class Completion:
    text: str
    tokens_in: int
    tokens_out: int


@dataclass
class CallRecord:
    task: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    ok: bool
    error: str = ""


class GroqAdapter:
    """Groq chat completions. Request settings per task come from config.yaml (task_params)."""

    name = "groq"

    def __init__(self, api_key: str | None = None):
        key = api_key or os.environ.get("GROQ_API_KEY")
        if not key:
            raise LLMError("GROQ_API_KEY is not set (copy poc/.env.example to poc/.env)")
        import groq

        self._groq = groq
        self._client = groq.Groq(api_key=key, max_retries=0)  # LLMClient does the retries

    def complete(self, model: str, messages: list[dict], params: dict, timeout: float,
                 task: str = "") -> Completion:
        try:
            resp = self._client.chat.completions.create(model=model, messages=messages, timeout=timeout, **params)
        except self._groq.RateLimitError as e:
            try:
                wait = float(e.response.headers.get("retry-after", "2"))
            except (TypeError, ValueError):
                wait = 2.0
            raise RateLimited(str(e)[:200], wait) from e
        usage = getattr(resp, "usage", None)
        return Completion(
            text=resp.choices[0].message.content or "",
            tokens_in=getattr(usage, "prompt_tokens", 0) or 0,
            tokens_out=getattr(usage, "completion_tokens", 0) or 0,
        )


class FaultAdapter:
    """PoC only: wraps the real adapter so a demo can take the answer provider down.

    Off by default. While `down` is set, every answer call raises a provider error (not a 429)
    without reaching the network. The other tasks pass through.
    """

    def __init__(self, inner):
        self.inner = inner
        self.down = False

    def complete(self, model: str, messages: list[dict], params: dict, timeout: float,
                 task: str = "") -> Completion:
        if self.down and task in PROVIDER_TASKS:
            raise ProviderDown("simulated provider outage")
        return self.inner.complete(model, messages, params, timeout, task=task)


class Breaker:
    """closed -> open after N failures in a row -> half-open after the cooldown, for one probe."""

    def __init__(self, failures: int, cooldown: float, clock):
        self.limit, self.cooldown, self._clock = failures, cooldown, clock
        self.failures_in_a_row = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "open" if self._clock() - self.opened_at < self.cooldown else "half-open"

    def failed(self) -> None:
        self.failures_in_a_row += 1
        if self.failures_in_a_row >= self.limit:
            self.opened_at = self._clock()

    def succeeded(self) -> None:
        self.failures_in_a_row = 0
        self.opened_at = None


class LLMClient:
    def __init__(self, cfg: dict, adapter, sleep=time.sleep, clock=time.monotonic):
        self.models = cfg["models"]
        self.task_params = cfg.get("task_params", {})
        self.prices = cfg.get("prices", {})
        llm = cfg["llm"]
        self.timeout = llm["timeout_s"]
        self.retries = llm["retries"]
        self.backoff = llm["backoff_s"]
        self.rate_limit_max_wait = llm.get("rate_limit_max_wait_s", 0)
        self.adapter = adapter
        self._sleep, self._clock = sleep, clock
        self.provider = Breaker(llm["breaker_failures"], llm["breaker_cooldown_s"], clock)
        self.node = Breaker(llm["breaker_failures"], llm["breaker_cooldown_s"], clock)
        self.calls: list[CallRecord] = []

    @property
    def breaker_state(self) -> str:
        """closed, open or half-open, for the answer provider."""
        return self.provider.state

    @property
    def is_open(self) -> bool:
        return self.provider.state == "open"

    def cost(self, model: str, tokens_in: int, tokens_out: int) -> float:
        p_in, p_out = self.prices.get(model, (0.0, 0.0))
        return (tokens_in * p_in + tokens_out * p_out) / 1_000_000

    def generate(self, task: str, messages: list[dict], response_format: dict | None = None,
                 timeout: float | None = None) -> str:
        if task not in self.models:
            raise LLMError(f"no model route for task {task!r}")
        breaker = self.provider if task in PROVIDER_TASKS else self.node
        if breaker.state == "open":
            raise CircuitOpen("provider circuit is open")
        model = self.models[task]
        params = dict(self.task_params.get(task, {}))
        if response_format:
            params["response_format"] = response_format
        masked = [{**m, "content": pii.mask(m["content"])} for m in messages]

        last_error = ""
        attempt = 0
        while attempt <= self.retries:
            start = self._clock()
            try:
                out = self.adapter.complete(model, masked, params, timeout or self.timeout, task=task)
            except RateLimited as e:
                # A 429 means "slow down", not "the provider is down": wait as asked and try again,
                # without counting it towards the breaker. A long wait (a daily limit) is a failure.
                last_error = f"RateLimited: {e}"[:200]
                self.calls.append(CallRecord(task, model, 0, 0, 0.0, int((self._clock() - start) * 1000),
                                             False, last_error))
                attempt += 1
                if e.retry_after > self.rate_limit_max_wait or attempt > self.retries:
                    break
                self._sleep(e.retry_after)
                continue
            except Exception as e:  # noqa: BLE001 - any other provider error counts as a failure
                last_error = f"{type(e).__name__}: {e}"[:200]
                self.calls.append(CallRecord(task, model, 0, 0, 0.0, int((self._clock() - start) * 1000),
                                             False, last_error))
                attempt += 1
                breaker.failed()
                if breaker.state == "open":
                    raise CircuitOpen(f"provider circuit opened after {breaker.failures_in_a_row} failures") from e
                if attempt <= self.retries:
                    self._sleep(self.backoff * (2 ** (attempt - 1)))
                continue
            breaker.succeeded()
            self.calls.append(CallRecord(task, model, out.tokens_in, out.tokens_out,
                                         self.cost(model, out.tokens_in, out.tokens_out),
                                         int((self._clock() - start) * 1000), True))
            return out.text
        raise LLMError(f"{task} failed after {attempt} tries: {last_error}")

    def take_calls(self) -> list[CallRecord]:
        """Calls made since the last take, for the per-message trace."""
        calls, self.calls = self.calls, []
        return calls

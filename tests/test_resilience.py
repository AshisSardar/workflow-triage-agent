"""Phase 8: LLM retries/timeouts, structured logging, bootstrap without a .env file."""

import io
import json
import logging
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda

from tests.fakes import FakeStructuredLLM
from tests.test_smoke import make_settings
from triage.db.bootstrap import _set_env_key
from triage.llm import get_llm
from triage.llm.retry import RetryPolicy, is_transient
from triage.llm.structured import LLMOutputError, invoke_structured
from triage.logs import JsonFormatter, configure_logging, log_event
from triage.models.outputs import ClassifyOutput

OK = ClassifyOutput(category="incident", confidence=0.9, reasoning="x")


class RateLimited(Exception):
    status_code = 429


class BadRequest(Exception):
    status_code = 400


class _Resp:
    headers = {"retry-after": "7"}


class RateLimitedWithHint(Exception):
    status_code = 429
    response = _Resp()


class APITimeoutError(Exception):
    """Named like the openai/groq/anthropic SDK timeout errors (no status code)."""


def _policy(waits: list[float], attempts: int = 3) -> RetryPolicy:
    return RetryPolicy(max_attempts=attempts, base_delay=2.0, max_delay=30.0, sleep=waits.append)


# --- classification and delays -------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (RateLimited(), True),
        (type("ServerError", (Exception,), {"status_code": 503})(), True),
        (BadRequest(), False),
        (TimeoutError(), True),
        (ConnectionError(), True),
        (APITimeoutError(), True),
        (ValueError("bad"), False),
    ],
)
def test_is_transient(error: Exception, expected: bool) -> None:
    assert is_transient(error) is expected


def test_delay_backs_off_caps_and_honours_retry_after() -> None:
    p = RetryPolicy(base_delay=2.0, max_delay=30.0)
    assert [p.delay(RateLimited(), a) for a in range(6)] == [2, 4, 8, 16, 30, 30]
    assert p.delay(RateLimitedWithHint(), 0) == 8  # retry-after 7 + 1


# --- RetryPolicy.call ----------------------------------------------------------------------


def test_call_retries_transient_then_succeeds() -> None:
    waits: list[float] = []
    outcomes: list[Any] = [RateLimited(), TimeoutError(), "done"]

    def fn() -> str:
        x = outcomes.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    assert _policy(waits).call(fn, what="t") == "done"
    assert waits == [2.0, 4.0]


def test_call_gives_up_after_max_attempts() -> None:
    waits: list[float] = []
    calls = 0

    def fn() -> None:
        nonlocal calls
        calls += 1
        raise RateLimited()

    with pytest.raises(RateLimited):
        _policy(waits, attempts=3).call(fn, what="t")
    assert calls == 3 and waits == [2.0, 4.0]  # no wait after the last attempt


def test_call_does_not_retry_permanent_errors() -> None:
    waits: list[float] = []
    with pytest.raises(BadRequest):
        _policy(waits).call(lambda: (_ for _ in ()).throw(BadRequest()), what="t")
    assert waits == []


# --- invoke_structured --------------------------------------------------------------------


def test_invoke_structured_retries_rate_limit() -> None:
    waits: list[float] = []
    llm = FakeStructuredLLM({ClassifyOutput: [RateLimited(), OK]})
    result = invoke_structured(llm, ClassifyOutput, [], retry=_policy(waits))
    assert result.parsed == OK and waits == [2.0] and len(llm.calls) == 2


def test_invoke_structured_retries_unparseable_output() -> None:
    replies = iter(
        [
            {"raw": None, "parsed": None, "parsing_error": "bad json"},
            {"raw": None, "parsed": OK, "parsing_error": None},
        ]
    )

    class Flaky:
        def with_structured_output(self, schema: Any, **kw: Any) -> Any:
            return RunnableLambda(lambda _: next(replies))

    waits: list[float] = []
    assert invoke_structured(Flaky(), ClassifyOutput, [], retry=_policy(waits)).parsed == OK
    assert waits == [2.0]


def test_invoke_structured_default_is_single_attempt() -> None:
    llm = FakeStructuredLLM({ClassifyOutput: [RateLimited(), OK]})
    with pytest.raises(RateLimited):
        invoke_structured(llm, ClassifyOutput, [])
    assert len(llm.calls) == 1


def test_parse_error_still_raised_when_retries_run_out() -> None:
    class Broken:
        def with_structured_output(self, schema: Any, **kw: Any) -> Any:
            return RunnableLambda(lambda _: {"raw": None, "parsed": None, "parsing_error": "x"})

    with pytest.raises(LLMOutputError):
        invoke_structured(Broken(), ClassifyOutput, [], retry=_policy([], attempts=2))


# --- factory: timeout set, SDK retries off -------------------------------------------------


def test_factory_sets_timeout_and_disables_sdk_retries() -> None:
    s = make_settings(
        llm_provider="groq", llm_model="m", groq_api_key="dummy", llm_timeout_seconds=12
    )
    llm = get_llm(s)
    assert (llm.request_timeout, llm.max_retries) == (12, 0)  # type: ignore[attr-defined]


def test_settings_retry_policy() -> None:
    assert make_settings(llm_max_attempts=5).retry_policy().max_attempts == 5


# --- structured logging -------------------------------------------------------------------


def test_json_formatter_emits_one_object_with_fields() -> None:
    record = logging.LogRecord("triage.x", logging.INFO, __file__, 1, "node_completed", None, None)
    record.fields = {"node": "classify", "latency_ms": 12}
    entry = json.loads(JsonFormatter().format(record))
    assert entry["event"] == "node_completed" and entry["level"] == "INFO"
    assert (entry["node"], entry["latency_ms"], entry["logger"]) == ("classify", 12, "triage.x")


def test_configure_logging_is_idempotent_and_structured(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr("sys.stderr", stream)
    logger = logging.getLogger("triage")
    for h in [h for h in logger.handlers if getattr(h, "_triage", False)]:
        logger.removeHandler(h)
    configure_logging("INFO", "json")
    configure_logging("INFO", "json")
    assert sum(getattr(h, "_triage", False) for h in logger.handlers) == 1

    log_event(logging.getLogger("triage.test"), logging.INFO, "hello", run_id="r1")
    (line,) = stream.getvalue().splitlines()
    assert json.loads(line) | {"ts": None} == {
        "ts": None, "level": "INFO", "logger": "triage.test", "event": "hello", "run_id": "r1",
    }  # fmt: skip


def test_retry_is_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = seen.append  # type: ignore[method-assign]
    logger = logging.getLogger("triage.llm.retry")
    logger.addHandler(handler)
    try:
        llm = FakeStructuredLLM({ClassifyOutput: [RateLimited("slow"), OK]})
        invoke_structured(llm, ClassifyOutput, [], retry=_policy([]))
    finally:
        logger.removeHandler(handler)
    (rec,) = seen
    assert rec.getMessage() == "llm_retry"
    assert rec.fields["call"] == "ClassifyOutput" and rec.fields["error"] == "RateLimited"  # type: ignore[attr-defined]


# --- bootstrap .env handling ----------------------------------------------------------------


def test_set_env_key_creates_missing_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    _set_env_key("MIGRATION_DATABASE_URL", "postgresql://o:p@h/db", env)
    assert env.read_text(encoding="utf-8").strip() == "MIGRATION_DATABASE_URL=postgresql://o:p@h/db"


def test_set_env_key_inserts_after_sibling(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("A=1\nDATABASE_URL=x\nB=2\n", encoding="utf-8")
    _set_env_key("MIGRATION_DATABASE_URL", "y", env)
    assert env.read_text(encoding="utf-8") == "A=1\nDATABASE_URL=x\nMIGRATION_DATABASE_URL=y\nB=2\n"

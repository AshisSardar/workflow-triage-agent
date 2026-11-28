"""Retry policy for LLM calls: transient provider errors back off and try again.

Provider SDK retries are switched off in `factory.get_llm` (max_retries=0) so this is the
only retry layer: one policy, logged, testable with an injected `sleep`.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from triage.logs import log_event

log = logging.getLogger(__name__)

_TRANSIENT_NAME_HINTS = ("ratelimit", "timeout", "connection", "overloaded", "unavailable")


def is_transient(error: BaseException) -> bool:
    """Rate limits, 5xx, timeouts and connection drops; not auth/validation errors."""
    status = getattr(error, "status_code", None)
    if isinstance(status, int):
        return status == 429 or status >= 500
    name = type(error).__name__.lower()
    return isinstance(error, TimeoutError | ConnectionError) or any(
        hint in name for hint in _TRANSIENT_NAME_HINTS
    )


def _retry_after(error: BaseException) -> float | None:
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        return float(headers.get("retry-after", ""))
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class RetryPolicy:
    """`max_attempts` total tries; waits base, 2x base, 4x base... capped at `max_delay`."""

    max_attempts: int = 3
    base_delay: float = 2.0
    max_delay: float = 30.0
    sleep: Callable[[float], None] = field(default=time.sleep, compare=False, repr=False)

    def delay(self, error: BaseException, attempt: int) -> float:
        """Seconds to wait after failed `attempt` (0-based): provider retry-after wins."""
        hinted = _retry_after(error)
        if hinted is not None:
            return min(hinted + 1, self.max_delay)
        return min(self.base_delay * 2**attempt, self.max_delay)

    def call[T](
        self,
        fn: Callable[[], T],
        *,
        what: str,
        retry_on: Callable[[BaseException], bool] = is_transient,
    ) -> T:
        """Run `fn`, retrying errors for which `retry_on` is true; re-raise the last one."""
        for attempt in range(self.max_attempts):
            try:
                return fn()
            except Exception as e:
                if attempt + 1 >= self.max_attempts or not retry_on(e):
                    raise
                wait = self.delay(e, attempt)
                log_event(
                    log,
                    logging.WARNING,
                    "llm_retry",
                    call=what,
                    attempt=attempt + 1,
                    max_attempts=self.max_attempts,
                    wait_s=round(wait, 1),
                    error=type(e).__name__,
                    detail=str(e)[:200],
                )
                self.sleep(wait)
        raise AssertionError("unreachable")  # pragma: no cover


NO_RETRY = RetryPolicy(max_attempts=1)

"""Structured logging and counters for intentionally tolerated failures.

A broad `except Exception` is only acceptable when the failure is recorded.
Every tolerated failure must call `log_swallowed_exception` so the event is
observable and countable; `backend/scripts/check_exception_swallows.py`
rejects broad handlers that do not.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from typing import Any

_logger = logging.getLogger('biz')
_COUNTERS: Counter[str] = Counter()


def log_swallowed_exception(
    scope: str,
    exc: BaseException,
    *,
    level: int = logging.WARNING,
    **context: Any,
) -> None:
    """Record one tolerated failure with a stable scope and a monotonic counter."""
    _COUNTERS[scope] += 1
    payload = {
        'scope': scope,
        'count': _COUNTERS[scope],
        'exc_type': type(exc).__name__,
        'exc': str(exc)[:200],
        **context,
    }
    _logger.log(level, 'swallowed_exception %s', json.dumps(payload, ensure_ascii=False, default=str))


def swallowed_exception_counters() -> dict[str, int]:
    """Current per-scope counters (for metrics endpoints and diagnostics)."""
    return dict(_COUNTERS)

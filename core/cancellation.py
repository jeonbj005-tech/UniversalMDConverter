"""Cooperative cancellation helpers for long-running conversion work."""

from __future__ import annotations

from threading import Event


class OperationCancelled(Exception):
    """Raised when the user cancels a conversion before output is committed."""


def check_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise OperationCancelled("The operation was cancelled.")

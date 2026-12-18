"""Worker-local cooperative cancellation at bounded numerical loop boundaries."""
from contextlib import contextmanager
from contextvars import ContextVar

_check = ContextVar('numerical_cancellation', default=None)


class ComputationCancelled(Exception):
    pass


def check_cancelled():
    check = _check.get()
    if check is not None and check():
        raise ComputationCancelled()


@contextmanager
def cancellation_scope(check):
    token = _check.set(check)
    try:
        check_cancelled()
        yield
    finally:
        _check.reset(token)


def check_cancel(cancel):
    """Stop a file import when its optional worker event is set."""
    if cancel is not None and cancel.is_set():
        raise ValueError('cancelled')

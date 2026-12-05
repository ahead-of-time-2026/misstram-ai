"""Langfuse helpers. Everything is a no-op when the keys are missing."""
import functools
from contextlib import contextmanager

from common import config

_client = None
_client_loaded = False


def get_langfuse():
    """Return the Langfuse client, or None when keys are missing."""
    global _client, _client_loaded
    if _client_loaded:
        return _client
    _client_loaded = True
    if config.LANGFUSE_PUBLIC_KEY and config.LANGFUSE_SECRET_KEY:
        from langfuse import Langfuse

        _client = Langfuse(
            public_key=config.LANGFUSE_PUBLIC_KEY,
            secret_key=config.LANGFUSE_SECRET_KEY,
            host=config.LANGFUSE_HOST,
        )
    return _client


@contextmanager
def span(name: str, input=None, as_type: str = "span"):
    """Open a span (or the root trace when none is active). Yields the span or None."""
    client = get_langfuse()
    if client is None:
        yield None
        return
    with client.start_as_current_observation(name=name, as_type=as_type, input=input) as obs:
        yield obs


def trace_run(name: str):
    """Decorator: one trace per call, with the function result as output."""

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            with span(name, input={"args": repr(args), "kwargs": repr(kwargs)}) as obs:
                result = fn(*args, **kwargs)
                if obs is not None:
                    obs.update(output=repr(result))
                return result

        return wrapper

    return decorator


def traced(name: str | None = None):
    """Decorator: record the call as a span inside the current trace."""
    return trace_run(name) if name else lambda fn: trace_run(fn.__name__)(fn)


def flush() -> None:
    """Send pending events (call before the process exits)."""
    client = get_langfuse()
    if client is not None:
        client.flush()

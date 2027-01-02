"""Redis URL error handling shared by the Redis and Taskiq plugins."""

from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def hide_redis_url_errors() -> Iterator[None]:
    """Replace redis-py URL parsing errors, which can quote part of the password.

    An unescaped ``/``, ``?`` or ``#`` in the password makes the start of it look like the port.

    Raises:
        ValueError: With a fixed message and no chained cause.
    """
    try:
        yield
    except ValueError:
        raise ValueError("Invalid Redis URL: check the scheme, the port and the percent-encoding.") from None

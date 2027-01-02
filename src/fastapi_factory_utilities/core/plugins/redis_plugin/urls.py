"""Redis URL validation shared by the Redis and Taskiq plugins."""

from urllib.parse import ParseResult, urlparse

from redis.asyncio.connection import parse_url


def check_redis_url(url: str) -> None:
    """Reject a URL that redis-py would misread, without quoting any of it.

    An unescaped ``/``, ``?`` or ``#`` in the password makes the start of it look like
    the port: redis-py then quotes it in its parsing error, or in a later connection
    error. An unescaped ``?`` followed by a number cannot be told from a query.

    Args:
        url: The Redis URL.

    Raises:
        ValueError: With a fixed message and no chained cause.
    """
    try:
        parse_url(url)
        parsed: ParseResult | None = urlparse(url)
    except ValueError:
        parsed = None
    # A path is a database number except for unix sockets: an ``@`` there is a misread password.
    if parsed is None or (parsed.scheme != "unix" and "@" in parsed.path + parsed.fragment):
        raise ValueError("Invalid Redis URL: check the scheme, the port and the percent-encoding.")

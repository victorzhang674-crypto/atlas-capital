"""Whether a failed HTTP request reached the vendor before it failed (Codex A12).

A request that failed after it was delivered (the vendor was still answering when the read
timed out or the connection was cut) may have been billed; one that failed while connecting,
waiting for a pooled connection or sending was not processed. The gateway charges the first
kind at its reserved upper bound (`LLMError.maybe_billed`).
"""

import httpx

_DELIVERED = (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError)


def maybe_billed(exc: BaseException) -> bool:
    """Whether `exc`, or an exception it was raised from, is an httpx failure that came after
    the request was delivered: a read timeout, a read error or the server closing the
    connection mid-answer."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, _DELIVERED):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False

"""One HTTP client for every chain, with retries, a small TTL cache and the
pacing dm's search needs."""

import asyncio
import json
import logging
import time
from typing import Any, Awaitable, Callable, Optional

import httpx
from mcp.server.mcpserver.exceptions import ToolError

# The chains' web shops and apps send a browser or app user agent; a bare
# python-httpx one is the first thing a bot filter looks at.
USER_AGENT = ("Mozilla/5.0 (Linux; Android 11; Pixel 6) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36")

MAX_RETRIES = 2
RETRYABLE_STATUS = {500, 502, 503, 504}
# SPAR and dm throttle bursts; a short wait usually clears it
RATE_LIMIT_WAIT = 2.0
MAX_WAIT = 10.0

client = httpx.AsyncClient(http2=True, timeout=25, follow_redirects=True,
                           headers={"user-agent": USER_AGENT, "accept": "application/json"})

logger = logging.getLogger(__name__)


class UpstreamError(ToolError):
    """A chain's API failed, already phrased for the model. As a ``ToolError``
    it reaches the model as an ``is_error`` result with this text."""

    def __init__(self, message: str, status: Optional[int] = None, retry_after: Optional[float] = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def _retry_after(response: httpx.Response) -> Optional[float]:
    try:
        return float(response.headers.get("retry-after", ""))
    except ValueError:
        return None


# dm answers every client that is not a real browser from /search/crawl, which
# allows about two searches in a row and then 429s for a few seconds. Searches
# there go one at a time with a gap, and a 429 is waited out instead of failing.
DM_SEARCH_HOST = "product-search.services.dmtech.com"
DM_GAP_SECONDS = 1.5
DM_429_WAITS = (3, 6, 10)
_dm_lock = asyncio.Lock()
_dm_last = 0.0


async def get_json(chain: str, url: str, *, params: Optional[dict] = None,
                   headers: Optional[dict] = None, ok: tuple = ()) -> Any:
    """GET `url` and decode JSON, retrying transient failures. Statuses in `ok`
    are returned as ``None`` instead of raising (an API's "nothing here")."""
    if DM_SEARCH_HOST in url:
        async with _dm_lock:
            return await _dm_paced(chain, url, params, headers, ok)
    return await _get(chain, url, params, headers, ok)


async def _dm_paced(chain, url, params, headers, ok):
    global _dm_last
    for wait in (*DM_429_WAITS, None):
        gap = DM_GAP_SECONDS - (time.monotonic() - _dm_last)
        if gap > 0:
            await asyncio.sleep(gap)
        _dm_last = time.monotonic()
        try:
            return await _get(chain, url, params, headers, ok)
        except UpstreamError as exc:
            if exc.status != 429 or wait is None:
                raise
            logger.info("dm search rate limit, waiting %ss", wait)
            await asyncio.sleep(wait)


async def _get(chain, url, params, headers, ok):
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = await client.get(url, params=params, headers=headers)
        except httpx.TransportError as exc:
            if attempt == MAX_RETRIES:
                raise UpstreamError(f"Could not reach {chain} ({type(exc).__name__}).") from exc
        else:
            status = response.status_code
            if status in ok:
                return None
            if status == 429:
                wait = _retry_after(response) or RATE_LIMIT_WAIT * (attempt + 1)
                # SPAR answers a burst with minutes of Retry-After; that is not waited out in a tool call
                if attempt == MAX_RETRIES or wait > MAX_WAIT:
                    raise UpstreamError(f"{chain} is rate limiting requests (HTTP 429); try again in "
                                        f"{round(wait)} seconds.", 429, retry_after=wait)
                await asyncio.sleep(wait)
                continue
            if status not in RETRYABLE_STATUS or attempt == MAX_RETRIES:
                if status >= 500:
                    raise UpstreamError(f"{chain} could not answer (HTTP {status}); this is on their "
                                        f"side, not the arguments.", status)
                if status >= 400:
                    raise UpstreamError(f"{chain} rejected the request (HTTP {status}).{_reason(response)}",
                                        status)
                try:
                    return response.json()
                except ValueError as exc:
                    raise UpstreamError(f"{chain} answered with something that is not JSON.") from exc
        delay = 0.5 * (2 ** attempt)
        logger.warning("%s request failed (attempt %d/%d), retrying in %.1fs",
                       chain, attempt + 1, MAX_RETRIES + 1, delay)
        await asyncio.sleep(delay)


def _reason(response: httpx.Response) -> str:
    """The API's own message for a 4xx, when it has a specific one."""
    try:
        body = response.json()
    except ValueError:
        return ""
    if isinstance(body, dict):
        errors = body.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            message = errors[0].get("message") or errors[0].get("text")
        else:
            message = body.get("message") or body.get("detail")
        if isinstance(message, str) and message:
            return f" It says: {message}"
    return ""


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------
# Store lists, promotion calendars and dm searches change slowly or cost a lot,
# so they are kept for a while instead of asked for on every call.
_cache: dict[str, tuple[float, Any]] = {}


async def cached(key: str, ttl: float, fetch: Callable[[], Awaitable[Any]]) -> Any:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = await fetch()
    _cache[key] = (time.monotonic(), value)
    return value


def cache_key(*parts) -> str:
    return json.dumps(parts, sort_keys=True, default=str)


def clear_cache() -> None:
    _cache.clear()

"""
client — HTTP client for Nobitex's public market API.

Only public endpoints. Authenticated endpoints (orders, wallet) are
out of scope for phase 2 — they arrive with the crypto_trading module.

Error model
-----------
Every method returns None on error and logs a WARNING (or DEBUG for
transient errors). Never raises to the caller. The poller treats None
as "this provider failed for this cycle" and continues with the
others; provider.py (TASK 78.5) does the same.

No internal retry
-----------------
Retries are the poller's responsibility (next cycle after `interval`
seconds). Adding in-client retries would risk exceeding the poller's
per-provider timeout (8s) and complicate rate-limit accounting. Simpler
is better here.

Rate limiting
-------------
The client requires a RateLimiter at construction. Every call to
`get_market_stats()` acquires a slot first. Timeout on acquire is
`self._timeout` — if the rate limiter cannot grant a slot in that
window, the call returns None (as if the API were unavailable).

User-Agent
----------
Nobitex asks clients to identify themselves with
`TraderBot/<name-version>`. We use `TraderBot/ramz-1.0`. This is
required by Nobitex's fair-use policy and helps their team contact
us if our traffic pattern becomes problematic.
"""
# [81.16-DIAG] Temporary diagnostic imports (TASK 81.16) —
# remove together with _diagnose_connect_error during cleanup.
import asyncio
import os
import socket
import ssl
from urllib.parse import urlparse
# ------ End of [81.16-DIAG]
from typing import Optional

import httpx

from .rate_limiter import RateLimiter


# Endpoints
STATS_PATH = "/market/stats"

# Client identity
USER_AGENT = "TraderBot/ramz-1.0"
DEFAULT_TIMEOUT = 8.0


class NobitexClient:
    """
    Async HTTP client for Nobitex /market/stats.

    Lifecycle:
        client = NobitexClient(rate_limiter, logger=...)
        await client.start()   # creates httpx.AsyncClient
        stats = await client.get_market_stats()
        await client.stop()    # closes httpx.AsyncClient

    See module docstring for error and rate-limit contracts.
    """

    BASE_URL = "https://apiv2.nobitex.ir"

    def __init__(
        self,
        rate_limiter: RateLimiter,
        timeout: float = DEFAULT_TIMEOUT,
        logger=None,
    ):
        self._rate_limiter = rate_limiter
        self._timeout = float(timeout)
        self._logger = logger
        self._client: Optional[httpx.AsyncClient] = None
        # [81.16-DIAG] Temporary diagnostic counter (TASK 81.16):
        # consecutive transport failures since the last response
        # that reached the server. Remove with _diagnose_connect_error.
        self._diag_consecutive_failures = 0
        # ------ End of [81.16-DIAG]
    # ----------------------------------------------------------
    # Lifecycle
    # ----------------------------------------------------------
    async def start(self) -> None:
        """Create the underlying httpx.AsyncClient. Idempotent."""
        if self._client is not None:
            return
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            timeout=self._timeout,
            headers={
                "User-Agent": USER_AGENT,
                "Accept":     "application/json",
            },
        )
        self._log("NobitexClient started")

    async def stop(self) -> None:
        """Close the underlying client. Idempotent."""
        if self._client is None:
            return
        try:
            await self._client.aclose()
        except Exception as exc:
            self._log(
                f"Error closing httpx client: {exc}", level="WARNING"
            )
        self._client = None
        self._log("NobitexClient stopped")

    # ----------------------------------------------------------
    # Data
    # ----------------------------------------------------------
    async def get_market_stats(self) -> Optional[dict]:
        """
        Fetch /market/stats.

        Returns:
            On success: dict of market_key → stats_dict, e.g.
                {"btc-rls": {"latest": "...", ...}, "btc-usdt": {...}, ...}
            On any failure: None.
        """
        if self._client is None:
            self._log(
                "get_market_stats called before start(); returning None",
                level="ERROR",
            )
            return None

        # Rate limit
        if not await self._rate_limiter.acquire(timeout=self._timeout):
            self._log(
                "Rate limiter denied slot within timeout; "
                "skipping request",
                level="WARNING",
            )
            return None

        # HTTP request
        try:
            response = await self._client.get(STATS_PATH)
        except httpx.TimeoutException as exc:
            # TASK 79.9.1-DIAG — timeouts are often transient; keep as
            # WARNING but include type + cause so the message is
            # actionable.
            detail = str(exc).strip() or repr(exc)
            self._log(
                f"get_market_stats timeout: {type(exc).__name__}: {detail}",
                level="WARNING",
            )
            # [81.16-DIAG] temporary diagnostic hook (TASK 81.16).
            self._diag_consecutive_failures += 1
            await self._diagnose_connect_error(exc)
            # ------ End of [81.16-DIAG]
            return None
        except httpx.RequestError as exc:
            # TASK 79.9.1-DIAG — connection refused / DNS / TLS /
            # protocol errors are usually persistent (network,
            # firewall, proxy) and worth surfacing at ERROR level.
            # `str(exc)` is often empty for httpx.RequestError
            # subclasses; the real detail lives in `exc.__cause__`.
            detail = str(exc).strip() or repr(exc)
            cause = exc.__cause__
            cause_detail = (
                f" ← {type(cause).__name__}: {str(cause).strip() or repr(cause)}"
                if cause is not None else ""
            )
            self._log(
                f"get_market_stats request error: {type(exc).__name__}: {detail}{cause_detail}",
                level="ERROR",
            )
            # [81.16-DIAG] temporary diagnostic hook (TASK 81.16).
            self._diag_consecutive_failures += 1
            await self._diagnose_connect_error(exc)
            # ------ End of [81.16-DIAG]
            return None
        except Exception as exc:
            # TASK 79.9.1-DIAG — unexpected errors were already ERROR;
            # make the message actionable too.
            detail = str(exc).strip() or repr(exc)
            cause = exc.__cause__
            cause_detail = (
                f" ← {type(cause).__name__}: {str(cause).strip() or repr(cause)}"
                if cause is not None else ""
            )
            self._log(
                f"get_market_stats unexpected error: {type(exc).__name__}: {detail}{cause_detail}",
                level="ERROR",
            )
            return None

        # [81.16-DIAG] Transport reached the server — clear the
        # temporary TASK 81.16 consecutive-failure counter.
        self._diag_consecutive_failures = 0
        # ------ End of [81.16-DIAG]

        # HTTP status
        if response.status_code != 200:
            self._log(
                f"get_market_stats HTTP {response.status_code}",
                level="WARNING",
            )
            return None

        # JSON parse
        try:
            data = response.json()
        except Exception as exc:
            self._log(
                f"get_market_stats invalid JSON: {exc}",
                level="WARNING",
            )
            return None

        if not isinstance(data, dict):
            self._log(
                "get_market_stats response is not a dict",
                level="WARNING",
            )
            return None

        # Nobitex envelope: {"status": "ok", "stats": {...}}
        status = data.get("status")
        if status != "ok":
            self._log(
                f"get_market_stats API status={status!r}",
                level="WARNING",
            )
            return None

        stats = data.get("stats")
        if not isinstance(stats, dict):
            self._log(
                "get_market_stats missing or invalid 'stats' field",
                level="WARNING",
            )
            return None

        self._log(f"get_market_stats: {len(stats)} market(s) fetched")
        return stats

    # ----------------------------------------------------------
    # Introspection
    # ----------------------------------------------------------
    def is_started(self) -> bool:
        """True if the underlying httpx client exists."""
        return self._client is not None

    def info(self) -> dict:
        """Serializable status summary."""
        return {
            "base_url":    self.BASE_URL,
            "timeout":     self._timeout,
            "user_agent":  USER_AGENT,
            "is_started":  self.is_started(),
            "rate_limiter": (
                self._rate_limiter.info()
                if self._rate_limiter else None
            ),
        }

    # ----------------------------------------------------------
    # [81.16-DIAG] TASK 81.16 — temporary root-cause diagnostics.
    # Everything in this section (imports, counter, hooks, this
    # function) is to be removed together once the root cause of
    # the network-drop bug is confirmed.
    # ----------------------------------------------------------
    async def _diagnose_connect_error(self, exc: BaseException) -> None:
        """
        Temporary diagnostic instrumentation (TASK 81.16).

        Runs only when a request raises httpx.TimeoutException or
        httpx.RequestError. Probes machine-level state — DNS, TCP,
        TLS handshake, proxy env vars, and the httpx connection
        pool — and logs everything under the `[DIAG]` prefix so the
        next network outage can be attributed to app transport vs
        OS network state. Fully defensive: a probe failure is logged
        and swallowed; this method must never raise or stall the
        poll cycle beyond its per-probe timeouts. Remove after the
        root cause is confirmed.
        """
        # --- exception chain (httpx wraps httpcore; walk __cause__) ---
        chain: list[str] = []
        cur: Optional[BaseException] = exc
        seen: set[int] = set()
        while cur is not None and id(cur) not in seen:
            seen.add(id(cur))
            chain.append(
                f"{type(cur).__name__}({str(cur).strip() or repr(cur)})"
            )
            cur = cur.__cause__ or cur.__context__
        self._log(
            f"[DIAG] {self.__class__.__name__} transport failure "
            f"(consecutive_failures="
            f"{self._diag_consecutive_failures}, "
            f"client_closed={getattr(self._client, 'is_closed', None)}): "
            f"{' <- '.join(chain)}",
            level="WARNING",
        )
        try:
            parsed = urlparse(self.BASE_URL)
            host, port = parsed.hostname or "", parsed.port or 443
        except Exception:
            host, port = "", 443
        if not host:
            return

        # --- DNS ---
        try:
            infos = await asyncio.wait_for(
                asyncio.to_thread(
                    socket.getaddrinfo, host, port,
                    proto=socket.IPPROTO_TCP,
                ),
                timeout=3.0,
            )
            addrs = sorted({info[4][0] for info in infos})
            self._log(f"[DIAG] DNS {host}:{port} OK -> {addrs}", level="INFO")
        except Exception as probe_exc:
            self._log(
                f"[DIAG] DNS {host}:{port} FAILED: "
                f"{type(probe_exc).__name__}: {probe_exc}",
                level="WARNING",
            )

        # --- TCP ---
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=2.0
            )
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            self._log(f"[DIAG] TCP {host}:{port} OK", level="INFO")
        except Exception as probe_exc:
            self._log(
                f"[DIAG] TCP {host}:{port} FAILED: "
                f"{type(probe_exc).__name__}: {probe_exc}",
                level="WARNING",
            )

        # --- TLS handshake ---
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    host, port, ssl=ssl.create_default_context()
                ),
                timeout=3.0,
            )
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            self._log(f"[DIAG] TLS {host}:{port} handshake OK", level="INFO")
        except Exception as probe_exc:
            self._log(
                f"[DIAG] TLS {host}:{port} FAILED: "
                f"{type(probe_exc).__name__}: {probe_exc}",
                level="WARNING",
            )

        # --- proxy env (httpx trust_env picks these up) ---
        try:
            bits = []
            for key in ("HTTP_PROXY", "HTTPS_PROXY",
                        "http_proxy", "https_proxy", "NO_PROXY"):
                val = os.environ.get(key)
                bits.append(
                    f"{key}={self._mask_proxy(val) if val else '<unset>'}"
                )
            self._log(f"[DIAG] proxy env: {', '.join(bits)}", level="INFO")
        except Exception as probe_exc:
            self._log(
                f"[DIAG] proxy env probe failed: {probe_exc}", level="WARNING"
            )

        # --- connection pool state (best effort, private internals) ---
        try:
            pool = self._client._transport._pool  # type: ignore[attr-defined]
            conns = list(getattr(pool, "_connections", []) or [])
            idle = sum(1 for c in conns if c.is_idle())
            closed = sum(1 for c in conns if c.is_closed())
            self._log(
                f"[DIAG] pool: {len(conns)} connections "
                f"(idle={idle}, closed={closed})",
                level="INFO",
            )
        except Exception as probe_exc:
            self._log(
                f"[DIAG] pool introspection unavailable: {probe_exc}",
                level="INFO",
            )

    @staticmethod
    def _mask_proxy(value: str) -> str:
        """Mask credentials in a proxy URL, keeping scheme://host:port."""
        try:
            parsed = urlparse(value)
            if parsed.hostname:
                return f"{parsed.scheme}://{parsed.hostname}:{parsed.port or ''}".rstrip(":")
            return "<unparsable>"
        except Exception:
            return "<unparsable>"
    # ------ End of [81.16-DIAG]
    
    # ----------------------------------------------------------
    # Internal
    # ----------------------------------------------------------
    def _log(self, message: str, level: str = "INFO") -> None:
        if self._logger:
            try:
                self._logger.log(
                    message, level=level, tag="providers"
                )
            except Exception:
                pass

    def __repr__(self) -> str:
        return (
            f"NobitexClient(started={self.is_started()}, "
            f"timeout={self._timeout}s)"
        )


__all__ = ["NobitexClient", "STATS_PATH", "USER_AGENT", "DEFAULT_TIMEOUT"]

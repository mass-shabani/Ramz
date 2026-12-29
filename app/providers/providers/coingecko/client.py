"""
client — HTTP client for CoinGecko's public /coins/markets API.

Only the public /coins/markets endpoint. No API key required for the
free tier (30 req/min). Authenticated endpoints and Pro-tier features
are out of scope.

Timeout tuning
--------------
CoinGecko /coins/markets with per_page=100 can take 3-5 seconds.
The client uses an internal httpx timeout of 7 seconds (below the
poller's per-provider fetch_timeout of 8s) so that a slow response
does not get cancelled by the poller mid-read. If CoinGecko is
slower than 7s, the client returns None before the poller times
out — the caller gets a clean "provider unavailable" signal instead
of a CancelledError.

User-Agent
----------
CoinGecko does not require a specific User-Agent, but identifying
ourselves is good practice for their infrastructure team. Same
convention as Nobitex: `TraderBot/ramz-1.0`.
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


# Endpoint
MARKETS_PATH = "/coins/markets"

# Client identity
USER_AGENT = "TraderBot/ramz-1.0"

# Default timeout, deliberately below the poller's fetch_timeout (8s)
DEFAULT_TIMEOUT = 7.0

# CoinGecko free tier max per_page is 250. We use 100 for latency
# reasons — see module docstring in the parent package and the
# discussion in TASK 78.6.
DEFAULT_PER_PAGE = 100


class CoinGeckoClient:
    """
    Async HTTP client for CoinGecko /coins/markets.

    Lifecycle:
        client = CoinGeckoClient(rate_limiter, logger=...)
        await client.start()
        markets = await client.get_markets()
        await client.stop()
    """

    BASE_URL = "https://api.coingecko.com/api/v3"

    def __init__(
        self,
        rate_limiter: RateLimiter,
        timeout: float = DEFAULT_TIMEOUT,
        per_page: int = DEFAULT_PER_PAGE,
        logger=None,
    ):
        if per_page < 1 or per_page > 250:
            raise ValueError(
                f"per_page must be 1..250, got {per_page}"
            )
        self._rate_limiter = rate_limiter
        self._timeout = float(timeout)
        self._per_page = int(per_page)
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
        self._log("CoinGeckoClient started")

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
        self._log("CoinGeckoClient stopped")

    # ----------------------------------------------------------
    # Data
    # ----------------------------------------------------------
    async def get_markets(self) -> Optional[list]:
        """
        Fetch /coins/markets for top coins by market cap in USD.

        Returns:
            On success: list of coin dicts (CoinGecko schema).
            On any failure: None.
        """
        if self._client is None:
            self._log(
                "get_markets called before start(); returning None",
                level="ERROR",
            )
            return None

        if not await self._rate_limiter.acquire(timeout=self._timeout):
            self._log(
                "Rate limiter denied slot within timeout; "
                "skipping request",
                level="WARNING",
            )
            return None

        params = {
            "vs_currency":               "usd",
            "order":                     "market_cap_desc",
            "per_page":                  self._per_page,
            "page":                      1,
            "sparkline":                 "false",
            "price_change_percentage":   "24h",
        }

        try:
            response = await self._client.get(
                MARKETS_PATH, params=params
            )
        except httpx.TimeoutException as exc:
            # TASK 79.9.1-DIAG — see nobitex/client.py for rationale.
            detail = str(exc).strip() or repr(exc)
            self._log(
                f"get_markets timeout: {type(exc).__name__}: {detail}",
                level="WARNING",
            )
            # [81.16-DIAG] temporary diagnostic hook (TASK 81.16).
            self._diag_consecutive_failures += 1
            await self._diagnose_connect_error(exc)
            # ------ End of [81.16-DIAG]
            return None
        except httpx.RequestError as exc:
            # TASK 79.9.1-DIAG — see nobitex/client.py for rationale.
            detail = str(exc).strip() or repr(exc)
            cause = exc.__cause__
            cause_detail = (
                f" ← {type(cause).__name__}: {str(cause).strip() or repr(cause)}"
                if cause is not None else ""
            )
            self._log(
                f"get_markets request error: {type(exc).__name__}: {detail}{cause_detail}",
                level="ERROR",
            )
            # [81.16-DIAG] temporary diagnostic hook (TASK 81.16).
            self._diag_consecutive_failures += 1
            await self._diagnose_connect_error(exc)
            # ------ End of [81.16-DIAG]
            return None
        except Exception as exc:
            # TASK 79.9.1-DIAG — see nobitex/client.py for rationale.
            detail = str(exc).strip() or repr(exc)
            cause = exc.__cause__
            cause_detail = (
                f" ← {type(cause).__name__}: {str(cause).strip() or repr(cause)}"
                if cause is not None else ""
            )
            self._log(
                f"get_markets unexpected error: {type(exc).__name__}: {detail}{cause_detail}",
                level="ERROR",
            )
            return None

        # [81.16-DIAG] Transport reached the server — clear the
        # temporary TASK 81.16 consecutive-failure counter.
        self._diag_consecutive_failures = 0
        # ------ End of [81.16-DIAG]

        if response.status_code != 200:
            self._log(
                f"get_markets HTTP {response.status_code}",
                level="WARNING",
            )
            return None

        try:
            data = response.json()
        except Exception as exc:
            self._log(
                f"get_markets invalid JSON: {exc}",
                level="WARNING",
            )
            return None

        if not isinstance(data, list):
            self._log(
                "get_markets response is not a list",
                level="WARNING",
            )
            return None

        self._log(f"get_markets: {len(data)} coin(s) fetched")
        return data

    # ----------------------------------------------------------
    # Introspection
    # ----------------------------------------------------------
    def is_started(self) -> bool:
        return self._client is not None

    def info(self) -> dict:
        return {
            "base_url":     self.BASE_URL,
            "timeout":      self._timeout,
            "per_page":     self._per_page,
            "user_agent":   USER_AGENT,
            "is_started":   self.is_started(),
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
            f"CoinGeckoClient(started={self.is_started()}, "
            f"per_page={self._per_page}, timeout={self._timeout}s)"
        )


__all__ = [
    "CoinGeckoClient",
    "MARKETS_PATH",
    "USER_AGENT",
    "DEFAULT_TIMEOUT",
    "DEFAULT_PER_PAGE",
]

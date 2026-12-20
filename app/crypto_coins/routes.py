"""
routes — JSON and HTML endpoints for crypto_coins.

Endpoints
---------
    POST /crypto/coins/api/list
        JSON. Returns column descriptors + row data for <ramz-table>.
        Reads the current poller snapshot (refreshing it if empty,
        debounced to avoid hammering providers).

    POST /crypto/coins/partials/list
        HTML. Renders the coins list partial (a <ramz-card> wrapping
        a <ramz-table> pointed at the JSON endpoint). Consumed by
        user_panel's content-container when the sidebar item is
        clicked (extension registered in TASK 79.7).

Auth
----
Both endpoints require:
    • Valid session (session cookie + enabled + not revoked).
    • `crypto.coins.view` grant.

Mutations (favorites, display currency) arrive in TASK 79.4/79.5.

Design
------
Serialization is done here (not in CoinsService) because it is
presentation logic: the JSON shape expected by <ramz-table> would
couple CoinsService to a specific UI contract. CoinsService stays
UI-agnostic and returns raw CoinData objects.

Columns are:
    Coin       — avatar (initials) + name + canonical
    Nobitex    — Nobitex price (USDT preferred, else RLS)
    CoinGecko  — CoinGecko price (USD)
    Spread %   — price_dispersion_pct on the preferred quote
    Reference  — median price in the user's preferred currency

Sorting is by Nobitex USDT price (descending), falling back to
CoinGecko USD, then RLS, then canonical. This approximates "market
cap order" for the two-provider dataset without requiring a market-
cap field.

Currency preference is read from UserPreferenceRepository; default
"USDT". TASK 79.4 will add a settings UI to change it.
"""
from typing import Any, Optional
from html import escape as _html_escape

from app.crypto_market.market_data.types import CoinData


# ------------------------------------------------------------------
# Auth helpers (mirror crypto_providers/routes.py — no cross-module
# import of private helpers, copy is the authorized pattern)
# ------------------------------------------------------------------
async def _ensure_authenticated(request, db_service, logger):
    """
    Session + enabled + revoked checks.

    Returns (session_id, user_id) on success, (None, None) on failure.
    Fail-open on transient DB errors.
    """
    try:
        session_id = request.session.get("session_id")
    except Exception:
        session_id = None

    if not session_id:
        return None, None

    try:
        user_data = request.session.get("user") or {}
    except Exception:
        user_data = {}
    user_id = (
        user_data.get("user_id")
        if isinstance(user_data, dict) else None
    )
    if not user_id:
        return None, None

    if db_service is None:
        return session_id, int(user_id)

    try:
        enabled = await db_service.is_user_enabled(user_id)
        if not enabled:
            try:
                request.session.clear()
            except Exception:
                pass
            if logger:
                logger.log(
                    f"Session rejected (user_id={user_id} disabled)",
                    level="WARNING", tag="crypto_coins",
                )
            return None, None

        valid = await db_service.is_session_valid(session_id)
        if not valid:
            try:
                request.session.clear()
            except Exception:
                pass
            if logger:
                logger.log(
                    f"Session rejected (revoked, session_id="
                    f"{session_id[:8]}…)",
                    level="WARNING", tag="crypto_coins",
                )
            return None, None
    except Exception as exc:
        if logger:
            logger.log(
                f"Session check failed ({exc}); allowing request",
                level="WARNING", tag="crypto_coins",
            )

    return session_id, int(user_id)


async def _check_coins_view(request, db_service, logger):
    """
    Full access check for crypto.coins.view.

    Returns (user_id, None) on success, (None, error_dict) on failure.
    Fail-closed on grant-check errors.
    """
    session_id, user_id = await _ensure_authenticated(
        request, db_service, logger
    )
    if session_id is None or user_id is None:
        return None, {
            "status_code": 401,
            "body": {
                "status": "error",
                "code": "not_authenticated",
                "message": "Not signed in or session expired.",
            },
        }

    if db_service is None:
        if logger:
            logger.log(
                "db_service is None — cannot verify grant; "
                "denying access (fail-closed)",
                level="ERROR", tag="crypto_coins",
            )
        return None, {
            "status_code": 503,
            "body": {
                "status": "error",
                "code": "service_unavailable",
                "message": "Access control unavailable; try later.",
            },
        }

    try:
        allowed = await db_service.has_access(
            user_id, "crypto.coins.view"
        )
    except Exception as exc:
        if logger:
            logger.log(
                f"Grant check raised ({exc}); denying access "
                f"(fail-closed)",
                level="ERROR", tag="crypto_coins",
            )
        return None, {
            "status_code": 503,
            "body": {
                "status": "error",
                "code": "service_unavailable",
                "message": "Access control unavailable; try later.",
            },
        }

    if not allowed:
        return None, {
            "status_code": 403,
            "body": {
                "status": "error",
                "code": "no_permission",
                "message": "You do not have access to the coins list.",
            },
        }

    return user_id, None


async def _check_settings_access(request, db_service, logger):
    """
    Access check for crypto.coins.favorite (settings page).

    Parallel to _check_coins_view but with the favorite grant
    (higher privilege — favorites are user-curated, unlike the
    read-only coin list). Fail-closed on grant-check errors.
    """
    session_id, user_id = await _ensure_authenticated(
        request, db_service, logger
    )
    if session_id is None or user_id is None:
        return None, {
            "status_code": 401,
            "body": {
                "status": "error",
                "code": "not_authenticated",
                "message": "Not signed in or session expired.",
            },
        }

    if db_service is None:
        if logger:
            logger.log(
                "db_service is None — cannot verify grant; "
                "denying access (fail-closed)",
                level="ERROR", tag="crypto_coins",
            )
        return None, {
            "status_code": 503,
            "body": {
                "status": "error",
                "code": "service_unavailable",
                "message": "Access control unavailable; try later.",
            },
        }

    try:
        allowed = await db_service.has_access(
            user_id, "crypto.coins.favorite"
        )
    except Exception as exc:
        if logger:
            logger.log(
                f"Grant check raised ({exc}); denying access "
                f"(fail-closed)",
                level="ERROR", tag="crypto_coins",
            )
        return None, {
            "status_code": 503,
            "body": {
                "status": "error",
                "code": "service_unavailable",
                "message": "Access control unavailable; try later.",
            },
        }

    if not allowed:
        return None, {
            "status_code": 403,
            "body": {
                "status": "error",
                "code": "no_permission",
                "message": (
                    "You do not have permission to manage coin "
                    "settings."
                ),
            },
        }

    return user_id, None


def _json_error(http_api, status_code: int, code: str, message: str):
    """Build a JSON error response."""
    return http_api.JSONResponse(
        content={
            "status": "error",
            "code":   code,
            "message": message,
        },
        status_code=status_code,
    )


# ------------------------------------------------------------------
# Serialization
# ------------------------------------------------------------------
def _format_price(value, currency: str) -> str:
    """
    Format a Decimal price for table display.

    Uses a compact notation for readability (no currency symbol in
    the string — the currency is in the column header). Very small
    values (<0.01) get more decimals.
    """
    if value is None:
        return "—"
    try:
        d = float(value)
    except (TypeError, ValueError):
        return "—"
    if d == 0:
        return "0"
    if abs(d) < 0.01:
        return f"{d:.6f}"
    if abs(d) < 1:
        return f"{d:.4f}"
    if abs(d) < 1000:
        return f"{d:,.2f}"
    return f"{d:,.0f}"


def _format_pct(value) -> str:
    """Format a percentage. Returns escaped HTML.

    TASK 79.9.6 — Spread is a magnitude (absolute price difference
    in percent), not a directional change. All values are rendered
    in muted gray so the column is not mistaken for an up/down
    indicator. Directional changes (24h etc.) use
    `_format_change_with_icon` instead.
    """
    if value is None:
        return '<span style="color:#94a3b8">—</span>'
    try:
        v = float(value)
    except (TypeError, ValueError):
        return '<span style="color:#94a3b8">—</span>'
    return f'<span style="color:#94a3b8">{v:.2f}%</span>'


# TASK 79.9.3 — display units for each quote currency.
# (symbol, position) where position ∈ {"prefix", "suffix_small"}.
# Future additions: EUR → ("€", "prefix"), AED → ("د.إ", "suffix_small"), etc.
_QUOTE_UNITS = {
    "USD":   ("$",    "prefix"),
    "USDT":  ("₮",    "prefix"),
    "USDC":  ("$",    "prefix"),
    "RLS":   ("ریال", "suffix_small"),
    "IRR":   ("ریال", "suffix_small"),
    "TOMAN": ("ت",    "suffix_small"),
}


def _format_change_with_icon(value) -> str:
    """
    TASK 79.9.3 — Format a 24h change % with a colored up/down
    icon. Returns an HTML string (column type must be "html").

    Colors (per UI spec):
        positive → green + up-arrow svg
        negative → red + down-arrow svg
        zero/None → grey, no icon
    """
    if value is None:
        return ""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return ""
    if v > 0:
        color = "#34d399"
        svg = _icon("icon.chevron-up-10")
        text = f"{v:.2f}%"
    elif v < 0:
        color = "#fb7185"
        svg = _icon("icon.chevron-down-10")
        text = f"{abs(v):.2f}%"
    else:
        color = "#94a3b8"
        svg = ""
        text = "0.00%"
    return (
        f'<span class="price-change" style="color:{color};'
        f'display:inline-flex;align-items:center;gap:2px;'
        f'font-size:11px;line-height:1;">{svg}{text}</span>'
    )


def _format_price_with_unit(value, quote: str) -> str:
    """
    TASK 79.9.3 — Format a price with its currency unit (HTML).

    Prefix units: $100 (USD, USDT)
    Suffix units (rendered small): 1000 ریال / 500 ت
    Unknown quote: numeric-only (no unit).
    """
    if value is None:
        return "—"
    numeric = _format_price(value, quote)
    if numeric == "—":
        return "—"
    unit = _QUOTE_UNITS.get((quote or "").upper())
    if not unit:
        return numeric
    symbol, position = unit
    if position == "prefix":
        return f"{symbol}{numeric}"
    if position == "suffix_small":
        return (
            f'{numeric} <span style="font-size:10px;'
            f'opacity:0.75;">{symbol}</span>'
        )
    return f"{numeric} {symbol}"


def _format_volume_with_unit(value, unit: str) -> str:
    """
    TASK 79.12a — Format a 24h volume with its native unit.

    Volume units come in two flavors:
        • Fiat / stablecoin (USD, USDT, RLS, …) — rendered via
          `_format_price_with_unit` (prefix or small suffix).
        • Base asset (BTC, ETH, SOL, …) — rendered as a small
          uppercase suffix after the number.

    Unknown units fall back to the base-asset style (small suffix)
    so at least the unit label is visible.
    """
    if value is None:
        return "—"
    numeric = _format_price(value, unit)
    if numeric == "—":
        return "—"
    unit_upper = (unit or "").upper()
    if unit_upper in _QUOTE_UNITS:
        return _format_price_with_unit(value, unit)
    return (
        f'{numeric} <span style="font-size:10px;'
        f'opacity:0.75;">{_html_escape(unit_upper or "?")}</span>'
    )


def _format_provider_cell(price, change, quote: str) -> str:
    """
    TASK 79.9.3 — Combine price and change % in one cell.
    Layout: price (large) on top, change (small) below.
    Used by the Nobitex and CoinGecko columns.
    """
    price_html = _format_price_with_unit(price, quote)
    change_html = _format_change_with_icon(change)
    if not change_html:
        return (
            f'<div class="price-cell">'
            f'<div class="price-value">{price_html}</div>'
            f'</div>'
        )
    return (
        f'<div class="price-cell">'
        f'<div class="price-value">{price_html}</div>'
        f'<div class="price-change-row" style="margin-top:2px;">'
        f'{change_html}</div>'
        f'</div>'
    )


# ------------------------------------------------------------------
# TASK 80.4 — Local coin logo index
#
# Populated once at module start from assets/coin_logos through
# asset_service. The serializers below are module-level helpers
# without service access, so the map is bridged here instead of
# threading a new parameter through every call site.
# ------------------------------------------------------------------
_LOGO_INDEX: dict = {}


def set_logo_index(index: dict) -> None:
    """Install the canonical→URL map built by the module at start."""
    global _LOGO_INDEX
    _LOGO_INDEX = dict(index or {})


def _logo_url(canonical: str) -> str:
    """Local logo URL for a canonical, or "" when unavailable."""
    if not canonical:
        return ""
    return _LOGO_INDEX.get(canonical.upper(), "")


# ------------------------------------------------------------------
# TASK 80.5s — Inject bridge for module-level HTML builders
# ------------------------------------------------------------------
_INJECT_SVC: Any = None


def set_inject_service(svc: Any) -> None:
    """Install the InjectionRegistry so module-level helpers can use it."""
    global _INJECT_SVC
    _INJECT_SVC = svc


def _icon(key: str) -> str:
    """Registered SVG markup, or "" when the registry is unavailable."""
    if _INJECT_SVC is None:
        return ""
    return str(_INJECT_SVC.get(key))


def _format_coin_cell(
    icon_url, initials: str, name: str, canonical: str
) -> str:
    """
    TASK 79.9.3 — Coin cell: icon (or fallback initials) + name
    (linked to detail) + canonical.

    The link target (`?section=coin&canonical=X`) is wired to the
    coin detail page in TASK 79.11; until then it changes the URL
    but shows the default panel content.
    """
    safe_initials  = _html_escape(initials)
    safe_name      = _html_escape(name)
    safe_canonical = _html_escape(canonical)
    safe_href      = _html_escape(
        f"?section=coin&canonical={canonical}"
    )

    if icon_url:
        safe_icon = _html_escape(icon_url)
        avatar = (
            f'<img src="{safe_icon}" alt="" '
            f'loading="lazy" '
            f'style="width:28px;height:28px;border-radius:50%;'
            f'object-fit:cover;flex-shrink:0;" />'
        )
    else:
        avatar = (
            f'<div class="avatar avatar--indigo" '
            f'style="width:28px;height:28px;border-radius:50%;'
            f'display:flex;align-items:center;justify-content:center;'
            f'font-size:11px;font-weight:600;flex-shrink:0;">'
            f'{safe_initials}</div>'
        )

    # TASK 79.9.4 — wrap the entire cell in the link so that
    # icon, name and canonical are all part of the clickable area
    # (per UX spec). The link target `?section=coin&canonical=X`
    # is wired to the coin detail page in TASK 79.11.
    return (
        f'<a href="{safe_href}" class="coin-cell" '
        f'style="display:flex;align-items:center;gap:10px;'
        f'color:inherit;text-decoration:none;">'
        f'{avatar}'
        f'<div class="coin-cell-text" style="display:flex;'
        f'flex-direction:column;line-height:1.2;min-width:0;">'
        f'<span class="coin-name" style="color:inherit;'
        f'font-weight:600;white-space:nowrap;'
        f'overflow:hidden;text-overflow:ellipsis;">'
        f'{safe_name}</span>'
        f'<span class="coin-canonical" style="font-size:11px;'
        f'opacity:0.7;">{safe_canonical}</span>'
        f'</div>'
        f'</a>'
    )


def _get_change_for_provider(coin: CoinData, provider: str):
    """
    TASK 79.9.3 — Extract the 24h change for a provider from
    `coin.changes`. Returns None if not present.

    Consumers iterate the provider's timeframe dict, so adding
    future timeframes (1h, 7d, ...) does not require touching this
    helper — callers can pass the timeframe they want.
    """
    ch = (getattr(coin, "changes", None) or {}).get(provider)
    if not isinstance(ch, dict):
        return None
    return ch.get("24h")


def _compute_averages(coins: list) -> dict:
    """
    TASK 79.9.3 — Average 24h change per provider across all
    coins (unfiltered). Used by the table footer.

    Returns: {provider: float} — only for providers that have at
    least one coin with a non-None 24h change.
    """
    sums: dict[str, list] = {}
    for c in coins:
        changes = getattr(c, "changes", None) or {}
        for provider, tf_map in changes.items():
            if not isinstance(tf_map, dict):
                continue
            pct = tf_map.get("24h")
            if pct is None:
                continue
            try:
                sums.setdefault(provider, []).append(float(pct))
            except (TypeError, ValueError):
                continue
    result: dict = {}
    for provider, values in sums.items():
        if values:
            result[provider] = sum(values) / len(values)
    return result


def _make_sort_key(sort_spec: dict):
    """
    TASK 79.9.3 — Build a sort key function from a per-column spec.

    sort_spec: {column: mode}
        column ∈ {"nobitex", "coingecko", "_reference",
                  "<any provider name>"}
        mode   ∈ {"default", "price_desc", "price_asc",
                  "change_desc", "change_asc"}

    Multiple columns are applied in insertion order (first entry
    is the primary key). `_reference` ignores change modes (the
    reference column only exposes price sort, per spec).

    Returns:
        A callable key function if sort_spec has at least one
        non-"default" entry, else None (caller uses default sort).
    """
    specs = [
        (col, mode)
        for col, mode in (sort_spec or {}).items()
        if isinstance(col, str) and mode and mode != "default"
    ]
    if not specs:
        return None

    def key_fn(coin: CoinData):
        parts: list = []
        for col, mode in specs:
            price = None
            change = None

            if col == "_reference":
                for alt in ("USDT", "USD", "RLS"):
                    if alt in coin.reference_prices:
                        price = coin.reference_prices[alt]
                        break
            else:
                price, _ = _pick_provider_quote_price(
                    coin, col, ("USDT", "USD", "RLS")
                )
                change = _get_change_for_provider(coin, col)

            if mode in ("price_desc", "price_asc"):
                val = price
                desc = (mode == "price_desc")
            elif mode in ("change_desc", "change_asc"):
                val = change
                desc = (mode == "change_desc")
            else:
                val = None
                desc = False

            try:
                v = float(val) if val is not None else None
            except (TypeError, ValueError):
                v = None

            if v is None:
                sort_val = float("-inf") if desc else float("inf")
            else:
                sort_val = -v if desc else v
            parts.append(sort_val)

        parts.extend(_sort_key(coin))
        return tuple(parts)

    return key_fn


def _pick_provider_quote_price(
    coin: CoinData,
    provider: str,
    preferred_quotes: tuple,
) -> tuple:
    """
    From coin.provider_prices[provider], return (price, quote) of the
    first entry whose quote is in `preferred_quotes`, or (None, None).
    """
    prices = coin.provider_prices.get(provider) or []
    if not prices:
        return None, None
    for pq in preferred_quotes:
        for pp in prices:
            if pp.quote == pq:
                return pp.price, pq
    # Fallback: first price regardless of quote
    return prices[0].price, prices[0].quote


def _serialize_coin_row(
    coin: CoinData, currency: str, favorites_set=None
) -> dict:
    """
    Build one <ramz-table> row for a CoinData.

    `favorites_set`: optional set of uppercase canonicals. When
    provided, the `_favorite` column shows a filled star for coins
    in the set. When None, all stars render as unfilled (safe
    default for callers without favorites context).

    See module docstring for column semantics.
    """
    canonical = coin.canonical or ""
    name = coin.name or canonical

    favorited = bool(
        favorites_set is not None
        and canonical
        and canonical.upper() in favorites_set
    )
    fav_icon  = "★" if favorited else "☆"
    fav_cls   = (
        "favorite-btn favorite-btn--active" if favorited
        else "favorite-btn"
    )
    fav_attr  = "1" if favorited else "0"
    fav_title = (
        "Remove from favorites" if favorited
        else "Add to favorites"
    )
    fav_color = "#fbbf24" if favorited else "#64748b"
    fav_html = (
        f'<button type="button" class="{fav_cls}" '
        f'data-canonical="{_html_escape(canonical)}" '
        f'data-favorited="{fav_attr}" '
        f'title="{fav_title}" '
        f'aria-label="{fav_title}" '
        f'style="background:transparent;border:none;'
        f'cursor:pointer;font-size:22px;line-height:1;'
        f'padding:4px 8px;color:{fav_color};'
        f'transition:color 120ms;">{fav_icon}</button>'
    )

    # Preferred quote for sort/display: user's currency
    preferred = (currency or "USDT", "USDT", "USD", "RLS")

    # Reference price (median in user's currency)
    reference_price = coin.reference_prices.get(currency)
    if reference_price is None:
        # Try alternates if user's currency isn't available
        for alt in ("USDT", "USD", "RLS"):
            reference_price = coin.reference_prices.get(alt)
            if reference_price is not None:
                break

    # TASK 79.6-FIX-5 — Spread column now uses the pair-aggregate
    # (`spread_aggregate_pct`), which is the mean across all
    # (provider, quote) pairs and is independent of the user's
    # display currency. A tooltip lists each pair's exact value.
    # Falls back to per-quote dispersion (`price_dispersion_pct`)
    # when `spread_aggregate_pct` is None (single provider, or
    # unconvertable quotes) so the column stays informative.
    spread_aggregate = getattr(coin, "spread_aggregate_pct", None)
    spread_pairs = getattr(coin, "spread_pairs", None) or []

    if spread_aggregate is not None:
        spread_html = _format_pct(spread_aggregate)
        if spread_pairs:
            tooltip_lines = []
            for p in spread_pairs:
                a = (
                    f"{p.get('provider_a', '')} "
                    f"{p.get('quote_a', '')}"
                )
                b = (
                    f"{p.get('provider_b', '')} "
                    f"{p.get('quote_b', '')}"
                )
                pct = p.get("spread_pct", 0)
                tooltip_lines.append(f"{a} \u2194 {b}: {pct:.4f}%")
            tooltip_text = _html_escape(
                f"{canonical} price differences:\n"
                + "\n".join(f"\u2022 {line}" for line in tooltip_lines)
            )
            spread_html = (
                f'<span title="{tooltip_text}" '
                f'style="cursor:help;">'
                f'{spread_html}'
                f'<span style="font-size:9.5px;color:var(--muted);'
                f'margin-left:4px;">({len(spread_pairs)})</span>'
                f'</span>'
            )
    else:
        # Fallback: legacy per-quote dispersion.
        spread = coin.price_dispersion_pct.get(currency)
        if spread is None:
            for alt in ("USDT", "USD", "RLS"):
                if alt in coin.price_dispersion_pct:
                    spread = coin.price_dispersion_pct[alt]
                    break
        spread_html = _format_pct(spread)

    # Nobitex price (USDT preferred, else RLS)
    nobitex_price, nobitex_quote = _pick_provider_quote_price(
        coin, "nobitex", ("USDT", "RLS")
    )
    nobitex_change = _get_change_for_provider(coin, "nobitex")

    # CoinGecko price (USD preferred)
    coingecko_price, coingecko_quote = _pick_provider_quote_price(
        coin, "coingecko", ("USD",)
    )
    coingecko_change = _get_change_for_provider(coin, "coingecko")

    # Sources count as a badge
    sources = coin.sources or []
    sources_count = len(sources)
    if sources_count >= 2:
        sources_badge = {
            "text": str(sources_count),
            "variant": "active",
        }
    elif sources_count == 1:
        sources_badge = {
            "text": str(sources_count),
            "variant": "idle",
        }
    else:
        sources_badge = {"text": "—", "variant": "idle"}

    initials = canonical[:2].upper() if canonical else "?"

    return {
        "_favorite":   fav_html,
        "_coin":       _format_coin_cell(
            _logo_url(canonical), initials, name, canonical
        ),
        "_nobitex":    _format_provider_cell(
            nobitex_price, nobitex_change, nobitex_quote or "USDT"
        ),
        "_coingecko":  _format_provider_cell(
            coingecko_price, coingecko_change, coingecko_quote or "USD"
        ),
        "_spread":     spread_html,
        "_sources":    sources_badge,
        "_reference":  _format_price_with_unit(reference_price, currency),
    }


def _serialize_summary_row(coin: CoinData, currency: str) -> dict:
    """
    Build one compact row for the dashboard widget.

    Columns:
        Coin    — avatar + name + canonical
        Price   — reference price in `currency`
        Sources — count of contributing providers (badge)

    Reuses `_format_price`; same reference-price fallback logic as
    `_serialize_coin_row` (preferred currency → USDT → USD → RLS).
    """
    canonical = coin.canonical or ""
    name = coin.name or canonical

    reference_price = coin.reference_prices.get(currency)
    if reference_price is None:
        for alt in ("USDT", "USD", "RLS"):
            reference_price = coin.reference_prices.get(alt)
            if reference_price is not None:
                break

    sources = coin.sources or []
    sources_count = len(sources)
    if sources_count >= 2:
        sources_badge = {"text": str(sources_count), "variant": "active"}
    elif sources_count == 1:
        sources_badge = {"text": str(sources_count), "variant": "idle"}
    else:
        sources_badge = {"text": "—", "variant": "idle"}

    initials = canonical[:2].upper() if canonical else "?"

    return {
        "_coin": {
            "initials":    initials,
            "name":        name,
            "email":       canonical,
            "avatarClass": "avatar--indigo",
        },
        "_price":   _format_price(reference_price, currency),
        "_sources": sources_badge,
    }


def _sort_key(coin: CoinData):
    """
    Sort key: nobitex USDT price desc, then coingecko USD desc,
    then RLS desc, then canonical asc.
    """
    nb, _ = _pick_provider_quote_price(coin, "nobitex", ("USDT",))
    if nb is None:
        nb, _ = _pick_provider_quote_price(coin, "nobitex", ("RLS",))
    cg, _ = _pick_provider_quote_price(coin, "coingecko", ("USD",))

    def _num(x):
        try:
            return -float(x) if x is not None else float("inf")
        except (TypeError, ValueError):
            return float("inf")

    return (
        _num(nb),
        _num(cg),
        (coin.canonical or ""),
    )


# ------------------------------------------------------------------
# Route registration
# ------------------------------------------------------------------
def _serialize_coin_detail(
    coin, currency: str, favorites_set
) -> dict:
    """
    TASK 79.11.1 — Serialize one CoinData for the detail preview.

    Returns JSON with pre-formatted display HTML strings so the
    client-side detail page can render with `innerHTML` and no
    formatting logic of its own. Reuses the helpers from TASK
    79.9.3/79.9.6.
    """
    canonical = coin.canonical or ""
    name      = coin.name or canonical
    initials  = canonical[:2].upper() if canonical else "?"

    favorited = bool(
        favorites_set
        and canonical
        and canonical.upper() in favorites_set
    )
    fav_icon  = "★" if favorited else "☆"
    fav_cls   = (
        "favorite-btn favorite-btn--active" if favorited
        else "favorite-btn"
    )
    fav_attr  = "1" if favorited else "0"
    fav_title = (
        "Remove from favorites" if favorited
        else "Add to favorites"
    )
    fav_color = "#fbbf24" if favorited else "#64748b"
    favorite_html = (
        f'<button type="button" class="{fav_cls}" '
        f'data-canonical="{_html_escape(canonical)}" '
        f'data-favorited="{fav_attr}" '
        f'title="{fav_title}" '
        f'aria-label="{fav_title}" '
        f'style="background:transparent;border:none;cursor:pointer;'
        f'font-size:24px;line-height:1;padding:4px 8px;'
        f'color:{fav_color};transition:color 120ms;">{fav_icon}</button>'
    )

    logo_url = _logo_url(coin.canonical or "")
    if logo_url:
        icon_html = (
            f'<img src="{_html_escape(logo_url)}" alt="" '
            f'loading="lazy" '
            f'style="width:36px;height:36px;border-radius:50%;'
            f'object-fit:cover;" />'
        )
    else:
        icon_html = (
            f'<div class="avatar avatar--indigo" '
            f'style="width:36px;height:36px;border-radius:50%;'
            f'display:flex;align-items:center;justify-content:center;'
            f'font-size:13px;font-weight:600;">{_html_escape(initials)}</div>'
        )

    reference_by_quote: dict = {}
    for quote, price in (coin.reference_prices or {}).items():
        reference_by_quote[quote] = _format_price_with_unit(price, quote)

    spread_by_quote: dict = {}
    for quote, pct in (coin.price_dispersion_pct or {}).items():
        spread_by_quote[quote] = _format_pct(pct)

    providers: dict = {}
    for provider_name, price_list in (coin.provider_prices or {}).items():
        rows = []
        for pp in price_list:
            changes = getattr(pp, "changes", None) or {}
            pct_24h = changes.get("24h")
            # TASK 79.12a — volume in its native unit:
            #   • Nobitex reports volume in the base asset (BTC, ETH, …)
            #   • CoinGecko reports volume in USD
            # Previously all volumes inherited the quote currency's
            # unit (e.g. ₮ for BTC/USDT), which was wrong.
            if pp.volume_24h is not None:
                if provider_name == "nobitex":
                    vol_unit = canonical
                else:
                    vol_unit = pp.quote or "USD"
                volume_html = _format_volume_with_unit(
                    pp.volume_24h, vol_unit
                )
            else:
                volume_html = "—"
            rows.append({
                "quote":       pp.quote,
                "price_html":  _format_price_with_unit(pp.price, pp.quote),
                "change_html": _format_change_with_icon(pct_24h),
                "volume_html": volume_html,
            })
        providers[provider_name] = rows

    # TASK 79.6-FIX-5 — expose pair-wise spreads and the aggregate
    # for the detail page's "Pair Spreads" section.
    spread_aggregate = getattr(coin, "spread_aggregate_pct", None)
    spread_pairs_raw = getattr(coin, "spread_pairs", None) or []

    spread_pairs_out = []
    for p in spread_pairs_raw:
        pct = p.get("spread_pct")
        spread_pairs_out.append({
            "provider_a":  p.get("provider_a"),
            "quote_a":     p.get("quote_a"),
            "provider_b":  p.get("provider_b"),
            "quote_b":     p.get("quote_b"),
            "spread_pct":  pct,
            "spread_html": _format_pct(pct),
        })

    return {
        "status":            "success",
        "canonical":         canonical,
        "name":              name,
        "icon_html":         icon_html,
        "favorite_html":     favorite_html,
        "reference_by_quote": reference_by_quote,
        "spread_by_quote":   spread_by_quote,
        "spread_aggregate_pct": (
            float(spread_aggregate)
            if spread_aggregate is not None
            else None
        ),
        "spread_aggregate_html": (
            _format_pct(spread_aggregate)
            if spread_aggregate is not None
            else None
        ),
        "spread_pairs":      spread_pairs_out,
        "sources":           list(coin.sources or []),
        "providers":         providers,
        "updated_at": (
            coin.updated_at.isoformat() if coin.updated_at else None
        ),
        "currency":          currency,
    }


def _serialize_picker_coin(coin) -> dict:
    """
    TASK 79.12d1 — Compact serialization for the coin picker dropdown.

    The picker is a searchable list of every coin the user can open.
    It only needs display metadata (canonical, name, icon, initials)
    — no prices, no changes, no source counts. Returning the same
    full row shape as /api/list would waste ~30KB per open.

    Payload per coin is ~100 bytes; with ~300 coins this is ~30KB,
    which is fine to return in one shot. The client filters locally
    by name / canonical in 79.12d2.
    """
    canonical = coin.canonical or ""
    name      = coin.name or canonical
    initials  = canonical[:2].upper() if canonical else "?"
    return {
        "canonical": canonical,
        "name":      name,
        "icon_url":  _logo_url(canonical),
        "initials":  initials,
    }


def register_routes(
    http_api: Any,
    coins_service: Any,
    preference_repo: Any,
    db_service: Any,
    template_service: Any,
    logger: Any,
) -> None:
    """Register all crypto_coins routes."""

    # ----------------------------------------------------------
    # POST /crypto/coins/api/list
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/api/list",
        response_class=http_api.JSONResponse,
    )
    async def coins_api_list(request: http_api.Request):
        """
        Return the coin list as JSON for <ramz-table>.

        Response:
            {
                "status":   "success",
                "currency": "USDT",
                "total":    281,
                "has_data": true,
                "columns":  [...],
                "rows":     [...]
            }

        If no poll cycle has completed yet, triggers a debounced
        refresh and returns whatever is available.
        """
        user_id, err = await _check_coins_view(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if coins_service is None:
            return _json_error(
                http_api, 503, "service_unavailable",
                "Coins service unavailable.",
            )

        # TASK 79.9.3 — parse optional `tab` and `sort` from body.
        # Both are backward-compatible: absent → defaults below.
        content_type = (
            request.headers.get("content-type") or ""
        ).lower()
        body: dict = {}
        try:
            if "application/json" in content_type:
                parsed_body = await request.json()
                if isinstance(parsed_body, dict):
                    body = parsed_body
            elif (
                "multipart/form-data" in content_type
                or "application/x-www-form-urlencoded" in content_type
            ):
                form = await request.form()
                body = dict(form)
        except Exception:
            body = {}

        tab_requested = str(body.get("tab") or "").strip().lower()
        if tab_requested not in ("favorites", "all"):
            tab_requested = ""

        sort_spec_raw = body.get("sort")
        sort_spec: dict = {}
        if isinstance(sort_spec_raw, dict):
            sort_spec = sort_spec_raw
        elif isinstance(sort_spec_raw, str) and sort_spec_raw.strip():
            try:
                import json as _json_mod
                parsed_sort = _json_mod.loads(sort_spec_raw)
                if isinstance(parsed_sort, dict):
                    sort_spec = parsed_sort
            except Exception:
                sort_spec = {}

        # Refresh (debounced in CoinsService → refresh_now(force=False))
        # Only if no data yet — otherwise rely on the poller snapshot.
        try:
            if not coins_service.has_data():
                await coins_service.refresh_now(force=False)
        except Exception as exc:
            if logger:
                logger.log(
                    f"refresh_now in list endpoint failed: {exc}",
                    level="WARNING", tag="crypto_coins",
                )

        # Read preferences
        currency = "USDT"
        favorites_list = []
        tab_pref = ""
        sort_pref: dict = {}
        if preference_repo is not None:
            try:
                currency = await preference_repo.get_display_currency(
                    user_id
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"get_display_currency failed ({exc}); "
                        f"using USDT",
                        level="WARNING", tag="crypto_coins",
                    )
            try:
                favorites_list = await preference_repo.get_favorites(
                    user_id
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"get_favorites failed ({exc}); using []",
                        level="WARNING", tag="crypto_coins",
                    )
            try:
                tab_pref = await preference_repo.get_tab(user_id)
            except Exception:
                tab_pref = ""
            try:
                sort_pref = await preference_repo.get_sort_state(user_id)
            except Exception:
                sort_pref = {}
        favorites_set = set(favorites_list or [])

        # Fetch data
        try:
            coins = await coins_service.get_coins()
        except Exception as exc:
            if logger:
                logger.log(
                    f"get_coins failed: {exc}",
                    level="ERROR", tag="crypto_coins",
                )
            return _json_error(
                http_api, 500, "internal_error",
                "Failed to load coins.",
            )

        # TASK 79.9.3 — averages (always from ALL coins, pre-filter)
        averages = _compute_averages(coins)

        # TASK 79.9.3/6 — tab filter: body > preference > smart default
        tab = (
            tab_requested
            or tab_pref
            or ("favorites" if favorites_set else "all")
        )
        if tab == "favorites":
            filtered = [
                c for c in coins
                if c.canonical and c.canonical.upper() in favorites_set
            ]
            if not filtered:
                tab = "all"
            else:
                coins = filtered

        # TASK 79.9.3/6 — sort: body > preference > default
        effective_sort = sort_spec if sort_spec else sort_pref
        try:
            custom_key = _make_sort_key(effective_sort)
            if custom_key is not None:
                coins_sorted = sorted(coins, key=custom_key)
            else:
                coins_sorted = sorted(coins, key=_sort_key)
        except Exception:
            coins_sorted = sorted(coins, key=_sort_key)

        # Serialize
        rows = [
            _serialize_coin_row(c, currency, favorites_set)
            for c in coins_sorted
        ]

        # Fallback: if the snapshot is empty but has_data is true,
        # the previous poll cycle produced no CoinData (all providers
        # failed transiently, or all rows were currencies). Trigger a
        # forced refresh once and retry. This makes the first render
        # after a server restart / transient outage self-healing
        # without requiring the user to click Refresh twice.
        if not rows:
            if logger:
                logger.log(
                    "coins_api_list: snapshot empty; attempting "
                    "force refresh",
                    level="INFO", tag="crypto_coins",
                )
            try:
                await coins_service.refresh_now(force=True)
            except Exception as exc:
                if logger:
                    logger.log(
                        f"force refresh failed: {exc}",
                        level="WARNING", tag="crypto_coins",
                    )
            try:
                coins = await coins_service.get_coins()
                coins_sorted = sorted(coins, key=_sort_key)
                rows = [
                    _serialize_coin_row(c, currency, favorites_set)
                    for c in coins_sorted
                ]
                if not rows and logger:
                    logger.log(
                        "coins_api_list: still empty after force "
                        "refresh; providers may be temporarily "
                        "unavailable",
                        level="WARNING", tag="crypto_coins",
                    )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"re-fetch after force refresh failed: {exc}",
                        level="ERROR", tag="crypto_coins",
                    )

        columns = [
            {"key": "_favorite",  "label": "",
             "type": "html",      "align": "center",
             "className": "favorite-cell"},
            {"key": "_coin",      "label": "Coin",
             "type": "html"},
            {"key": "_nobitex",   "label": "Nobitex",
             "type": "html",      "align": "right",
             "className": "amount",
             "sortable": True, "sortKey": "nobitex"},
            {"key": "_coingecko", "label": "CoinGecko",
             "type": "html",      "align": "right",
             "className": "amount",
             "sortable": True, "sortKey": "coingecko"},
            {"key": "_spread",    "label": "Spread %",
             "type": "html",      "align": "right",
             "className": "amount"},
            {"key": "_reference", "label": f"Reference ({currency})",
             "type": "html",      "align": "right",
             "className": "amount",
             "sortable": True, "sortKey": "_reference"},
        ]

        # TASK 79.9.7-FIX-3 — echo back the effective sort so the
        # client can reflect it in the sort dropdown after a page
        # reload (state persists in DB; without this the dropdown
        # always shows "default" until the user re-selects).
        return http_api.JSONResponse(
            content={
                "status":   "success",
                "currency": currency,
                "tab":      tab,
                "sort":     effective_sort,
                "total":    len(rows),
                "has_data": coins_service.has_data(),
                "columns":  columns,
                "rows":     rows,
                "averages": averages,
            },
            status_code=200,
        )

    # ----------------------------------------------------------
    # POST /crypto/coins/partials/list
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/partials/list",
        response_class=http_api.HTMLResponse,
    )
    async def coins_partial_list(request: http_api.Request):
        """
        Render the coins list HTML shell.

        The shell contains a <ramz-table> whose `endpoint` points to
        the JSON endpoint above. On connectedCallback, <ramz-table>
        auto-fetches and renders itself. No custom JS here.
        """
        user_id, err = await _check_coins_view(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if template_service is None:
            return http_api.HTMLResponse(
                content=(
                    "<div class='card'><p>"
                    "Template service unavailable."
                    "</p></div>"
                ),
                status_code=500,
            )

        context = {
            "module_name":   "crypto_coins",
            "current_user":  request.session.get("user") or {},
            "active_market": "crypto",
        }

        try:
            html = await template_service.render(
                "partials/coins_list.html", context
            )
        except Exception as exc:
            if logger:
                logger.log(
                    f"coins_list render failed: {exc}",
                    level="ERROR", tag="crypto_coins",
                )
            return http_api.HTMLResponse(
                content=(
                    "<div class='card'><p>"
                    "Failed to render coins list."
                    "</p></div>"
                ),
                status_code=500,
            )
        return http_api.HTMLResponse(content=html)

    # ----------------------------------------------------------
    # POST /crypto/coins/api/favorite/toggle
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/api/favorite/toggle",
        response_class=http_api.JSONResponse,
    )
    async def coins_api_favorite_toggle(request: http_api.Request):
        """
        Toggle a coin in/out of the current user's favorites.

        Reuses `_check_settings_access` because the same grant
        (`crypto.coins.favorite`) covers both favorites and display
        settings (per schema v11: "manage favorites + settings").

        Body (JSON or form-encoded — Content-Type aware):
            {
                "canonical": "BTC",
                "action":    "add" | "remove"
            }

        Both fields are required. `canonical` is uppercased and
        deduped by the repository. `action` is explicitly required
        (not inferred) so the operation is idempotent and the client
        knows the intended transition.

        Response:
            {
                "status":    "success",
                "canonical": "BTC",
                "favorited": true,
                "favorites": ["BTC", "ETH"]
            }
        """
        user_id, err = await _check_settings_access(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if preference_repo is None:
            return _json_error(
                http_api, 503, "service_unavailable",
                "Preferences unavailable.",
            )

        # Content-Type aware body parsing (matches settings/save).
        content_type = (
            request.headers.get("content-type") or ""
        ).lower()
        body: dict = {}
        try:
            if "application/json" in content_type:
                parsed = await request.json()
                if isinstance(parsed, dict):
                    body = parsed
            elif (
                "multipart/form-data" in content_type
                or "application/x-www-form-urlencoded" in content_type
            ):
                form = await request.form()
                body = dict(form)
        except Exception as exc:
            if logger:
                logger.log(
                    f"favorite toggle body parse failed: {exc}",
                    level="WARNING", tag="crypto_coins",
                )
            return _json_error(
                http_api, 400, "invalid_body",
                "Malformed request body.",
            )

        canonical_raw = body.get("canonical")
        if not canonical_raw or not str(canonical_raw).strip():
            return _json_error(
                http_api, 400, "missing_canonical",
                "Field 'canonical' is required.",
            )

        action_raw = body.get("action")
        if action_raw is None or not str(action_raw).strip():
            return _json_error(
                http_api, 400, "missing_action",
                "Field 'action' is required (add or remove).",
            )

        action = str(action_raw).strip().lower()
        if action not in ("add", "remove"):
            return _json_error(
                http_api, 400, "invalid_action",
                "Field 'action' must be 'add' or 'remove'.",
            )

        canonical = str(canonical_raw).strip().upper()

        if action == "add":
            ok, favorites = await preference_repo.add_favorite(
                user_id, canonical
            )
        else:
            ok, favorites = await preference_repo.remove_favorite(
                user_id, canonical
            )

        if not ok:
            if logger:
                logger.log(
                    f"favorite {action} failed for user_id={user_id}, "
                    f"canonical={canonical}",
                    level="ERROR", tag="crypto_coins",
                )
            return _json_error(
                http_api, 500, "internal_error",
                "Failed to update favorites.",
            )

        favorited = canonical in (favorites or [])

        if logger:
            logger.log(
                f"favorite {action} for user_id={user_id}: "
                f"{canonical} (now favorited={favorited})",
                tag="crypto_coins",
            )

        return http_api.JSONResponse(
            content={
                "status":    "success",
                "canonical": canonical,
                "favorited": favorited,
                "favorites": favorites,
            },
            status_code=200,
        )

    # ----------------------------------------------------------
    # POST /crypto/coins/api/settings
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/api/settings",
        response_class=http_api.JSONResponse,
    )
    async def coins_api_settings(request: http_api.Request):
        """
        Return the current user's coin settings as JSON.

        Requires `crypto.coins.favorite` grant (settings are higher
        privilege than read-only coin list viewing).

        Response:
            {
                "status":           "success",
                "display_currency": "USDT",
                "rows_per_page":    50,
                "favorites":        ["BTC", "ETH"],
                "available_currencies": ["USDT", "RLS", "USD"],
                "min_rows": 10,
                "max_rows": 500
            }
        """
        user_id, err = await _check_settings_access(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if preference_repo is None:
            return _json_error(
                http_api, 503, "service_unavailable",
                "Preferences unavailable.",
            )

        try:
            currency = await preference_repo.get_display_currency(
                user_id
            )
            rows = await preference_repo.get_rows_per_page(user_id)
            favorites = await preference_repo.get_favorites(user_id)
            tab = await preference_repo.get_tab(user_id)
            sort_state = await preference_repo.get_sort_state(user_id)
        except Exception as exc:
            if logger:
                logger.log(
                    f"settings read failed: {exc}",
                    level="ERROR", tag="crypto_coins",
                )
            return _json_error(
                http_api, 500, "internal_error",
                "Failed to read preferences.",
            )

        # Local import to avoid a top-level import that could leak
        # through __init__ ordering; constants are stable.
        from .repositories import (
            VALID_DISPLAY_CURRENCIES,
            MIN_ROWS_PER_PAGE,
            MAX_ROWS_PER_PAGE,
        )

        return http_api.JSONResponse(
            content={
                "status":               "success",
                "display_currency":     currency,
                "rows_per_page":        rows,
                "favorites":            favorites,
                "tab":                  tab,
                "sort_state":           sort_state,
                "available_currencies": sorted(VALID_DISPLAY_CURRENCIES),
                "min_rows":             MIN_ROWS_PER_PAGE,
                "max_rows":             MAX_ROWS_PER_PAGE,
            },
            status_code=200,
        )

    # ----------------------------------------------------------
    # POST /crypto/coins/api/settings/save
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/api/settings/save",
        response_class=http_api.JSONResponse,
    )
    async def coins_api_settings_save(request: http_api.Request):
        """
        Save display currency and rows-per-page.

        No password prompt: these are display preferences, not
        security-sensitive operations. (Favorites are managed via
        TASK 79.5 endpoints.)

        Body (JSON or form-encoded — Content-Type aware):
            {
                "display_currency": "USDT" | "RLS" | "USD",
                "rows_per_page":    10..500
            }

        Either field may be omitted — the corresponding preference is
        left unchanged.

        Response:
            {"status": "success", "message": "Settings saved."}
        """
        user_id, err = await _check_settings_access(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if preference_repo is None:
            return _json_error(
                http_api, 503, "service_unavailable",
                "Preferences unavailable.",
            )

        # Content-Type aware body parsing (multipart form OR JSON).
        # Mirrors crypto_providers/routes.py::_parse_body, but local
        # to crypto_coins to keep modules independent.
        content_type = (
            request.headers.get("content-type") or ""
        ).lower()
        body: dict = {}
        try:
            if "application/json" in content_type:
                parsed = await request.json()
                if isinstance(parsed, dict):
                    body = parsed
            elif (
                "multipart/form-data" in content_type
                or "application/x-www-form-urlencoded" in content_type
            ):
                form = await request.form()
                body = dict(form)
        except Exception as exc:
            if logger:
                logger.log(
                    f"body parse failed: {exc}",
                    level="WARNING", tag="crypto_coins",
                )
            return _json_error(
                http_api, 400, "invalid_body",
                "Malformed request body.",
            )

        # Validate + apply. Use flags to report which parts were
        # actually updated (useful for the client if it wants to
        # show a partial-success message).
        saved: list[str] = []

        currency_raw = body.get("display_currency")
        if currency_raw is not None and str(currency_raw).strip():
            try:
                ok = await preference_repo.set_display_currency(
                    user_id, str(currency_raw)
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"set_display_currency failed: {exc}",
                        level="ERROR", tag="crypto_coins",
                    )
                ok = False
            if not ok:
                return _json_error(
                    http_api, 400, "invalid_currency",
                    "Display currency must be one of "
                    "USDT, RLS, USD.",
                )
            saved.append("display_currency")

        rows_raw = body.get("rows_per_page")
        if rows_raw is not None and str(rows_raw).strip():
            try:
                ok = await preference_repo.set_rows_per_page(
                    user_id, int(rows_raw)
                )
            except (TypeError, ValueError):
                ok = False
            except Exception as exc:
                if logger:
                    logger.log(
                        f"set_rows_per_page failed: {exc}",
                        level="ERROR", tag="crypto_coins",
                    )
                ok = False
            if not ok:
                return _json_error(
                    http_api, 400, "invalid_rows_per_page",
                    "Rows per page must be an integer between 10 "
                    "and 500.",
                )
            saved.append("rows_per_page")

        tab_raw = body.get("tab")
        if tab_raw is not None and str(tab_raw).strip():
            try:
                ok = await preference_repo.set_tab(
                    user_id, str(tab_raw)
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"set_tab failed: {exc}",
                        level="ERROR", tag="crypto_coins",
                    )
                ok = False
            if not ok:
                return _json_error(
                    http_api, 400, "invalid_tab",
                    "Tab must be 'favorites' or 'all'.",
                )
            saved.append("tab")

        sort_raw = body.get("sort_state")
        if sort_raw is not None:
            parsed_sort = None
            if isinstance(sort_raw, dict):
                parsed_sort = sort_raw
            elif isinstance(sort_raw, str) and sort_raw.strip():
                try:
                    import json as _json_mod
                    parsed_sort = _json_mod.loads(sort_raw)
                except Exception:
                    parsed_sort = None
            if parsed_sort is not None and isinstance(parsed_sort, dict):
                try:
                    ok = await preference_repo.set_sort_state(
                        user_id, parsed_sort
                    )
                except Exception as exc:
                    if logger:
                        logger.log(
                            f"set_sort_state failed: {exc}",
                            level="ERROR", tag="crypto_coins",
                        )
                    ok = False
                if not ok:
                    return _json_error(
                        http_api, 400, "invalid_sort_state",
                        "sort_state must be a JSON object.",
                    )
                saved.append("sort_state")

        if not saved:
            return _json_error(
                http_api, 400, "empty_fields",
                "No valid fields to save.",
            )

        if logger:
            logger.log(
                f"coin settings saved for user_id={user_id}: "
                f"{saved}",
                tag="crypto_coins",
            )

        return http_api.JSONResponse(
            content={
                "status":  "success",
                "message": "Settings saved.",
                "saved":   saved,
            },
            status_code=200,
        )

    # ----------------------------------------------------------
    # POST /crypto/coins/api/summary
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/api/summary",
        response_class=http_api.JSONResponse,
    )
    async def coins_api_summary(request: http_api.Request):
        """
        Return the top N coins as JSON for the dashboard widget.

        Unlike /api/list (full list, 6 columns), this endpoint
        returns a compact payload (3 columns) of the top N coins
        sorted by the same key as the list, for a small dashboard
        card.

        Body (JSON or form-encoded; optional):
            {"limit": 5}

        `limit` is clamped to [1, 20]. Default is 5.

        Response:
            {
                "status":   "success",
                "currency": "USDT",
                "total":    5,
                "columns":  [...],
                "rows":     [...]
            }

        Auth: `crypto.coins.view` grant (same as the list endpoint).
        """
        user_id, err = await _check_coins_view(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if coins_service is None:
            return _json_error(
                http_api, 503, "service_unavailable",
                "Coins service unavailable.",
            )

        # Optional `limit` in body (JSON or form). Any parse error
        # falls back to the default — the request must not fail
        # because of a malformed optional field.
        content_type = (
            request.headers.get("content-type") or ""
        ).lower()
        body: dict = {}
        try:
            if "application/json" in content_type:
                parsed = await request.json()
                if isinstance(parsed, dict):
                    body = parsed
            elif (
                "multipart/form-data" in content_type
                or "application/x-www-form-urlencoded" in content_type
            ):
                form = await request.form()
                body = dict(form)
        except Exception:
            body = {}

        try:
            limit = int(body.get("limit", 5))
        except (TypeError, ValueError):
            limit = 5
        if limit < 1:
            limit = 1
        if limit > 20:
            limit = 20

        # Read currency preference.
        currency = "USDT"
        if preference_repo is not None:
            try:
                currency = await preference_repo.get_display_currency(
                    user_id
                )
            except Exception as exc:
                if logger:
                    logger.log(
                        f"summary get_display_currency failed "
                        f"({exc}); using USDT",
                        level="WARNING", tag="crypto_coins",
                    )

        # Trigger a debounced refresh if there is no snapshot yet.
        # Same pattern as /api/list, without the self-healing force
        # pass (the widget is not a primary surface; a follow-up
        # navigation will retry).
        try:
            if not coins_service.has_data():
                await coins_service.refresh_now(force=False)
        except Exception as exc:
            if logger:
                logger.log(
                    f"summary refresh_now failed: {exc}",
                    level="WARNING", tag="crypto_coins",
                )

        try:
            coins = await coins_service.get_coins()
        except Exception as exc:
            if logger:
                logger.log(
                    f"summary get_coins failed: {exc}",
                    level="ERROR", tag="crypto_coins",
                )
            return _json_error(
                http_api, 500, "internal_error",
                "Failed to load coins.",
            )

        try:
            coins_sorted = sorted(coins, key=_sort_key)
        except Exception:
            coins_sorted = coins

        top = coins_sorted[:limit]
        rows = [_serialize_summary_row(c, currency) for c in top]

        columns = [
            {"key": "_coin",    "label": "Coin",
             "type": "avatar"},
            {"key": "_price",   "label": f"Price ({currency})",
             "type": "text",    "align": "right",
             "className": "amount"},
            {"key": "_sources", "label": "Sources",
             "type": "badge",   "align": "right"},
        ]

        return http_api.JSONResponse(
            content={
                "status":   "success",
                "currency": currency,
                "total":    len(rows),
                "columns":  columns,
                "rows":     rows,
            },
            status_code=200,
        )

    # ----------------------------------------------------------
    # POST /crypto/coins/api/detail  (TASK 79.11.1)
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/api/detail",
        response_class=http_api.JSONResponse,
    )
    async def coins_api_detail(request: http_api.Request):
        """
        Return the full CoinData for one coin, pre-formatted for the
        detail preview page.

        Body (JSON or form): {"canonical": "BTC"}
        """
        user_id, err = await _check_coins_view(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if coins_service is None:
            return _json_error(
                http_api, 503, "service_unavailable",
                "Coins service unavailable.",
            )

        content_type = (
            request.headers.get("content-type") or ""
        ).lower()
        body: dict = {}
        try:
            if "application/json" in content_type:
                parsed = await request.json()
                if isinstance(parsed, dict):
                    body = parsed
            elif (
                "multipart/form-data" in content_type
                or "application/x-www-form-urlencoded" in content_type
            ):
                form = await request.form()
                body = dict(form)
        except Exception:
            body = {}

        canonical = (body.get("canonical") or "").strip().upper()
        if not canonical:
            return _json_error(
                http_api, 400, "missing_canonical",
                "Field 'canonical' is required.",
            )

        try:
            if not coins_service.has_data():
                await coins_service.refresh_now(force=False)
        except Exception:
            pass

        coin = await coins_service.get_coin(canonical)
        if coin is None:
            return _json_error(
                http_api, 404, "coin_not_found",
                f"Coin '{canonical}' not found in the current snapshot.",
            )

        # TASK 79.12h1 — remember this coin as the last one opened
        # so /api/last-opened can return it for default resolution.
        if preference_repo is not None:
            try:
                await preference_repo.set_last_opened(
                    user_id, canonical
                )
            except Exception:
                pass

        currency = "USDT"
        favorites_set: set = set()
        if preference_repo is not None:
            try:
                currency = await preference_repo.get_display_currency(
                    user_id
                )
            except Exception:
                pass
            try:
                favs = await preference_repo.get_favorites(user_id)
                favorites_set = set(favs or [])
            except Exception:
                pass

        return http_api.JSONResponse(
            content=_serialize_coin_detail(
                coin, currency, favorites_set
            ),
            status_code=200,
        )

    # ----------------------------------------------------------
    # POST /crypto/coins/partials/detail  (TASK 79.11.1)
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/partials/detail",
        response_class=http_api.HTMLResponse,
    )
    async def coins_partial_detail(request: http_api.Request):
        """
        Render the coin detail HTML shell.

        The shell has data-canonical on #coinDetailRoot; coin_detail.js
        reads it and fetches /api/detail to fill in the sections.
        """
        _user_id, err = await _check_coins_view(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        try:
            canonical = (
                request.query_params.get("canonical") or ""
            ).strip().upper()
        except Exception:
            canonical = ""

        # TASK 79.12h1 — an empty canonical is now allowed. The
        # shell renders with data-canonical="" and coin_detail.js
        # (TASK 79.12h2) resolves it client-side: last-opened →
        # first coin from the picker → error. Previously the
        # endpoint required a canonical and returned 400.

        if template_service is None:
            return http_api.HTMLResponse(
                content=(
                    "<div class='card'><p>"
                    "Template service unavailable."
                    "</p></div>"
                ),
                status_code=500,
            )

        context = {
            "module_name":  "crypto_coins",
            "canonical":    canonical,
            "current_user": request.session.get("user") or {},
        }

        try:
            html = await template_service.render(
                "partials/coin_detail.html", context
            )
        except Exception as exc:
            if logger:
                logger.log(
                    f"coin_detail render failed: {exc}",
                    level="ERROR", tag="crypto_coins",
                )
            return http_api.HTMLResponse(
                content=(
                    "<div class='card'><p>"
                    "Failed to render coin detail."
                    "</p></div>"
                ),
                status_code=500,
            )
        return http_api.HTMLResponse(content=html)

    # ----------------------------------------------------------
    # POST /crypto/coins/api/picker  (TASK 79.12d1)
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/api/picker",
        response_class=http_api.JSONResponse,
    )
    async def coins_api_picker(request: http_api.Request):
        """
        Return the compact coin list for the sidebar picker dropdown.

        Response:
            {
                "status": "success",
                "total":  287,
                "coins": [
                    {"canonical": "AAVE", "name": "Aave",
                     "icon_url": "...", "initials": "AA"},
                    ...
                ]
            }

        Sorted by canonical (ascending). The client filters locally
        by name/canonical in TASK 79.12d2; no pagination needed
        because the payload is ~30KB for ~300 coins.

        Auth: `crypto.coins.view` (same as the list endpoint).
        """
        _user_id, err = await _check_coins_view(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if coins_service is None:
            return _json_error(
                http_api, 503, "service_unavailable",
                "Coins service unavailable.",
            )

        try:
            if not coins_service.has_data():
                await coins_service.refresh_now(force=False)
        except Exception:
            pass

        try:
            coins = await coins_service.get_coins()
        except Exception as exc:
            if logger:
                logger.log(
                    f"picker get_coins failed: {exc}",
                    level="ERROR", tag="crypto_coins",
                )
            return _json_error(
                http_api, 500, "internal_error",
                "Failed to load coins.",
            )

        try:
            coins_sorted = sorted(
                coins, key=lambda c: (c.canonical or "").upper()
            )
        except Exception:
            coins_sorted = coins

        payload = [_serialize_picker_coin(c) for c in coins_sorted]

        return http_api.JSONResponse(
            content={
                "status": "success",
                "total":  len(payload),
                "coins":  payload,
            },
            status_code=200,
        )

    # ----------------------------------------------------------
    # POST /crypto/coins/api/last-opened  (TASK 79.12h1)
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/api/last-opened",
        response_class=http_api.JSONResponse,
    )
    async def coins_api_last_opened(request: http_api.Request):
        """
        Return the canonical of the coin the user opened most
        recently, or null.

        Response:
            {"status": "success", "canonical": "BTC" | null}

        Persisted by `coins_api_detail` on every successful load.
        Consumed by `coin_detail.js` (TASK 79.12h2) to resolve the
        default coin when the shell is opened without a canonical
        (e.g. clicking "Coin Detail" in the sidebar).

        Auth: `crypto.coins.view` (same as the list endpoint).
        """
        user_id, err = await _check_coins_view(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        canonical = None
        if preference_repo is not None:
            try:
                canonical = await preference_repo.get_last_opened(
                    user_id
                )
            except Exception:
                canonical = None

        return http_api.JSONResponse(
            content={
                "status":    "success",
                "canonical": canonical,
            },
            status_code=200,
        )

    # ----------------------------------------------------------
    # POST /crypto/coins/partials/fiat  (TASK 79.12b)
    # ----------------------------------------------------------
    @http_api.post(
        "/crypto/coins/partials/fiat",
        response_class=http_api.HTMLResponse,
    )
    async def coins_partial_fiat(request: http_api.Request):
        """
        Render the Fiat Currency placeholder partial.

        The partial shares the market-tab bar with coins_list.html so
        switching Cryptocurrency ↔ Fiat Currency works from either
        page. Content is a placeholder for now; the actual fiat
        rate table will land in a later phase.
        """
        _user_id, err = await _check_coins_view(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if template_service is None:
            return http_api.HTMLResponse(
                content=(
                    "<div class='card'><p>"
                    "Template service unavailable."
                    "</p></div>"
                ),
                status_code=500,
            )

        context = {
            "module_name":   "crypto_coins",
            "current_user":  request.session.get("user") or {},
            "active_market": "fiat",
        }

        try:
            html = await template_service.render(
                "partials/fiat_list.html", context
            )
        except Exception as exc:
            if logger:
                logger.log(
                    f"fiat_list render failed: {exc}",
                    level="ERROR", tag="crypto_coins",
                )
            return http_api.HTMLResponse(
                content=(
                    "<div class='card'><p>"
                    "Failed to render fiat list."
                    "</p></div>"
                ),
                status_code=500,
            )
        return http_api.HTMLResponse(content=html)

    # ----------------------------------------------------------
    # POST /crypto/coins/partials/settings
    # POST /settings/crypto/coins/partials/settings  (TASK 79.7.4b)
    # ----------------------------------------------------------
    # Both URLs route to the same handler. The second one is the
    # canonical URL for the account_settings extension (TASK 79.7.4b)
    # and follows the /settings/crypto/... convention of
    # crypto_providers. The first is kept for backward compatibility
    # (existing bookmarks, presence heartbeat registration from 79.8,
    # and any client that hard-coded the old path).
    @http_api.post(
        "/crypto/coins/partials/settings",
        response_class=http_api.HTMLResponse,
    )
    @http_api.post(
        "/settings/crypto/coins/partials/settings",
        response_class=http_api.HTMLResponse,
    )
    async def coins_partial_settings(request: http_api.Request):
        """
        Render the coin settings partial (HTML shell).

        The shell reads current preferences via the API endpoint
        after mount (inline JS below), then handles save via fetch.
        """
        user_id, err = await _check_settings_access(
            request, db_service, logger
        )
        if err is not None:
            return _json_error(
                http_api, err["status_code"],
                err["body"]["code"], err["body"]["message"],
            )

        if template_service is None:
            return http_api.HTMLResponse(
                content=(
                    "<div class='card'><p>"
                    "Template service unavailable."
                    "</p></div>"
                ),
                status_code=500,
            )

        context = {
            "module_name":  "crypto_coins",
            "current_user": request.session.get("user") or {},
        }

        try:
            html = await template_service.render(
                "partials/coins_settings.html", context
            )
        except Exception as exc:
            if logger:
                logger.log(
                    f"coins_settings render failed: {exc}",
                    level="ERROR", tag="crypto_coins",
                )
            return http_api.HTMLResponse(
                content=(
                    "<div class='card'><p>"
                    "Failed to render coin settings."
                    "</p></div>"
                ),
                status_code=500,
            )
        return http_api.HTMLResponse(content=html)


__all__ = ["register_routes"]

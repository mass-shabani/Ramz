"""
aggregator — build CoinData from provider observations.

Responsibilities
----------------
Given a flat list of `ProviderCoin` rows collected by the poller, this
module produces one `CoinData` per canonical coin, with:

    • provider_prices      — every price reported by every provider
    • reference_prices     — median per quote, FX-normalized
    • price_dispersion_pct — (max − min) / median × 100 per quote
    • available_quotes     — sorted quotes in reference_prices

Non-responsibilities
--------------------
    • Fetching (poller's job).
    • Sorting by volume / market cap (consumer's job).
    • Filtering by user preference (service's job).
    • Deciding which provider "wins" — there is no winner. Every
      provider's price is preserved in `provider_prices`.

Design intent
-------------
The UI is expected to display each provider's price in its own column
plus a "Spread %" column fed by `price_dispersion_pct`. The aggregator
must therefore retain every observation, not collapse to one value.

`reference_prices` is a derived convenience (median per quote, FX-
converted) for consumers that want a single number (charts, ranking,
analysis).

FX conversion
-------------
FX rates are conveyed as ordinary `ProviderCoin` rows where both
`canonical` and `quote` are currency codes. Example:

    ProviderCoin(canonical="USD", quote="RLS", price=Decimal("900000"))

means "1 USD = 900,000 RLS". The aggregator:

    1. Extracts the USD↔RLS rate (handles both orientations).
    2. Uses USDT ≈ USD (industry convention; divergence <1%).
    3. Fills missing target quotes in `reference_prices` only.
       Raw provider rows in `provider_prices` are never modified.

The USDT ≈ USD approximation is documented here. If a future version
needs stricter handling, extend `_fill_quotes` with an explicit
usdt_usd rate.

Currency exclusion
------------------
Currencies (USD, RLS, IRR, EUR, ...) appear as canonicals in raw
provider rows (from FX providers). They are NOT coins and must not
appear in CoinData. `DEFAULT_CURRENCY_CANONICALS` is the exclusion
list. USDT is intentionally NOT excluded — on Nobitex it is both a
tradable coin and a quote currency.
"""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Optional

from .interfaces import ProviderCoin
from .types import CoinData, ProviderPrice


DEFAULT_CURRENCY_CANONICALS = frozenset({
    "USD", "RLS", "IRR", "EUR", "GBP", "AED", "TRY",
})

# Target quotes the aggregator always tries to populate in
# `reference_prices`. Quotes reported by providers but not listed here
# are preserved in `reference_prices` as-is (median only, no FX fill).
TARGET_QUOTES = ("USDT", "RLS", "USD")


class Aggregator:
    """
    Builds CoinData from raw provider rows.

    Instantiated once by crypto_market (see market_service/api.py).
    Stateless across calls — `aggregate()` can be called concurrently
    from different coroutines as long as the input list is not mutated
    during iteration (the poller passes a fresh list per cycle).
    """

    def __init__(
        self,
        logger=None,
        currency_canonicals: Optional[frozenset] = None,
    ):
        self._logger = logger
        self._currency_canonicals = (
            currency_canonicals
            if currency_canonicals is not None
            else DEFAULT_CURRENCY_CANONICALS
        )

    # ----------------------------------------------------------
    # Public
    # ----------------------------------------------------------
    def aggregate(self, provider_coins: list[ProviderCoin]) -> list[CoinData]:
        """
        Build per-canonical CoinData from raw provider rows.

        Args:
            provider_coins: Flat list of rows from all providers for
                the current poll cycle. Order is irrelevant.

        Returns:
            One CoinData per non-currency canonical. Unordered.
            Empty list if input is empty or contains only currency
            rows.
        """
        if not provider_coins:
            return []

        # 1. FX rate (USD → RLS) — TASK 79.6-FIX-4.
        # Primary: market-derived (from cross-coin analysis).
        # Fallback: config/mock (only when market data is
        # insufficient, e.g. the very first poll cycle).
        # The mock is no longer on the critical path — it cannot
        # track the market automatically, and being static is
        # exactly what caused the earlier 108% spread.
        config_fx = self._extract_fx_usd_rls(provider_coins)
        market_fx = self._derive_market_fx_usd_rls(provider_coins)
        fx_usd_rls = market_fx if market_fx is not None else config_fx

        # 2. Group non-currency rows by canonical
        by_canonical: dict[str, list[ProviderCoin]] = defaultdict(list)
        for pc in provider_coins:
            if not pc or not pc.canonical:
                continue
            if pc.canonical in self._currency_canonicals:
                continue
            by_canonical[pc.canonical].append(pc)

        if not by_canonical:
            return []

        # 3. Build CoinData per canonical
        result: list[CoinData] = []
        for canonical, rows in by_canonical.items():
            coin = self._build_coin_data(canonical, rows, fx_usd_rls)
            if coin is not None:
                result.append(coin)

        return result

    # ----------------------------------------------------------
    # Per-canonical build
    # ----------------------------------------------------------
    def _convert_price_to_quote(
        self,
        price: Decimal,
        from_quote: str,
        to_quote: str,
        fx_usd_rls: Optional[Decimal],
    ) -> Optional[Decimal]:
        """
        TASK 79.9.2 — Convert a price from `from_quote` to `to_quote`.

        Uses FX rates only (not reference prices): using reference
        prices as anchors would normalize every non-native provider
        to the reference, collapsing the dispersion to zero. FX rates
        are objective exchange rates between currencies and preserve
        the actual differences between provider quotes.

        Current FX model (MVP, extensible):
            • USDT is treated as 1:1 pegged to USD (norm("USDT") == "USD").
            • USD ↔ RLS uses `fx_usd_rls` (the only rate available today).
            • Any other pair returns None (cannot convert yet).

        Future expansion (deferred, not in TASK 79.9.2):
            Replace this single-rate signature with a generic
            `fx_rates: dict[tuple[str, str], Decimal]` map populated by
            the FX provider, so additional fiats (EUR, AED, TRY, ...)
            work without touching this function.

        Returns:
            Decimal when the conversion is possible, None otherwise.
        """
        if not from_quote or not to_quote:
            return None
        if from_quote == to_quote:
            return price

        # Normalize USDT ≈ USD (1:1 pegged, common approximation).
        def _norm(q: str) -> str:
            return "USD" if q == "USDT" else q

        fq, tq = _norm(from_quote), _norm(to_quote)
        if fq == tq:
            return price

        if fx_usd_rls is None or fx_usd_rls <= 0:
            return None

        if fq == "USD" and tq == "RLS":
            return price * fx_usd_rls
        if fq == "RLS" and tq == "USD":
            return price / fx_usd_rls

        return None


    def _dispersion_converted(
        self,
        rows: list[ProviderCoin],
        target_quote: str,
        reference_prices: dict[str, Decimal],
    ) -> Optional[float]:
        """
        TASK 79.6-FIX — Dispersion of provider prices converted to
        `target_quote`, using market-implied conversion rates from
        `reference_prices` (NOT an external FX rate).

        Why reference-implied conversion?
            The previous version (TASK 79.9.2) converted via an
            external `fx_usd_rls` rate. When that rate differed from
            the market-implied rate (e.g. 3,000,000 vs. the actual
            ~1,000,000 RLS/USD used by Nobitex's own USDT/RLS pair),
            every multi-provider coin reported a systematic ~108%
            spread — because converting a Rial price with the wrong
            rate inflates it by the ratio of the two rates.

            Reference prices are the per-quote medians of provider
            prices, so they *are* the market-implied rates. Using
            their ratios guarantees self-consistency: a provider
            whose price equals the reference price converts back to
            the same value in any target quote.

        Algorithm:
            1. Group rows by provider.
            2. For each provider, pick one price:
                 • the native target_quote price if reported, else
                 • `pc.price × ref[target_quote] / ref[pc.quote]`.
            3. If fewer than two providers contributed → 0.0
               (single source = no observable spread).
            4. Median of the converted prices.
            5. Mean of all pairwise absolute differences / median × 100.

        Returns:
            0.0     — fewer than 2 providers, or all prices equal.
            float   — percentage (≥ 0).
            None    — median is zero (invalid), or `rows` is empty.
        """
        if not rows:
            return None

        by_provider: dict[str, list[ProviderCoin]] = defaultdict(list)
        for pc in rows:
            if not pc.provider:
                continue
            by_provider[pc.provider].append(pc)

        converted_prices: list[Decimal] = []
        for provider, provider_rows in by_provider.items():
            native = next(
                (pc.price for pc in provider_rows
                 if pc.quote == target_quote),
                None,
            )
            if native is not None:
                converted_prices.append(native)
                continue

            conv: Optional[Decimal] = None
            for pc in provider_rows:
                ref_from = reference_prices.get(pc.quote)
                ref_to   = reference_prices.get(target_quote)
                if (ref_from is not None and ref_from > 0
                        and ref_to is not None and ref_to > 0):
                    conv = pc.price * (ref_to / ref_from)
                    break
            if conv is not None:
                converted_prices.append(conv)

        if len(converted_prices) < 2:
            return 0.0

        converted_prices.sort()
        n = len(converted_prices)
        if n % 2 == 1:
            median = converted_prices[n // 2]
        else:
            median = (converted_prices[n // 2 - 1] + converted_prices[n // 2]) / 2
        if median == 0:
            return None

        total_diff = Decimal(0)
        total_pairs = 0
        for i in range(n):
            for j in range(i + 1, n):
                total_diff += abs(converted_prices[i] - converted_prices[j])
                total_pairs += 1

        if total_pairs == 0:
            return 0.0

        mean_diff = total_diff / total_pairs
        return float(mean_diff / median * 100)


    def _compute_pair_spreads(
        self,
        rows: list[ProviderCoin],
        fx_usd_rls: Optional[Decimal],
    ) -> dict:
        """
        TASK 79.6-FIX-3 — pair-wise spreads between distinct
        (provider, quote) observations of the same canonical coin.

        Two earlier approaches failed:
            • 79.9.2 — convert to target quote via external fx.
              Produced ~108% whenever fx disagreed with the market.
            • 79.6-FIX — convert via reference-implied rates.
              Collapsed to 0 because each quote had a single
              provider, making the median tautologically equal to
              that provider's price.

        This version uses, in order of preference:
            1. The *source provider's own* implied rate — e.g. if
               Nobitex supplies both RLS and USDT prices for BTC,
               its RLS/USDT ratio is the "ground truth" for the
               pair (Nobitex vs. CoinGecko).
            2. Any provider's implied rate (cross-provider).
            3. The USDT ≈ USD peg (1:1).
            4. The external fx_usd_rls (USD ↔ RLS only).

        Pairs that cannot be converted are skipped (not counted
        as 0), so a coin with a single provider yields aggregate
        = None (logical null for the UI).

        Returns:
            {
                "aggregate": Optional[float],
                "per_quote": dict[str, float],
                "pairs":     list[dict],
            }
        """
        if not rows:
            return {"aggregate": None, "per_quote": {}, "pairs": []}

        # --- Build provider-implied rates ---
        # implied[(provider, from_q, to_q)] = how many `to_q` units
        # is 1 `from_q` unit, according to this provider's own
        # prices for THIS canonical coin.
        # Derivation: (price_in_from_q / 1 coin) and
        #             (price_in_to_q   / 1 coin) →
        #             1 from_q = (to_q.price / from_q.price) to_q units.
        by_provider: dict[str, list[ProviderCoin]] = defaultdict(list)
        for pc in rows:
            if not pc.provider or not pc.quote:
                continue
            if pc.price is None or pc.price <= 0:
                continue
            by_provider[pc.provider].append(pc)

        implied: dict[tuple, Decimal] = {}
        for provider, prov_rows in by_provider.items():
            for pq_from in prov_rows:
                for pq_to in prov_rows:
                    if pq_from.quote == pq_to.quote:
                        continue
                    if pq_from.price <= 0:
                        continue
                    implied[(provider, pq_from.quote, pq_to.quote)] = (
                        pq_to.price / pq_from.price
                    )

        def _norm(q: str) -> str:
            return "USD" if q == "USDT" else q

        def convert(
            price: Decimal,
            from_q: str,
            to_q: str,
            prefer_provider: Optional[str] = None,
        ) -> Optional[Decimal]:
            """Convert `price` from `from_q` to `to_q` in priority
            order (see method docstring)."""
            if from_q == to_q:
                return price

            # 1a. Preferred provider's own implied rate.
            if prefer_provider is not None:
                key = (prefer_provider, from_q, to_q)
                if key in implied:
                    return price * implied[key]

            # 1b. Any provider's implied rate.
            for (prov, fq, tq), rate in implied.items():
                if fq == from_q and tq == to_q:
                    return price * rate

            # 2. USDT ≈ USD peg.
            if _norm(from_q) == _norm(to_q):
                return price

            # 3. External FX (USD ↔ RLS only).
            if fx_usd_rls is not None and fx_usd_rls > 0:
                fq_n, tq_n = _norm(from_q), _norm(to_q)
                if fq_n == "USD" and tq_n == "RLS":
                    return price * fx_usd_rls
                if fq_n == "RLS" and tq_n == "USD":
                    return price / fx_usd_rls

            return None

        # --- Iterate all pairs of distinct providers ---
        items: list[ProviderCoin] = []
        for pc in rows:
            if not pc.provider or not pc.quote:
                continue
            if pc.price is None or pc.price <= 0:
                continue
            items.append(pc)

        pairs: list[dict] = []
        per_quote_sums: dict[str, list[float]] = defaultdict(list)

        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a = items[i]
                b = items[j]
                if a.provider == b.provider:
                    continue

                if a.quote == b.quote:
                    avg = (a.price + b.price) / 2
                    if avg <= 0:
                        continue
                    spread_pct = float(
                        abs(a.price - b.price) / avg * 100
                    )
                else:
                    b_conv = convert(
                        b.price, b.quote, a.quote,
                        prefer_provider=b.provider,
                    )
                    if b_conv is None:
                        continue
                    avg = (a.price + b_conv) / 2
                    if avg <= 0:
                        continue
                    spread_pct = float(
                        abs(a.price - b_conv) / avg * 100
                    )

                pairs.append({
                    "provider_a": a.provider,
                    "quote_a":    a.quote,
                    "provider_b": b.provider,
                    "quote_b":    b.quote,
                    "spread_pct": round(spread_pct, 4),
                })
                per_quote_sums[a.quote].append(spread_pct)
                if b.quote != a.quote:
                    per_quote_sums[b.quote].append(spread_pct)

        if not pairs:
            return {"aggregate": None, "per_quote": {}, "pairs": []}

        aggregate = (
            sum(p["spread_pct"] for p in pairs) / len(pairs)
        )
        per_quote = {
            q: round(sum(vals) / len(vals), 4)
            for q, vals in per_quote_sums.items()
            if vals
        }

        return {
            "aggregate": round(aggregate, 4),
            "per_quote": per_quote,
            "pairs":     pairs,
        }

    def _build_coin_data(
        self,
        canonical: str,
        rows: list[ProviderCoin],
        fx_usd_rls: Optional[Decimal],
    ) -> Optional[CoinData]:
        """
        Build one CoinData from all rows for a single canonical.
        Returns None only if `rows` is empty (defensive).
        """
        if not rows:
            return None

        # --- 1. provider_prices (every observation kept) ---
        provider_prices: dict[str, list[ProviderPrice]] = defaultdict(list)
        sources: set[str] = set()
        latest_updated_at: Optional[datetime] = None

        for pc in rows:
            provider_prices[pc.provider].append(ProviderPrice(
                provider=pc.provider,
                quote=pc.quote,
                price=pc.price,
                change_24h=pc.change_24h,
                volume_24h=pc.volume_24h,
                updated_at=pc.updated_at,
                changes=dict(pc.changes or {}),
            ))
            if pc.provider:
                sources.add(pc.provider)
            if pc.updated_at is not None:
                if latest_updated_at is None or pc.updated_at > latest_updated_at:
                    latest_updated_at = pc.updated_at

        # Sort each provider's prices stably by quote for a deterministic
        # JSON output. Consumers can rely on this ordering.
        for provider_name in provider_prices:
            provider_prices[provider_name].sort(key=lambda pp: pp.quote)

        # --- 2. Prices grouped by quote, across providers ---
        prices_by_quote: dict[str, list[Decimal]] = defaultdict(list)
        for pc in rows:
            prices_by_quote[pc.quote].append(pc.price)

        # --- 3. reference_prices (median per quote) ---
        reference_prices: dict[str, Decimal] = {}
        for quote, prices in prices_by_quote.items():
            reference_prices[quote] = self._median(prices)

        # --- 4. FX fill (only reference_prices is modified) ---
        # Moved ahead of dispersion (TASK 79.9.2) so that
        # `reference_prices.keys()` already contains every quote we
        # can target (native + FX-filled). Dispersion then iterates
        # the full set of target quotes.
        reference_prices = self._fill_quotes(reference_prices, fx_usd_rls)

        # --- 5. spread computation (TASK 79.6-FIX-3) ---
        # Pair-wise spreads between distinct (provider, quote)
        # observations. Uses provider-implied conversion rates
        # first, then the external fx_usd_rls only when needed.
        # `price_dispersion_pct` remains populated for backward
        # compatibility (mean per quote side); the new fields
        # (`spread_aggregate_pct`, `spread_pairs`) carry the full
        # picture.
        spread_info = self._compute_pair_spreads(rows, fx_usd_rls)
        price_dispersion_pct: dict[str, Optional[float]] = (
            spread_info["per_quote"]
        )

        # --- 6. available_quotes (sorted, JSON-friendly) ---
        available_quotes = sorted(reference_prices.keys())

        # --- 7. Metadata (best-effort from any row) ---
        name, icon_url = self._pick_metadata(rows)

        # --- 7b. Changes (per-provider, per-timeframe) ---
        # Shape: {provider: {timeframe: percent}}.
        # Preserve every timeframe a provider reported, but skip
        # empty per-provider dicts so consumers can distinguish
        # "provider did not report any change" from "reported zero".
        changes_by_provider: dict[str, dict[str, Optional[float]]] = {}
        for pc in rows:
            provider = pc.provider
            pc_changes = pc.changes or {}
            if not pc_changes:
                continue
            bucket = changes_by_provider.setdefault(provider, {})
            for tf, pct in pc_changes.items():
                if not isinstance(tf, str) or not tf:
                    continue
                # First non-None wins per (provider, timeframe).
                if tf not in bucket or bucket[tf] is None:
                    bucket[tf] = pct

        return CoinData(
            canonical=canonical,
            provider_prices=dict(provider_prices),
            reference_prices=reference_prices,
            price_dispersion_pct=price_dispersion_pct,
            available_quotes=available_quotes,
            name=name,
            symbol_display=canonical,
            icon_url=icon_url,
            sources=sorted(sources),
            updated_at=latest_updated_at,
            changes=changes_by_provider,
            spread_aggregate_pct=spread_info["aggregate"],
            spread_pairs=spread_info["pairs"],
        )

    # ----------------------------------------------------------
    # Metadata
    # ----------------------------------------------------------
    def _pick_metadata(
        self, rows: list[ProviderCoin]
    ) -> tuple[Optional[str], Optional[str]]:
        """
        Best-effort extraction of name and icon_url from any row.

        Providers that report these (CoinGecko) supply them; providers
        that don't (Nobitex) leave them None. First non-empty value wins.
        """
        name: Optional[str] = None
        icon_url: Optional[str] = None
        for pc in rows:
            if name is None and pc.name:
                name = pc.name
            if icon_url is None and pc.icon_url:
                icon_url = pc.icon_url
            if name is not None and icon_url is not None:
                break
        return name, icon_url

    # ----------------------------------------------------------
    # Statistics
    # ----------------------------------------------------------
    def _median(self, prices: list[Decimal]) -> Decimal:
        """
        Median of a non-empty list of Decimal values.

        For even-length lists, returns the arithmetic mean of the two
        middle values (standard statistical definition). Callers must
        guarantee a non-empty list; `prices_by_quote` entries are
        created only when at least one price was appended.
        """
        sorted_prices = sorted(prices)
        n = len(sorted_prices)
        if n % 2 == 1:
            return sorted_prices[n // 2]
        a = sorted_prices[n // 2 - 1]
        b = sorted_prices[n // 2]
        return (a + b) / Decimal(2)

    def _dispersion(
        self, prices: list[Decimal], reference: Decimal
    ) -> Optional[float]:
        """
        Percent dispersion: (max − min) / median × 100.

        Returns None when:
            • fewer than two observations (no spread to measure),
            • reference is zero (would divide by zero).

        The result is a `float` because percent values are inherently
        approximate and JSON-friendly as float.
        """
        if len(prices) < 2:
            return None
        if reference is None or reference == 0:
            return None
        try:
            spread = (max(prices) - min(prices)) / reference * Decimal(100)
            return float(spread)
        except Exception:
            return None

    # ----------------------------------------------------------
    # FX
    # ----------------------------------------------------------
    def _derive_market_fx_usd_rls(
        self, coins: list[ProviderCoin]
    ) -> Optional[Decimal]:
        """
        TASK 79.6-FIX-4 — Derive the USD→RLS rate from cross-coin
        market data.

        Why not rely on the config/mock FX source?
            The mock rate is a static placeholder. In the current
            environment it was 900,000 RLS/USD while the market
            rate implied by Nobitex's own USDT/RLS pairs was
            ~3,030,000 — a 3.37× gap that pushed every RLS↔USD
            spread to ~108%. The mock can never track the market
            automatically, so it must not be on the critical path.

        How:
            Iterate every non-currency canonical that has both a
            CoinGecko USD price and a Nobitex RLS price; each gives
            `implied = RLS / USD`. Also include every canonical
            that has both a Nobitex USDT price and a Nobitex RLS
            price (`implied = RLS / USDT`). Take the median — no
            single coin (including USDT itself) can dominate.

            For USDT (a stablecoin) this yields the fair-market fx
            rate: the median is dominated by BTC/ETH/etc., not by
            USDT's own premium/discount. So comparing USDT's
            Nobitex RLS price against `USDT_USD × fx` measures
            USDT's real Nobitex premium, not an artifact of a
            stale mock.

        USDT ≈ USD peg:
            `implied = RLS / USDT` is treated as a USD/RLS rate
            because USDT tracks the dollar within sub-percent. The
            approximation is the same one already documented in
            `_fill_quotes` and `_convert_price_to_quote`.

        Returns:
            Decimal of RLS per 1 USD (median), or None if no coin
            has both quotes yet (e.g. very first poll cycle before
            any USDT/RLS pair was observed).
        """
        if not coins:
            return None

        by_canonical: dict[str, dict[str, dict[str, Decimal]]] = (
            defaultdict(lambda: defaultdict(dict))
        )
        for pc in coins:
            if not pc or not pc.canonical:
                continue
            if pc.canonical in self._currency_canonicals:
                continue
            if not pc.provider or not pc.quote:
                continue
            if pc.price is None or pc.price <= 0:
                continue
            by_canonical[pc.canonical][pc.provider][pc.quote] = pc.price

        rates: list[Decimal] = []
        for canonical, by_prov in by_canonical.items():
            cg = by_prov.get("coingecko", {})
            nb = by_prov.get("nobitex", {})

            # Method A: CoinGecko USD + Nobitex RLS
            usd_cg = cg.get("USD")
            rls_nb = nb.get("RLS")
            if (usd_cg is not None and usd_cg > 0
                    and rls_nb is not None and rls_nb > 0):
                rates.append(rls_nb / usd_cg)

            # Method B: Nobitex USDT + Nobitex RLS
            usdt_nb = nb.get("USDT")
            if (usdt_nb is not None and usdt_nb > 0
                    and rls_nb is not None and rls_nb > 0):
                rates.append(rls_nb / usdt_nb)

        if not rates:
            return None

        rates.sort()
        n = len(rates)
        if n % 2 == 1:
            return rates[n // 2]
        return (rates[n // 2 - 1] + rates[n // 2]) / 2

    def _extract_fx_usd_rls(
        self, coins: list[ProviderCoin]
    ) -> Optional[Decimal]:
        """
        Return "how many RLS per 1 USD", handling both orientations.

        • (canonical="USD", quote="RLS", price=X)   → X
        • (canonical="RLS", quote="USD", price=Y>0) → 1 / Y

        Returns None if no FX rate is available.
        """
        for pc in coins:
            if not pc or not pc.canonical or not pc.quote:
                continue
            if pc.canonical == "USD" and pc.quote == "RLS":
                return pc.price
            if pc.canonical == "RLS" and pc.quote == "USD":
                if pc.price > 0:
                    return Decimal(1) / pc.price
        return None

    def _fill_quotes(
        self,
        reference_prices: dict[str, Decimal],
        fx_usd_rls: Optional[Decimal],
    ) -> dict[str, Decimal]:
        """
        Fill missing target quotes in `reference_prices` via FX.

        Only `reference_prices` is modified. `provider_prices` is
        never touched — provider observations are always raw.

        Approximation: USDT ≈ USD.
        """
        result = dict(reference_prices)

        # 1. USDT ≈ USD (identity)
        if "USD" in result and "USDT" not in result:
            result["USDT"] = result["USD"]
        if "USDT" in result and "USD" not in result:
            result["USD"] = result["USDT"]

        # 2. Cross-quote via RLS if FX is available
        if fx_usd_rls is None or fx_usd_rls <= 0:
            return result

        if "RLS" not in result:
            if "USD" in result:
                result["RLS"] = result["USD"] * fx_usd_rls
            elif "USDT" in result:
                result["RLS"] = result["USDT"] * fx_usd_rls

        if "RLS" in result:
            if "USD" not in result:
                result["USD"] = result["RLS"] / fx_usd_rls
            if "USDT" not in result:
                result["USDT"] = result["RLS"] / fx_usd_rls

        return result

    # ----------------------------------------------------------
    # Internal
    # ----------------------------------------------------------
    def _log(self, message: str, level: str = "INFO") -> None:
        if self._logger:
            try:
                self._logger.log(message, level=level, tag="crypto_market")
            except Exception:
                pass

    def __repr__(self) -> str:
        return (
            f"Aggregator(currencies={len(self._currency_canonicals)})"
        )


__all__ = [
    "Aggregator",
    "DEFAULT_CURRENCY_CANONICALS",
    "TARGET_QUOTES",
]

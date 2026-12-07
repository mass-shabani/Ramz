# crypto_coins — Market List & Coin Detail

> Reference documentation for the `crypto_coins` module.
>
> **Module version:** 1.3.0 (post Phase-3 completion)
> **Related modules:** `crypto_market` (data), `crypto_providers` (providers), `user_panel` (routing)
> **Last phase:** Phase 3 — Markets enhancement (TASKs 79.1 → 79.13)

---

## 1. Overview

`crypto_coins` is the UI module for the cryptocurrency market. It owns:

- The **Markets page** (`?section=markets`): a tabular view of every coin with per-provider prices, 24h changes, spread, and reference price.
- The **Coin Detail page** (`?section=coin&canonical=X`): a per-coin view with reference prices, spreads (per quote and per provider pair), and a per-provider breakdown.
- The **Coin picker** (sidebar / icon dropdown): a searchable list of every coin the user can open.
- The **Dashboard widget** (top-coins): a compact 5-row summary for `/panel`.
- The **Coin Settings** section under `/settings/account` (favorites, display currency, rows per page).
- **Presence heartbeat** that keeps `crypto_market`'s poller alive while a coins page is open.

`crypto_coins` does **not** fetch from external APIs directly. All data comes from `crypto_market_service` (which owns the poller and aggregator). It also does **not** own any credentials — those live in `crypto_providers`.

### Dependencies (`manifest.requires`)

```
core_logger, core_config, http_api, template_service,
component_service, app_db_service, crypto_market_service
```

### Public services (`manifest.provides`)

- `crypto_coins_service` (instance of `CoinsService`)

---

## 2. Public API

### 2.1. HTTP endpoints

All endpoints live in `app/crypto_coins/routes.py`, inside `register_routes()`. They all require a valid session and the `crypto.coins.view` grant (except settings endpoints, which require `crypto.coins.favorite`).

| Method | Path | Grant | Purpose |
|--------|------|-------|---------|
| POST | `/crypto/coins/api/list` | view | Full coin list (JSON for `<ramz-table>`) |
| POST | `/crypto/coins/partials/list` | view | Markets HTML shell |
| POST | `/crypto/coins/api/favorite/toggle` | favorite | Toggle a coin in/out of favorites |
| POST | `/crypto/coins/api/settings` | favorite | Read current settings |
| POST | `/crypto/coins/api/settings/save` | favorite | Save settings |
| POST | `/crypto/coins/api/summary` | view | Top N coins for dashboard widget |
| POST | `/crypto/coins/api/detail` | view | Full coin data for detail page |
| POST | `/crypto/coins/partials/detail` | view | Detail HTML shell |
| POST | `/crypto/coins/api/picker` | view | Compact coin list for picker |
| POST | `/crypto/coins/api/last-opened` | view | Return last-opened canonical |
| POST | `/crypto/coins/partials/fiat` | view | Fiat placeholder shell |
| POST | `/crypto/coins/partials/settings`<br>POST | `/settings/crypto/coins/partials/settings` | favorite | Settings HTML shell (alias) |

### 2.2. CoinsService methods

`app/crypto_coins/services.py::CoinsService`:

| Method | Purpose |
|--------|---------|
| `get_coins(canonicals=None)` | Return current aggregated snapshot (`list[CoinData]`) |
| `get_coin(canonical)` | Return one `CoinData` or `None` |
| `refresh_now(force=False)` | Trigger debounced poll refresh |
| `has_data()` | True if at least one poll cycle completed |
| `info()` | Dict summary for introspection |

`CoinsService` is a thin passthrough over `crypto_market_service` — it has no user-grant logic (that lives in routes) and does not serialize.

---

## 3. Data flow

```
                        ┌──────────────────────┐
                        │  crypto_providers    │
                        │  (Nobitex, CoinGecko,│
                        │   FX)                │
                        └──────────┬───────────┘
                                   │ ProviderCoin rows
                                   ▼
                        ┌──────────────────────┐
                        │  crypto_market       │
                        │  - poller (10s)      │
                        │  - aggregator        │
                        │  - presence registry │
                        └──────────┬───────────┘
                                   │ CoinData objects
                                   ▼
                        ┌──────────────────────┐
                        │  crypto_market_service│
                        └──────────┬───────────┘
                                   │ get_coins()
                                   ▼
                        ┌──────────────────────┐
                        │  CoinsService        │
                        └──────────┬───────────┘
                                   │ raw CoinData
                                   ▼
                        ┌──────────────────────┐
                        │  routes.py           │
                        │  _serialize_* helpers│
                        └──────────┬───────────┘
                                   │ JSON / HTML
                                   ▼
                        ┌──────────────────────┐
                        │  Browser             │
                        │  coins_list.js       │
                        │  coin_detail.js      │
                        │  coin_picker.js      │
                        └──────────────────────┘
```

Serialization is done in routes (not service) because it is presentation logic — the JSON shape expected by `<ramz-table>` would couple `CoinsService` to a specific UI contract.

---

## 4. Preferences

`crypto_coins` stores per-user preferences in `crypto_user_preference` (namespace `module="coins"`). Access via `UserPreferenceRepository`.

| Key | Type | Default | Valid values | Purpose |
|-----|------|---------|--------------|---------|
| `favorites` | JSON list of strings | `[]` | canonical symbols (uppercase) | User's starred coins |
| `display_currency` | string | `"USDT"` | `{"USDT", "RLS", "USD"}` | Reference-price column currency |
| `rows_per_page` | int (string-encoded) | `50` | `10..500` | Reserved for future pagination |
| `tab` | string | `"all"` | `{"favorites", "all"}` | Markets inner tab |
| `sort_state` | JSON dict | `{}` | `{column: mode}` | Per-column sort, single-column |
| `last_opened` | string | `null` | canonical symbol | Default coin in detail page |

`sort_state` shape:

```json
{
  "nobitex":    "price_desc",
  "coingecko":  "change_asc",
  "_reference": "price_asc"
}
```

Only one entry is active at a time (single-column sort — FIX-4), but the schema supports multiple entries for future use.

---

## 5. Spread computation

Spread is the *percent difference* between providers of the same coin. It is computed in `crypto_market` (aggregator) and **serialized** by `crypto_coins`.

### 5.1. Market-implied FX

The aggregator derives a market-implied USD↔RLS rate by taking the median of:

- For each non-currency coin with both a CoinGecko USD price and a Nobitex RLS price: `RLS / USD`.
- For each coin with both a Nobitex USDT and Nobitex RLS price: `RLS / USDT` (USDT ≈ USD peg).

This replaces the config/mock FX (which is a static placeholder and cannot track the market). The mock is used only as a fallback on the very first poll cycle, before any cross-coin data is available.

### 5.2. Pair-wise conversion priority

For each pair of distinct `(provider, quote)` observations of the same canonical:

1. If quotes match: compute spread directly on the two prices.
2. Else convert with, in priority order:
   - **Provider-implied**: if a provider reports both quotes for the coin, use its own ratio (`pc.price × ratio`).
   - **Any-provider-implied**: same, but from any provider.
   - **USDT ≈ USD peg**: 1:1.
   - **External fx (fallback only)**: USD ↔ RLS via the aggregator's config fx.

Pairs that cannot be converted are skipped (not counted as 0). A coin with a single convertable provider yields `spread_aggregate_pct = null` — this is logical null (not "0%" and not an error).

### 5.3. Aggregate

- `spread_aggregate_pct` = mean of every pair's `spread_pct`.
- `spread_pairs` = full list of `{provider_a, quote_a, provider_b, quote_b, spread_pct}`.
- `price_dispersion_pct` = legacy per-quote mean (kept for backward compatibility).

---

## 6. UI components

### 6.1. Templates (`templates/partials/`)

| File | Purpose |
|------|---------|
| `coins_list.html` | Markets page (tab bar, table, footer averages) |
| `coin_detail.html` | Detail page (card, reference grid, spread sections, providers) |
| `coins_settings.html` | Coin Settings form (display currency, rows per page) |
| `fiat_list.html` | Fiat placeholder (shares market-tab bar) |

Loaded via `content-container` (partials) — no full page navigation.

### 6.2. JavaScript (`static/js/`)

| File | Purpose | Registered for |
|------|---------|----------------|
| `coins_list.js` | Markets: tab/sort/favorite/coin-link handler | `/crypto/coins/partials/list` |
| `coin_detail.js` | Detail: load, favorite, back-to-markets, default resolve | `/crypto/coins/partials/detail` |
| `coin_picker.js` | Sidebar / icon dropdown picker | list, fiat, detail, `/panel/dashboard` |
| `market_tabs.js` | Cryptocurrency / Fiat Currency toggle | list, fiat |
| `presence.js` | Presence heartbeat (30s interval + leave beacon) | list, settings, detail, account_settings-settings |
| `coins_settings.js` | Settings form save | settings, account_settings-settings |
| `top-coins-widget.js` | Dashboard widget (`<top-coins-widget>`) | `/panel/dashboard` |

All scripts use `window[UNIQUE_KEY]` guards for idempotency across `content-container` re-injections.

### 6.3. Content script registration

In `app/crypto_coins/module.py::start()`, the module calls `component_service.register_content_script(url_pattern, script_url)` for each `(URL, script)` pair. `content-container` loads these via `fetch(cache: 'no-cache') + inline <script>` (TASK 79.9.7-FIX) — not `<script src>`, to avoid stale HTTP cache. Registered scripts:

```
/crypto/coins/partials/list         → coins_list.js, presence.js, market_tabs.js, coin_picker.js
/crypto/coins/partials/fiat         → market_tabs.js, coin_picker.js
/crypto/coins/partials/detail       → coin_detail.js, presence.js, coin_picker.js
/crypto/coins/partials/settings     → coins_settings.js, presence.js
/settings/crypto/coins/partials/settings → coins_settings.js, presence.js
/panel/dashboard                    → top-coins-widget.js, coin_picker.js
```

---

## 7. Navigation & URL routing

### 7.1. `?section=` mapping

`user_panel/routes.py::panel_view` resolves `?section=X` to an `initial_endpoint`:

| `?section=` | `initial_endpoint` |
|-------------|--------------------|
| `dashboard` (default) | `/panel/dashboard` |
| `markets` (crypto) | `/crypto/coins/partials/list` |
| `markets&market=fiat` | `/crypto/coins/partials/fiat` |
| `coin` (with canonical) | `/crypto/coins/partials/detail?canonical=X` |
| `coin` (no canonical) | `/crypto/coins/partials/detail` → resolve client-side |
| `analytics`, `predictions`, `portfolio`, `alerts`, `settings` | `/panel/<section>` |

### 7.2. AJAX navigation

`panel_layout.html` (the shell) wires a small JS IIFE that:

1. Listens for `ramz:load-content` events (dispatched by `menu-item.js` and a few JS modules) → `pushState` + `setActiveSection`.
2. Listens for `popstate` → reload the endpoint via `content-container.load()`.
3. Listens for `ramz:content-loaded` → sync the sidebar with the current URL (TASK 79.12j).
4. Has a special case for `/crypto/coins/partials/detail*` — since it isn't a "section" (requires `canonical`), the listener maps it to `?section=coin[&canonical=X]`.

### 7.3. Coin default resolve

When `?section=coin` is opened without a `canonical` (e.g. sidebar click), `coin_detail.js::boot()` resolves it:

1. `POST /crypto/coins/api/last-opened` → returns the user's last-opened canonical (or null).
2. Fall back to `POST /crypto/coins/api/picker` → first coin sorted by canonical.
3. If both fail: show error `"No coins available. Please open the Markets page first."`

After resolve, the URL is updated with `history.replaceState` (so the back button returns to the previous section, not to a canonical-less shell).

### 7.4. Last-opened persistence

`coins_api_detail` calls `preference_repo.set_last_opened(user_id, canonical)` after a successful load. This means **every** coin detail view (from the list, from the sidebar picker, from a direct URL) updates `last_opened`.

---

## 8. Access control

Two grants gate `crypto_coins`:

| Grant | Role coverage | What it unlocks |
|-------|---------------|-----------------|
| `crypto.coins.view` | `limit-user`, `user`, `up-user`, `manager`, `admin`, `super-admin` | Markets list, coin detail, picker, last-opened, dashboard widget |
| `crypto.coins.favorite` | `limit-user`, `user`, `up-user`, `manager`, `admin`, `super-admin` | Favorite toggle, settings read/save, Coin Settings section |

Both grants are seeded in `db_scripts/create_db.v11.0.sql` § 10.7 and extended by `db_scripts/migration_v11_1_extend_crypto_grants.sql` (which added `limit-user` and `user`).

### Pattern in routes

```python
# 1. session + enabled + not revoked (fail-open on transient DB error)
user_id, err = await _check_coins_view(request, db_service, logger)

# 2. grant check (fail-closed)
if not await db_service.has_access(user_id, "crypto.coins.view"):
    return 403

# 3. business logic
```

`_check_coins_view` is fail-closed on grant-check DB errors → 503 (not "allow"). `_ensure_authenticated` inside it is fail-open on *session* check errors → allow (to avoid mass eviction on transient DB issues).

---

## 9. Known limitations

- **Presence is in-memory** (`crypto_market`'s `PresenceRegistry`, TTL 90s). Works for single-worker. Multi-worker deployment would need Redis.
- **Poll interval 10s** — fine for list, not for real-time (that's `crypto_charts`'s problem).
- **Spread uses reference-implied or fx conversions** — for pairs where the market has no clean cross-coin rate, the fx fallback may be stale.
- **Picker payload ~30KB** (287+ coins, no pagination). Adding more providers or coins will eventually need pagination or lazy filter.
- **Mock fx is a fallback only** — used on the first poll cycle before any cross-coin data is available. Never on the critical path.
- **Single-column sort** in UI (FIX-4). Backend supports multi-column, but the dropdown sets exactly one column at a time.
- **`rows_per_page` preference** is stored but not enforced (the table always renders all filtered rows). Future task.

---

## 10. Related modules

| Module | Relationship |
|--------|--------------|
| `crypto_market` | Data source. `CoinsService` wraps `crypto_market_service`. Owns the poller and aggregator; handles presence, spread computation, FX derivation. |
| `crypto_providers` | Provider implementations (Nobitex, CoinGecko, FX) and credential storage. Feeds `crypto_market`'s poller. |
| `user_panel` | Owns the sidebar, `?section=` routing, and the `content-container`. `panel_layout.html` wires `ramz:load-content`, `popstate`, and `ramz:content-loaded` listeners. |
| `ui_components` | `content-container`, `ramz-table`, `ramz-card`, `ramz-menu-item`, `ramz-dialog`, etc. `crypto_coins` depends on these for rendering. |
| `account_setting` | Hosts the "Crypto Settings" group where `Coin Settings` lives (via `ui.account_setting.sections` extension). |

---

## Appendix: Version history

| Version | Milestone |
|---------|-----------|
| 0.1.0 | Skeleton + `CoinsService` |
| 0.2.0 | `UserPreferenceRepository` |
| 0.3.0 | `/api/list` + `/partials/list` |
| 0.4.x | Settings (routes, template, save) |
| 0.5.x | Favorite toggle, dashboard widget, sidebar extensions |
| 0.6.x | Presence heartbeat |
| 0.7.x | URL routing, account_settings migration, grant extension |
| 0.8.x | `changes` dict, `_loadScript` cache fix, sort delegation |
| 0.9.x | `spread_aggregate_pct` + `spread_pairs`, tab/sort persistence |
| 1.0.0 | Phase 3 completion (Markets) |
| 1.1.x | Coin detail page |
| 1.2.x | Market tabs (Crypto/Fiat), coin picker, last-opened, AJAX nav fixes, dynamic card meta |
| **1.3.0** | **Phase 3 finalization (this document)** |
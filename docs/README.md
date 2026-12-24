# Ramz Project — Documentation

Reference documentation for the Ramz project.

## What is Ramz?

Ramz is a modular cryptocurrency web application built on the **Massir**
framework. It combines a Python backend (FastAPI + Jinja2) with a
framework-agnostic frontend (native Web Components — no Lit, no Vue,
no React).

## Documentation index

| File | Purpose |
|------|---------|
| [architecture.md](architecture.md) | Layers, module categories, data flow |
| [access-control.md](access-control.md) | Level + rank authorization, caching |
| [admin-panel.md](admin-panel.md) | Admin panel: 5 sections, routes, permissions |
| [extension-system.md](extension-system.md) | Injecting contributions into shared components |
| [crypto-coins.md](crypto-coins.md) | crypto_coins module: markets, coin detail, picker, spread |

## Reading order (new developer)

1. **architecture.md** — understand the shape of the project.
2. **access-control.md** — understand how authorization works
   (single most important subsystem).
3. **admin-panel.md** — understand the main administrative surface.
4. **extension-system.md** — understand how to extend shared UI
   without editing component files.
5. **crypto-coins.md** — understand the crypto Phase 3 (markets, detail, picker).

## Current state

| Component | Status |
|-----------|--------|
| Database schema | v11.0 (+ migration v11.1) |
| Massir framework | 0.2.0 Alpha |
| Python | 3.13 |
| Frontend | Native Web Components (16 active) |
| Modules | 19 (4 Massir system, 6 Ramz infra, 6 Ramz pages, 3 crypto) |
| Gen 2 (admin_panel) | ✅ Complete |
| Phase 3 (crypto_coins) | ✅ Complete |

## Recent capabilities

### Phase 3 — Crypto Markets (complete)

- **Markets page** — `<ramz-table>` with tab bar (Favorites / All Coins), per-provider price columns (Nobitex, CoinGecko), 24h change with colored icons, spread %, reference price in preferred currency. Sort per column (price/change, asc/desc), footer with per-provider 24h averages.
- **Coin Detail page** — `?section=coin&canonical=X`, reference prices per quote, spread by quote, pair-wise spreads table, providers breakdown (price, change, volume with unit). Favorite toggle. Back to Markets (AJAX).
- **Coin Picker** — dropdown on the coin icon (or sidebar) with search filter, ~290 coins, cached in-memory, click to switch coin (AJAX, no reload).
- **Last-opened memory** — per-user preference; opening `?section=coin` without a canonical resolves to last-opened coin (or first from picker).
- **AJAX navigation** — Markets ↔ Detail ↔ Sidebar all via `content-container` (no full reloads), URL sync via `history.pushState` + `popstate`, sidebar active state always matches URL.
- **Spread computation** — pair-wise between distinct providers, market-implied FX (median of cross-coin USD↔RLS rates), fallback chain (provider-implied → peg → external fx).
- **CoinsService** — public API wrapping `crypto_market_service`: `get_coins`, `get_coin`, `refresh_now`, `has_data`.
- **Preferences** (namespace `coins` in `crypto_user_preference`): `favorites`, `display_currency`, `rows_per_page`, `tab`, `sort_state`, `last_opened`.
- **Access control** — `crypto.coins.view` (all authenticated roles), `crypto.coins.favorite` (favorite toggle, settings, Coin Settings section).

### Extension System

5 active extension points:

- `ui.user_menu.items` (topbar user menu)
- `ui.topbar.actions` (topbar actions)
- `ui.sidebar.items` (sidebar navigation, with groups)
- `ui.dashboard.widgets` (dashboard widget grid)
- `ui.account_setting.sections` (account settings sidebar, with groups)

### Admin Panel (Gen 2 complete)

- 5 sections: Overview, Users, Forms, Access Grants, Roles.
- All CRUD-complete, lock/enable support, rank enforcement, per-button permission model.
- Overview stats (real-time counts, recent registrations) scoped by viewer's grants and rank.

### Infrastructure

- **Content scripts** — per-URL JS registration (`register_content_script`); `content-container` loads via `fetch + inline <script>` to avoid HTTP cache staleness.
- **Access model** — `form_access.level` (0 = Closed, ≥1 = Open); no `condition_of`.
- **Rank system** — `role.rank` enforces hierarchy.
- **Lock system** — `form.lock` / `role.lock` freeze grant mutations.
- **Presence** — in-memory registry, 90s TTL, single-worker safe.

## Conventions

- **Do not** add Lit, Vue, React, or any JS framework.
- **Do not** use Shadow DOM — Light DOM only, all CSS in `style.css`.
- **Do not** import directly between modules — everything goes
  through `context.services`.
- Custom events are namespaced `ramz:*`.
- Custom elements are namespaced `ramz-*`.

## Related documentation (outside `docs/`)

- `task-prompt.v4.0.md` — general rules for AI-assisted task execution.
- `db_scripts/*.sql` — schema and seed scripts (source of truth).
- `app_settings.json` — module load order, database config, FastAPI config.
- `Ramz-crypto-roadmap-*.md` — project roadmap and phase status (current: v2.0, Phase 80 complete).
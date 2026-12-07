/**
 * coin_detail.js — behavior for the coin detail preview partial
 * (TASK 79.11.1).
 *
 * Scope
 * -----
 *   • Fetch /crypto/coins/api/detail with {canonical} from the
 *     #coinDetailRoot data attribute.
 *   • Render the response (pre-formatted HTML strings from the
 *     backend) into the placeholder sections.
 *   • Favorite toggle (same pattern as coins_list.js, guarded by
 *     an idempotent window key).
 *
 * Why a separate file?
 *   content-container re-executes scripts registered in scripts-map
 *   for /crypto/coins/partials/detail. That means this file may run
 *   multiple times across navigations; guards on `window` keep the
 *   click listener unique.
 *
 * No dependencies on any framework or Ramz JS module. Pure vanilla.
 */
(function () {
  'use strict';

  const DETAIL_API       = '/crypto/coins/api/detail';
  const FAVORITE_API     = '/crypto/coins/api/favorite/toggle';
  const FAV_HANDLER_KEY  = '__cryptoCoinDetailFavHandler';
  const BACK_HANDLER_KEY = '__cryptoCoinDetailBackHandler';

  const root = document.getElementById('coinDetailRoot');
  if (!root) return;

  // TASK 79.12h2 — canonical may be empty (opened via sidebar
  // without an explicit coin). In that case boot() resolves it
  // from last-opened → first coin from the picker.
  let canonical = (root.getAttribute('data-canonical') || '').trim();

  const loadingEl  = document.getElementById('coinDetailLoading');
  const errorEl    = document.getElementById('coinDetailError');
  const contentEl  = document.getElementById('coinDetailContent');
  const iconEl     = document.getElementById('detailIcon');
  const favWrap    = document.getElementById('detailFavoriteWrap');
  const refGrid    = document.getElementById('detailReferenceGrid');
  const spreadEl   = document.getElementById('detailSpread');
  const providersEl = document.getElementById('detailProviders');
  const updatedEl  = document.getElementById('detailUpdatedAt');

  /* ---------------- Card title/subtitle (TASK 79.12i) ---------------- */
  /**
   * Sync the card's title and subtitle with the loaded coin.
   *
   * Without this, the card header shows the shell placeholder
   * (`title="Coin detail"`, `subtitle="Coin detail"`) even after
   * the coin resolves — producing "Coin detail / Coin detail".
   *
   * `ramz-card` exposes `title` and `subtitle` setters that
   * trigger a rebuild; the component's `_captured` references
   * keep `#coinDetailRoot` and friends attached, so DOM listeners
   * on the icon and favorite button survive the rebuild.
   */
  function setCardMeta(canonical, name) {
    try {
      const card = document.querySelector('ramz-card');
      if (!card) return;
      if (canonical) card.title = canonical;
      if (name)      card.subtitle = name;
    } catch (_) { /* ignore */ }
  }

  async function load() {
    if (loadingEl) loadingEl.style.display = 'block';
    if (errorEl)   errorEl.style.display = 'none';
    if (contentEl) contentEl.style.display = 'none';

    try {
      const r = await fetch(DETAIL_API, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type':     'application/json',
          'Accept':           'application/json',
          'X-Requested-With': 'XMLHttpRequest',
        },
        body: JSON.stringify({ canonical: canonical }),
      });
      const data = await r.json();

      if (!data || data.status !== 'success') {
        if (loadingEl) loadingEl.style.display = 'none';
        if (errorEl) {
          errorEl.textContent = (data && data.message)
            || 'Failed to load coin details.';
          errorEl.style.display = 'block';
        }
        return;
      }

      if (loadingEl) loadingEl.style.display = 'none';

      // TASK 79.12i — sync card title/subtitle with the actual
      // coin (data.canonical + data.name from _serialize_coin_detail).
      setCardMeta(data.canonical, data.name);

      if (iconEl) iconEl.innerHTML = data.icon_html || '';
      if (favWrap) favWrap.innerHTML = data.favorite_html || '';

      // --- Reference grid ---
      if (refGrid) {
        const quotes = Object.keys(data.reference_by_quote || {});
        if (quotes.length === 0) {
          refGrid.innerHTML =
            '<em style="color:var(--muted);">'
            + 'No reference prices available.</em>';
        } else {
          refGrid.innerHTML = quotes.map(function (q) {
            return (
              '<div style="padding:10px 12px;' +
              'background:var(--panel-2);border-radius:10px;' +
              'border:1px solid var(--border-soft);">' +
              '<div style="font-size:11px;color:var(--muted);' +
              'text-transform:uppercase;letter-spacing:0.4px;">' +
              q + '</div>' +
              '<div style="font-size:14px;font-weight:600;' +
              'margin-top:4px;font-variant-numeric:tabular-nums;">' +
              data.reference_by_quote[q] + '</div>' +
              '</div>'
            );
          }).join('');
        }
      }

      // --- Spread by Quote (legacy per-quote mean) ---
      if (spreadEl) {
        const quotes = Object.keys(data.spread_by_quote || {});
        if (quotes.length === 0) {
          spreadEl.innerHTML =
            '<em style="color:var(--muted);">No spread data.</em>';
        } else {
          spreadEl.innerHTML = quotes.map(function (q) {
            return (
              '<div style="display:inline-flex;align-items:center;' +
              'gap:6px;padding:6px 12px;border-radius:8px;' +
              'background:var(--panel-2);' +
              'border:1px solid var(--border-soft);">' +
              '<span style="font-size:11px;color:var(--muted);">' +
              q + ':</span>' +
              '<span style="font-size:13px;font-weight:600;">' +
              (data.spread_by_quote[q] || '—') + '</span>' +
              '</div>'
            );
          }).join('');
        }
      }

      // --- Pair Spreads (TASK 79.6-FIX-5) ---
      const aggregateEl = document.getElementById(
        'detailSpreadAggregate'
      );
      const pairsEl = document.getElementById('detailSpreadPairs');

      if (aggregateEl) {
        if (data.spread_aggregate_pct !== null
                && data.spread_aggregate_pct !== undefined) {
          aggregateEl.innerHTML =
            'Avg: ' + (data.spread_aggregate_html || '—');
          aggregateEl.style.display = 'inline-block';
        } else {
          aggregateEl.style.display = 'none';
        }
      }

      if (pairsEl) {
        const pairs = data.spread_pairs || [];
        if (pairs.length === 0) {
          pairsEl.innerHTML =
            '<div style="padding:14px;color:var(--muted);' +
            'font-size:12px;text-align:center;">' +
            'No pair spreads available (single provider, or ' +
            'quotes could not be converted).' +
            '</div>';
        } else {
          const headerHtml =
            '<div style="display:grid;' +
            'grid-template-columns:1fr 1fr 90px;' +
            'padding:8px 14px;' +
            'background:rgba(99,102,241,0.06);' +
            'border-bottom:1px solid var(--border-soft);' +
            'font-size:10px;text-transform:uppercase;' +
            'letter-spacing:0.5px;color:var(--muted);' +
            'font-weight:700;">' +
            '<div>Provider A</div>' +
            '<div>Provider B</div>' +
            '<div style="text-align:right;">Spread</div>' +
            '</div>';

          const rowsHtml = pairs.map(function (p) {
            const a = (p.provider_a || '')
              + ' (' + (p.quote_a || '') + ')';
            const b = (p.provider_b || '')
              + ' (' + (p.quote_b || '') + ')';
            return (
              '<div style="display:grid;' +
              'grid-template-columns:1fr 1fr 90px;' +
              'padding:10px 14px;' +
              'font-size:12.5px;' +
              'border-bottom:1px solid var(--border-soft);">' +
              '<div style="text-transform:capitalize;">'
                + a + '</div>' +
              '<div style="text-transform:capitalize;">'
                + b + '</div>' +
              '<div style="text-align:right;font-weight:600;' +
              'font-variant-numeric:tabular-nums;">' +
              (p.spread_html || '—') + '</div>' +
              '</div>'
            );
          }).join('');

          pairsEl.innerHTML = headerHtml + rowsHtml;
        }
      }

      // --- Providers ---
      if (providersEl) {
        const provNames = Object.keys(data.providers || {});
        if (provNames.length === 0) {
          providersEl.innerHTML =
            '<em style="color:var(--muted);">No provider data.</em>';
        } else {
          providersEl.innerHTML = provNames.map(function (p) {
            const rows = data.providers[p] || [];
            const rowsHtml = rows.map(function (r) {
              return (
                '<tr>' +
                '<td style="padding:8px 10px;font-size:12px;' +
                'color:var(--muted);border-bottom:1px solid var(--border-soft);">' +
                r.quote + '</td>' +
                '<td style="padding:8px 10px;font-size:12.5px;' +
                'text-align:right;font-variant-numeric:tabular-nums;' +
                'border-bottom:1px solid var(--border-soft);">' +
                (r.price_html || '—') + '</td>' +
                '<td style="padding:8px 10px;font-size:11px;' +
                'text-align:right;border-bottom:1px solid var(--border-soft);">' +
                (r.change_html || '—') + '</td>' +
                '<td style="padding:8px 10px;font-size:11px;' +
                'text-align:right;color:var(--muted);' +
                'border-bottom:1px solid var(--border-soft);">' +
                (r.volume_html || '—') + '</td>' +
                '</tr>'
              );
            }).join('');

            return (
              '<div style="background:var(--panel-2);' +
              'border:1px solid var(--border-soft);' +
              'border-radius:10px;overflow:hidden;">' +
              '<div style="padding:10px 14px;font-size:12.5px;' +
              'font-weight:600;text-transform:capitalize;' +
              'background:rgba(99,102,241,0.06);' +
              'border-bottom:1px solid var(--border-soft);">' +
              p + '</div>' +
              '<table style="width:100%;border-collapse:collapse;">' +
              '<thead>' +
              '<tr style="font-size:10px;text-transform:uppercase;' +
              'letter-spacing:0.5px;color:var(--muted);">' +
              '<th style="padding:6px 10px;text-align:left;">Quote</th>' +
              '<th style="padding:6px 10px;text-align:right;">Price</th>' +
              '<th style="padding:6px 10px;text-align:right;">24h</th>' +
              '<th style="padding:6px 10px;text-align:right;">Volume</th>' +
              '</tr>' +
              '</thead>' +
              '<tbody>' + rowsHtml + '</tbody>' +
              '</table>' +
              '</div>'
            );
          }).join('');
        }
      }

      if (updatedEl) {
        updatedEl.textContent = data.updated_at
          ? 'Updated: ' + data.updated_at
          : '';
      }

      if (contentEl) contentEl.style.display = 'block';

    } catch (err) {
      if (loadingEl) loadingEl.style.display = 'none';
      if (errorEl) {
        errorEl.textContent = 'Network error. Please try again.';
        errorEl.style.display = 'block';
      }
      if (window.console && console.error) {
        console.error('[coin_detail] load failed:', err);
      }
    }
  }

  // ---------------- Favorite toggle ----------------
  if (window[FAV_HANDLER_KEY]) {
    document.removeEventListener('click', window[FAV_HANDLER_KEY]);
  }
  window[FAV_HANDLER_KEY] = async function (e) {
    const btn = e.target && e.target.closest
      ? e.target.closest('.favorite-btn')
      : null;
    if (!btn) return;
    if (!document.body.contains(btn)) return;

    const canon = btn.getAttribute('data-canonical');
    if (!canon) return;
    if (btn.disabled) return;
    btn.disabled = true;

    const currentlyFavorited = btn.getAttribute('data-favorited') === '1';
    const action = currentlyFavorited ? 'remove' : 'add';

    try {
      const r = await fetch(FAVORITE_API, {
        method: 'POST',
        headers: {
          'Content-Type':     'application/json',
          'Accept':           'application/json',
          'X-Requested-With': 'XMLHttpRequest',
        },
        credentials: 'same-origin',
        body: JSON.stringify({ canonical: canon, action: action }),
      });
      const data = await r.json();
      if (data && data.status === 'success') {
        const isNowFavorited = !!data.favorited;
        btn.setAttribute('data-favorited', isNowFavorited ? '1' : '0');
        btn.textContent = isNowFavorited ? '★' : '☆';
        btn.classList.toggle('favorite-btn--active', isNowFavorited);
        btn.style.color = isNowFavorited ? '#fbbf24' : '#64748b';
        const title = isNowFavorited
          ? 'Remove from favorites'
          : 'Add to favorites';
        btn.title = title;
        btn.setAttribute('aria-label', title);
      } else {
        if (window.console && console.warn) {
          console.warn('[coin_detail] favorite toggle rejected:', data);
        }
      }
    } catch (err) {
      if (window.console && console.error) {
        console.error('[coin_detail] favorite toggle failed:', err);
      }
    } finally {
      btn.disabled = false;
    }
  };
  document.addEventListener('click', window[FAV_HANDLER_KEY]);

  /* ---------------- Back to Markets (TASK 79.12i) ---------------- */
  /**
   * Intercept "Back to Markets" so it becomes a partial load
   * (content-container + pushState through the layout's existing
   * `ramz:load-content` listener) instead of a full page navigation.
   *
   * Without this, `<a href="/panel?section=markets">` re-renders
   * panel_view on the server — full HTML roundtrip, all scripts
   * reloaded, transient state lost.
   *
   * The `ramz:load-content` event is the standard channel already
   * wired in `panel_layout.html` (TASK 79.10/79.12b/h2) — it
   * triggers content-container.load() AND pushState + active-
   * section highlight through the layout's listener.
   */
  if (window[BACK_HANDLER_KEY]) {
    document.removeEventListener('click', window[BACK_HANDLER_KEY]);
  }
  window[BACK_HANDLER_KEY] = function (e) {
    const a = e.target && e.target.closest
      ? e.target.closest('a[href*="section=markets"]')
      : null;
    if (!a) return;
    e.preventDefault();
    window.dispatchEvent(new CustomEvent('ramz:load-content', {
      detail: { url: '/crypto/coins/partials/list' }
    }));
  };
  document.addEventListener('click', window[BACK_HANDLER_KEY]);

  /* ---------------- Default-canonical resolve (TASK 79.12h2) ---------------- */
  async function resolveDefaultCanonical() {
    // 1. Try last-opened.
    try {
      const r = await fetch('/crypto/coins/api/last-opened', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type':     'application/json',
          'Accept':           'application/json',
          'X-Requested-With': 'XMLHttpRequest',
        },
        body: '{}',
      });
      const data = await r.json();
      if (data && data.status === 'success' && data.canonical) {
        return String(data.canonical).trim().toUpperCase();
      }
    } catch (_) { /* ignore */ }

    // 2. Fall back to the first coin from the picker (sorted by
    // canonical) — same ordering used by the sidebar picker.
    try {
      const r = await fetch('/crypto/coins/api/picker', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type':     'application/json',
          'Accept':           'application/json',
          'X-Requested-With': 'XMLHttpRequest',
        },
        body: '{}',
      });
      const data = await r.json();
      if (data && data.status === 'success'
              && Array.isArray(data.coins)
              && data.coins.length > 0) {
        return String(data.coins[0].canonical || '')
          .trim().toUpperCase();
      }
    } catch (_) { /* ignore */ }

    return '';
  }

  async function boot() {
    if (!canonical) {
      canonical = await resolveDefaultCanonical();
      if (!canonical) {
        if (loadingEl) loadingEl.style.display = 'none';
        if (errorEl) {
          errorEl.textContent =
            'No coins available. Please open the Markets page first.';
          errorEl.style.display = 'block';
        }
        return;
      }
      // Mirror the resolved canonical into the shell so subsequent
      // re-runs (e.g. after a resize) see it.
      try { root.setAttribute('data-canonical', canonical); } catch (_) {}

      // Reflect in the URL without adding a history entry — the
      // sidebar click already pushed `/panel?section=coin`, and we
      // want the back button to go to the previous section, not to
      // the same page without `canonical`.
      try {
        window.history.replaceState(
          { section: 'coin', canonical: canonical },
          '',
          '/panel?section=coin&canonical=' + encodeURIComponent(canonical)
        );
      } catch (_) { /* ignore */ }
    }

    await load();
  }

  boot();
})();

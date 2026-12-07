/**
 * coins_list.js — behavior for the coin list partial.
 *
 * Scope (post TASK 79.9.7)
 * ------------------------
 *   • Fetch /crypto/coins/api/list with {tab, sort} in body.
 *   • Render rows via <ramz-table>.setColumns() / setData().
 *   • Reflect server-side state on the tab bar.
 *   • Populate #coinsAverages from response.averages.
 *   • Persist tab/sort changes to /crypto/coins/api/settings/save.
 *   • Favorite toggle (inherited from TASK 79.5).
 *   • Sort dropdown on providers + reference headers.
 *
 * Why not use <ramz-table endpoint=...> auto-fetch?
 *   We need to send {tab, sort} in the POST body and read
 *   {tab, averages} from the response. The endpoint= mechanism
 *   sends an empty body and swallows the response, so we take
 *   over fetch control.
 *
 * Anti-duplication
 * ----------------
 * content-container re-injects this script on every partial load.
 * Guards below ensure exactly one listener per event type and one
 * state object survive reload. State (tab/sort) lives on window
 * so it persists across re-executions.
 */
(function () {
  'use strict';

  /* ---------------- Constants ---------------- */
  const LIST_ENDPOINT     = '/crypto/coins/api/list';
  const SAVE_ENDPOINT     = '/crypto/coins/api/settings/save';
  const FAVORITE_ENDPOINT = '/crypto/coins/api/favorite/toggle';

  const HANDLER_KEY_FAV     = '__cryptoCoinsFavoriteHandler';
  const HANDLER_KEY_TAB     = '__cryptoCoinsTabHandler';
  const HANDLER_KEY_SORT    = '__cryptoCoinsSortHandler';
  const HANDLER_KEY_DOC     = '__cryptoCoinsDocClickHandler';
  const HANDLER_KEY_REFRESH = '__cryptoCoinsRefreshHandler';
  const STATE_KEY           = '__cryptoCoinsState';

  const UP_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" ' +
    'style="width:10px;height:10px;"><path d="m6 15 6-6 6 6"/></svg>'
  );
  const DOWN_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" ' +
    'style="width:10px;height:10px;"><path d="m6 9 6 6 6-6"/></svg>'
  );

  /* ---------------- State (window-persisted) ---------------- */
  if (!window[STATE_KEY]) {
    window[STATE_KEY] = {
      tab:    '',
      sort:   {},
      loaded: false,
    };
  }
  const state = window[STATE_KEY];

  /* ---------------- DOM helpers ---------------- */
  const $id = (id) => document.getElementById(id);
  const getTable    = () => $id('coinsListTable');
  const getTabBar   = () => $id('coinsTabBar');
  const getAverages = () => $id('coinsAverages');

  /* ---------------- HTTP ---------------- */
  async function _post(url, body) {
    const r = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type':     'application/json',
        'Accept':           'application/json',
        'X-Requested-With': 'XMLHttpRequest',
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    let data = {};
    try { data = await r.json(); } catch (_) { /* empty body */ }
    return { ok: r.ok, status: r.status, data };
  }

  /* ---------------- Tab reflection ---------------- */
  function applyTab(tab) {
    const bar = getTabBar();
    if (!bar) return;
    bar.setAttribute('data-active-tab', tab || '');
    bar.querySelectorAll('.coins-tab').forEach(function (btn) {
      const isActive = btn.getAttribute('data-tab') === tab;
      btn.classList.toggle('is-active', isActive);
      btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
    });
  }

  /* ---------------- Averages ---------------- */
  function formatAvgChange(value) {
    if (value === null || value === undefined) return '';
    const v = Number(value);
    if (!isFinite(v)) return '';
    const cls   = v > 0 ? 'is-up' : (v < 0 ? 'is-down' : 'is-neutral');
    const svg   = v > 0 ? UP_SVG : (v < 0 ? DOWN_SVG : '');
    const text  = v === 0 ? '0.00%' : (Math.abs(v).toFixed(2) + '%');
    return '<span class="coins-averages-value ' + cls + '">' +
           svg + text + '</span>';
  }

  function renderAverages(avgs) {
    const el = getAverages();
    if (!el) return;
    const entries = Object.entries(avgs || {});
    if (entries.length === 0) {
      el.style.display = 'none';
      el.innerHTML = '';
      return;
    }
    el.style.display = 'flex';
    el.innerHTML = entries.map(function (pair) {
      const provider = pair[0];
      const value    = pair[1];
      const label    = provider.charAt(0).toUpperCase() + provider.slice(1);
      return (
        '<span class="coins-averages-item">' +
        '<span class="coins-averages-label">' + label + ' (24h avg):</span>' +
        formatAvgChange(value) +
        '</span>'
      );
    }).join('');
  }

  /* ---------------- Sort dropdown ---------------- */
  const SORT_OPTIONS_FULL = [
    { mode: 'default',     label: 'Default' },
    { mode: 'price_desc',  label: 'Highest price' },
    { mode: 'price_asc',   label: 'Lowest price' },
    { mode: 'change_desc', label: 'Biggest change' },
    { mode: 'change_asc',  label: 'Smallest change' },
  ];
  const SORT_OPTIONS_REF = [
    { mode: 'default',    label: 'Default' },
    { mode: 'price_desc', label: 'Highest price' },
    { mode: 'price_asc',  label: 'Lowest price' },
  ];

  let activeDropdown = null;

  function hideSortDropdown() {
    if (activeDropdown && activeDropdown.parentNode) {
      activeDropdown.parentNode.removeChild(activeDropdown);
    }
    activeDropdown = null;
  }

  function showSortDropdown(headerEl, sortKey) {
    hideSortDropdown();

    const rect = headerEl.getBoundingClientRect();
    const options = (sortKey === '_reference')
      ? SORT_OPTIONS_REF
      : SORT_OPTIONS_FULL;
    const currentMode = (state.sort && state.sort[sortKey]) || 'default';

    const dd = document.createElement('div');
    dd.className = 'coins-sort-dropdown';
    dd.style.top  = (rect.bottom + 4) + 'px';
    dd.style.left = rect.left + 'px';

    options.forEach(function (opt) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'coins-sort-option'
        + (opt.mode === currentMode ? ' is-current' : '');
      btn.setAttribute('data-mode', opt.mode);
      btn.textContent = opt.label + (opt.mode === currentMode ? ' ✓' : '');

      btn.addEventListener('click', async function (evt) {
        evt.stopPropagation();
        hideSortDropdown();
        // TASK 79.9.7-FIX-4 — single-column sort.
        // Selecting a header's mode replaces the entire sort
        // object so other headers revert to their default state.
        // The backend `_make_sort_key` still supports multi-column
        // sort in the request body; this is a UI decision, not a
        // backend constraint.
        if (opt.mode === 'default') {
          state.sort = {};
        } else {
          state.sort = { [sortKey]: opt.mode };
        }
        await persist();
        await fetchAndRender();
      });
      dd.appendChild(btn);
    });

    document.body.appendChild(dd);
    activeDropdown = dd;
  }

  /**
   * TASK 79.9.7-FIX-2 — event delegation.
   *
   * Previous implementation attached one listener per <th> returned
   * by `querySelectorAll(...)` at a single point in time. If any
   * operation after that point re-rendered thead (setData,
   * setLoading, etc. — each may call _renderBody internally), the
   * listeners were orphaned: new <th> elements replaced the old
   * ones in the DOM without inheriting any handlers. Clicking a
   * header produced no response and no error — the handler just
   * never fired.
   *
   * Delegation solves this: one listener on <table> survives any
   * thead.innerHTML change, because click events from <th> bubble
   * up to <table>. The `data-sort-delegated` attribute on the
   * table acts as an idempotency guard so we never attach twice.
   * Cursor style is delegated to a CSS rule in style.css so it
   * also survives re-renders without JS intervention.
   */
  function setupSortHeaders() {
    const table = getTable();
    if (!table) return;

    if (table.getAttribute('data-sort-delegated') === '1') return;
    table.setAttribute('data-sort-delegated', '1');

    table.addEventListener('click', function (evt) {
      const th = evt.target && evt.target.closest
        ? evt.target.closest('thead th[data-sortable="true"]')
        : null;
      if (!th || !table.contains(th)) return;

      const sortKey = th.getAttribute('data-sortkey') || '';
      if (!sortKey) return;

      evt.stopPropagation();
      if (activeDropdown) {
        hideSortDropdown();
        return;
      }
      showSortDropdown(th, sortKey);
    });
  }

  /* ---------------- Coin links (TASK 79.12f) ---------------- */
  /**
   * Intercept clicks on coin rows in the markets table so that
   * opening a coin detail becomes a partial load (content-container
   * + pushState) instead of a full page navigation.
   *
   * Without this, `<a class="coin-cell" href="?section=coin&...">`
   * triggers a browser navigation: the server re-renders
   * panel_view (full HTML roundtrip), losing scroll position,
   * reloading every script, and resetting transient UI state.
   *
   * Event delegation is on the <ramz-table> element itself, which
   * survives setData / setColumns (only thead/tbody children are
   * rebuilt). The `data-coin-links-delegated` guard prevents
   * duplicate bindings across fetches.
   */
  function setupCoinLinks() {
    const table = getTable();
    if (!table) return;
    if (table.getAttribute('data-coin-links-delegated') === '1') return;
    table.setAttribute('data-coin-links-delegated', '1');

    table.addEventListener('click', function (evt) {
      const a = evt.target && evt.target.closest
        ? evt.target.closest('a[href*="section=coin"]')
        : null;
      if (!a || !table.contains(a)) return;

      // Extract canonical from the resolved href. `a.href` returns
      // the absolute URL so query-string parsing works regardless
      // of the relative form used in the row HTML.
      let canonical = '';
      try {
        const url = new URL(a.href, window.location.origin);
        canonical = (url.searchParams.get('canonical') || '')
          .trim().toUpperCase();
      } catch (_) {
        return;
      }
      if (!canonical) return;

      evt.preventDefault();

      try {
        window.history.pushState(
          { section: 'coin', canonical: canonical },
          '',
          '/panel?section=coin&canonical=' + encodeURIComponent(canonical)
        );
      } catch (_) { /* ignore */ }

      const cc = document.querySelector('content-container');
      if (cc && typeof cc.load === 'function') {
        cc.load(
          '/crypto/coins/partials/detail?canonical='
          + encodeURIComponent(canonical)
        );
      }
    });
  }

  /* ---------------- Card subtitle (TASK 79.12c) ---------------- */
  function updateCardSubtitle(tab, total) {
    const card = document.getElementById('coinsListCard');
    if (!card) return;
    const n = (typeof total === 'number' && total >= 0) ? total : 0;
    let subtitle;
    if (tab === 'favorites') {
      subtitle = (n === 1)
        ? '1 coin you starred'
        : (n + ' coins you starred');
    } else {
      subtitle = (n === 1)
        ? '1 coin from all providers'
        : (n + ' coins from all providers');
    }
    try {
      card.subtitle = subtitle;
    } catch (_) { /* ignore */ }
  }

  /* ---------------- Fetch + render ---------------- */
  async function fetchAndRender() {
    const table = getTable();
    if (!table) return;
    if (typeof table.setColumns !== 'function' ||
        typeof table.setData !== 'function') {
      console.error('[coins_list] ramz-table API missing');
      return;
    }

    if (typeof table.setLoading === 'function') table.setLoading(true);

    const body = {};
    if (state.tab) body.tab = state.tab;
    if (Object.keys(state.sort).length > 0) body.sort = state.sort;

    try {
      const res = await _post(LIST_ENDPOINT, body);
      if (!res.ok || !res.data || res.data.status !== 'success') {
        console.warn('[coins_list] list fetch failed', res.status, res.data);
        table.setData([]);
        return;
      }

      state.tab    = res.data.tab || 'all';
      // TASK 79.9.7-FIX-3 — sync persisted sort back into local
      // state so the dropdown checkmark and header indicators
      // reflect what the server actually applied (may come from
      // a previous session's `coins/sort_state` preference).
      if (res.data.sort && typeof res.data.sort === 'object') {
        state.sort = res.data.sort;
      }
      state.loaded = true;

      if (Array.isArray(res.data.columns)) {
        table.setColumns(res.data.columns);
        // Headers rebuilt → rebind sort handlers after DOM update.
        await Promise.resolve();
        setupSortHeaders();
      }
      if (Array.isArray(res.data.rows)) {
        table.setData(res.data.rows);
      }
      setupCoinLinks();

      applyTab(state.tab);
      updateCardSubtitle(state.tab, res.data.total || 0);
      renderAverages(res.data.averages || {});
    } catch (err) {
      console.error('[coins_list] list fetch error', err);
      try { table.setData([]); } catch (_) {}
    } finally {
      if (typeof table.setLoading === 'function') table.setLoading(false);
    }
  }

  async function persist() {
    try {
      await _post(SAVE_ENDPOINT, {
        tab:        state.tab,
        sort_state: state.sort,
      });
    } catch (err) {
      console.warn('[coins_list] persist failed', err);
    }
  }

  /* ---------------- Tab handler ---------------- */
  if (window[HANDLER_KEY_TAB]) {
    document.removeEventListener('click', window[HANDLER_KEY_TAB]);
  }
  window[HANDLER_KEY_TAB] = async function (e) {
    const btn = e.target && e.target.closest
      ? e.target.closest('.coins-tab')
      : null;
    if (!btn) return;
    const bar = getTabBar();
    if (!bar || !bar.contains(btn)) return;
    if (btn.disabled) return;

    const targetTab = btn.getAttribute('data-tab');
    if (!targetTab || targetTab === state.tab) return;

    btn.disabled = true;
    state.tab = targetTab;
    await persist();
    await fetchAndRender();
    btn.disabled = false;
  };
  document.addEventListener('click', window[HANDLER_KEY_TAB]);

  /* ---------------- Refresh handler ---------------- */
  if (window[HANDLER_KEY_REFRESH]) {
    document.removeEventListener('click', window[HANDLER_KEY_REFRESH]);
  }
  window[HANDLER_KEY_REFRESH] = async function (e) {
    const btn = e.target && e.target.closest
      ? e.target.closest('#coinsRefreshBtn')
      : null;
    if (!btn) return;
    if (btn.disabled) return;
    btn.disabled = true;
    await fetchAndRender();
    btn.disabled = false;
  };
  document.addEventListener('click', window[HANDLER_KEY_REFRESH]);

  /* ---------------- Favorite toggle (from 79.5) ---------------- */
  if (window[HANDLER_KEY_FAV]) {
    document.removeEventListener('click', window[HANDLER_KEY_FAV]);
  }
  window[HANDLER_KEY_FAV] = async function (e) {
    const btn = e.target && e.target.closest
      ? e.target.closest('.favorite-btn')
      : null;
    if (!btn) return;
    if (!document.body.contains(btn)) return;

    const canonical = btn.getAttribute('data-canonical');
    if (!canonical) return;
    if (btn.disabled) return;
    btn.disabled = true;

    const currentlyFavorited = btn.getAttribute('data-favorited') === '1';
    const action = currentlyFavorited ? 'remove' : 'add';

    try {
      const r = await fetch(FAVORITE_ENDPOINT, {
        method: 'POST',
        headers: {
          'Content-Type':     'application/json',
          'Accept':           'application/json',
          'X-Requested-With': 'XMLHttpRequest',
        },
        credentials: 'same-origin',
        body: JSON.stringify({ canonical: canonical, action: action }),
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
          console.warn('[coins_list] favorite toggle rejected:', data);
        }
      }
    } catch (err) {
      if (window.console && console.error) {
        console.error('[coins_list] favorite toggle failed:', err);
      }
    } finally {
      btn.disabled = false;
    }
  };
  document.addEventListener('click', window[HANDLER_KEY_FAV]);

  /* ---------------- Outside-click closes dropdown ---------------- */
  if (window[HANDLER_KEY_DOC]) {
    document.removeEventListener('click', window[HANDLER_KEY_DOC]);
  }
  window[HANDLER_KEY_DOC] = function () {
    if (activeDropdown) hideSortDropdown();
  };
  document.addEventListener('click', window[HANDLER_KEY_DOC]);

  /* ---------------- Init ---------------- */
  async function boot() {
    // <ramz-table> custom element upgrades asynchronously. Poll
    // until setData exists (max ~500ms) before triggering the
    // first fetch.
    for (let i = 0; i < 20; i++) {
      const t = getTable();
      if (t && typeof t.setData === 'function') break;
      await new Promise(function (r) { setTimeout(r, 25); });
    }
    await fetchAndRender();
  }

  boot();
})();

/**
 * coin_picker.js — sidebar coin picker dropdown (TASK 79.12d2).
 *
 * Scope
 * -----
 *   • Capture-phase click on [data-picker="coins"] (the sidebar
 *     menu-item added in 79.12d1) → open/close a dropdown that
 *     lists every coin the user can open.
 *   • The list is fetched lazily on first open from
 *     /crypto/coins/api/picker (~30KB for ~300 coins) and cached
 *     in-memory for subsequent opens.
 *   • A search box filters by name / canonical (case-insensitive).
 *   • Selecting a coin navigates to
 *     /panel?section=coin&canonical=X via history.pushState +
 *     content-container.load().
 *
 * Why capture phase?
 *   The sidebar menu-item has href="#" and no `endpoint`, so
 *   menu-item.js's own click handler (bubble phase) would let the
 *   browser follow the href. Capturing first lets us preventDefault
 *   before the anchor gets the chance, and stopPropagation so the
 *   menu-item does not try to activate itself.
 *
 * Anti-duplication
 * ----------------
 * This script is registered for /crypto/coins/partials/list,
 * /crypto/coins/partials/fiat, /crypto/coins/partials/detail, and
 * /panel/dashboard — it may run several times across navigations.
 * The guard on `window[STATE_KEY]` ensures a single state object
 * and a single set of listeners.
 *
 * No dependencies on any framework or Ramz JS module. Pure vanilla.
 */
(function () {
  'use strict';

  const PICKER_API      = '/crypto/coins/api/picker';
  const STATE_KEY       = '__cryptoCoinPickerState';
  const HANDLER_KEY     = '__cryptoCoinPickerClickHandler';
  const DOC_HANDLER_KEY = '__cryptoCoinPickerDocClickHandler';
  const ESC_HANDLER_KEY = '__cryptoCoinPickerEscHandler';

  /* ---------------- State ---------------- */
  if (!window[STATE_KEY]) {
    window[STATE_KEY] = {
      isOpen:        false,
      isLoading:     false,
      loaded:        false,
      coins:         [],
      filtered:      [],
      triggerEl:     null,
      dropdownEl:    null,
      searchInputEl: null,
      listEl:        null,
    };
  }
  const state = window[STATE_KEY];

  /* ---------------- Helpers ---------------- */
  function _esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function _applyFilter(query) {
    const q = (query || '').trim().toUpperCase();
    if (!q) {
      state.filtered = state.coins.slice();
    } else {
      state.filtered = state.coins.filter(function (c) {
        const can  = (c.canonical || '').toUpperCase();
        const name = (c.name || '').toUpperCase();
        return can.indexOf(q) !== -1 || name.indexOf(q) !== -1;
      });
    }
  }

  function _renderList() {
    if (!state.listEl) return;

    if (state.isLoading) {
      state.listEl.innerHTML =
        '<div class="coin-picker-empty">Loading…</div>';
      return;
    }
    if (state.filtered.length === 0) {
      state.listEl.innerHTML =
        '<div class="coin-picker-empty">No coins match.</div>';
      return;
    }

    const items = state.filtered.map(function (c) {
      const iconHtml = c.icon_url
        ? '<img class="coin-picker-icon" src="'
            + _esc(c.icon_url)
            + '" alt="" loading="lazy" />'
        : '<span class="coin-picker-initials">'
            + _esc(c.initials || '?')
            + '</span>';
      return (
        '<button type="button" class="coin-picker-item" '
        + 'data-canonical="' + _esc(c.canonical) + '">'
        +   iconHtml
        +   '<span class="coin-picker-text">'
        +     '<span class="coin-picker-name">'
        +       _esc(c.name || c.canonical)
        +     '</span>'
        +     '<span class="coin-picker-canonical">'
        +       _esc(c.canonical)
        +     '</span>'
        +   '</span>'
        + '</button>'
      );
    });
    state.listEl.innerHTML = items.join('');
  }

  /* ---------------- Dropdown build ---------------- */
  /**
   * TASK 79.12g — position the dropdown relative to its trigger.
   *
   * Two placements are supported via `data-picker-placement`:
   *   • "right" (default, sidebar item) — to the right of trigger.
   *   • "below" — below the trigger, left-aligned (card icon).
   *
   * Both paths clamp horizontally to the viewport so the dropdown
   * never gets clipped off-screen. When the "right" placement has
   * no room, it flips to the left side of the trigger.
   */
  /**
   * TASK 79.12g-FIX — position the dropdown relative to its trigger.
   *
   * Custom elements such as <ramz-menu-item> use `display: contents`,
   * which means `getBoundingClientRect()` on the outer element
   * returns a zero-size rect. In that case we walk to the first
   * visible descendant (typically `<a class="nav-item">` built by
   * menu-item.js) and anchor the dropdown to it instead.
   *
   * Two placements are supported via `data-picker-placement`:
   *   • "right" (default, sidebar item) — to the right of trigger.
   *   • "below" — below the trigger, left-aligned (card icon).
   *
   * Both paths clamp horizontally to the viewport so the dropdown
   * never gets clipped off-screen. When "right" has no room, it
   * flips to the left side of the trigger.
   */
  function _positionDropdown(triggerEl) {
    if (!triggerEl || !state.dropdownEl) return;
    const dd = state.dropdownEl;
    const ddWidth = 320;   // matches .coin-picker-dropdown width in CSS
    const margin = 8;

    // Resolve a rect-bearing element. `display: contents` on the
    // trigger makes its own rect degenerate; fall back to the first
    // visible descendant so the anchor matches what the user sees.
    let anchorEl = triggerEl;
    let rect = triggerEl.getBoundingClientRect();
    if ((rect.width === 0 && rect.height === 0) || !rect.right) {
      const inner = triggerEl.querySelector(
        '.nav-item, a, button, [class*="-item"]'
      );
      if (inner) {
        const innerRect = inner.getBoundingClientRect();
        if (innerRect.width > 0 || innerRect.height > 0) {
          anchorEl = inner;
          rect = innerRect;
        }
      }
    }

    const placement =
      triggerEl.getAttribute('data-picker-placement') || 'right';

    if (placement === 'below') {
      let top  = rect.bottom + margin;
      let left = rect.left;
      if (left + ddWidth > window.innerWidth - margin) {
        left = Math.max(margin, window.innerWidth - ddWidth - margin);
      }
      dd.style.top  = top + 'px';
      dd.style.left = left + 'px';
      return;
    }

    // Default: 'right' (sidebar item)
    let top  = Math.max(margin, rect.top);
    let left = rect.right + margin;
    if (left + ddWidth > window.innerWidth - margin) {
      // No room on the right — flip to the left of the trigger.
      left = Math.max(margin, rect.left - ddWidth - margin);
    }
    dd.style.top  = top + 'px';
    dd.style.left = left + 'px';
  }

  function _ensureDropdown() {
    if (state.dropdownEl) return;

    const dd = document.createElement('div');
    dd.className = 'coin-picker-dropdown';
    dd.setAttribute('role', 'dialog');
    dd.setAttribute('aria-label', 'Pick a coin');

    const search = document.createElement('input');
    search.type = 'text';
    search.className = 'coin-picker-search';
    search.placeholder = 'Search name or symbol…';
    search.autocomplete = 'off';
    search.spellcheck = false;
    search.addEventListener('input', function () {
      _applyFilter(search.value);
      _renderList();
    });
    search.addEventListener('keydown', function (evt) {
      if (evt.key === 'Escape') {
        evt.stopPropagation();
        close();
        return;
      }
      if (evt.key === 'Enter') {
        // Enter on the search box selects the first filtered item.
        const first = state.filtered[0];
        if (first) {
          evt.preventDefault();
          _navigateTo(first.canonical);
        }
      }
    });

    const list = document.createElement('div');
    list.className = 'coin-picker-list';

    list.addEventListener('click', function (evt) {
      const btn = evt.target.closest('.coin-picker-item');
      if (!btn) return;
      const canonical = btn.getAttribute('data-canonical');
      if (canonical) _navigateTo(canonical);
    });

    dd.appendChild(search);
    dd.appendChild(list);
    document.body.appendChild(dd);

    state.dropdownEl    = dd;
    state.searchInputEl = search;
    state.listEl        = list;
  }

  /* ---------------- Fetch ---------------- */
  async function _fetchCoins() {
    if (state.loaded) return;
    state.isLoading = true;
    _renderList();
    try {
      const r = await fetch(PICKER_API, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type':     'application/json',
          'Accept':           'application/json',
          'X-Requested-With': 'XMLHttpRequest',
        },
        body: JSON.stringify({}),
      });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const data = await r.json();
      if (data && data.status === 'success' && Array.isArray(data.coins)) {
        state.coins    = data.coins;
        state.loaded   = true;
        _applyFilter(state.searchInputEl ? state.searchInputEl.value : '');
      }
    } catch (err) {
      if (window.console && console.error) {
        console.error('[coin_picker] fetch failed:', err);
      }
    } finally {
      state.isLoading = false;
      _renderList();
    }
  }

  /* ---------------- Open / Close ---------------- */
  function open(triggerEl) {
    if (state.isOpen) return;
    _ensureDropdown();
    state.triggerEl = triggerEl;
    _positionDropdown(triggerEl);
    state.dropdownEl.style.display = 'block';
    state.isOpen = true;

    if (state.searchInputEl) {
      state.searchInputEl.value = '';
      try { state.searchInputEl.focus(); } catch (_) {}
    }
    _applyFilter('');
    _renderList();
    _fetchCoins();
  }

  function close() {
    if (!state.isOpen) return;
    if (state.dropdownEl) state.dropdownEl.style.display = 'none';
    state.isOpen = false;
    state.triggerEl = null;
  }

  function toggle(triggerEl) {
    if (state.isOpen) close();
    else open(triggerEl);
  }

  /* ---------------- Navigation ---------------- */
  function _navigateTo(canonical) {
    if (!canonical) return;
    const url =
      '/panel?section=coin&canonical=' + encodeURIComponent(canonical);
    try {
      window.history.pushState(
        { section: 'coin', canonical: canonical }, '', url
      );
    } catch (_) { /* ignore */ }

    close();

    const cc = document.querySelector('content-container');
    if (cc && typeof cc.load === 'function') {
      cc.load(
        '/crypto/coins/partials/detail?canonical='
        + encodeURIComponent(canonical)
      );
    }
  }

  /* ---------------- Event wiring ---------------- */
  if (window[HANDLER_KEY]) {
    document.removeEventListener('click', window[HANDLER_KEY], true);
  }
  window[HANDLER_KEY] = function (e) {
    const trigger = e.target && e.target.closest
      ? e.target.closest('[data-picker="coins"]')
      : null;
    if (!trigger) return;
    // Capture-phase: prevent the anchor default and stop menu-item.js
    // from activating itself. Then toggle the dropdown.
    e.preventDefault();
    e.stopPropagation();
    toggle(trigger);
  };
  document.addEventListener('click', window[HANDLER_KEY], true);

  if (window[DOC_HANDLER_KEY]) {
    document.removeEventListener('click', window[DOC_HANDLER_KEY], false);
  }
  window[DOC_HANDLER_KEY] = function (e) {
    if (!state.isOpen) return;
    if (state.dropdownEl && state.dropdownEl.contains(e.target)) return;
    if (state.triggerEl && state.triggerEl.contains(e.target)) return;
    close();
  };
  document.addEventListener('click', window[DOC_HANDLER_KEY], false);

  if (window[ESC_HANDLER_KEY]) {
    document.removeEventListener('keydown', window[ESC_HANDLER_KEY]);
  }
  window[ESC_HANDLER_KEY] = function (e) {
    if (e.key === 'Escape' && state.isOpen) {
      close();
    }
  };
  document.addEventListener('keydown', window[ESC_HANDLER_KEY]);

  window.addEventListener('resize', function () {
    if (state.isOpen && state.triggerEl) {
      _positionDropdown(state.triggerEl);
    }
  });
})();
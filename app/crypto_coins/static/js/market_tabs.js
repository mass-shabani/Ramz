/**
 * market_tabs.js — handler for the Cryptocurrency / Fiat Currency
 * market tab bar (TASK 79.12b).
 *
 * Why separate from coins_list.js?
 *   The market bar appears on BOTH crypto and fiat partials.
 *   coins_list.js is only registered for /crypto/coins/partials/list;
 *   putting market-tab logic there would leave fiat_list.html without
 *   a working market bar. This file is registered for both URLs so
 *   switching works symmetrically in both directions.
 *
 * What it does on click:
 *   1. pushState the new ?section=markets&market=X URL (direct link
 *      + back/forward work).
 *   2. Reflect the active market in the bar immediately (optimistic).
 *   3. Ask content-container to load the corresponding partial;
 *      its script registration re-executes the right initializers.
 *
 * Anti-duplication: content-container re-injects this script on
 * every partial load; guards on `window` keep the click listener
 * unique.
 *
 * No dependencies on any framework or Ramz JS module. Pure vanilla.
 */
(function () {
  'use strict';

  const HANDLER_KEY = '__cryptoCoinsMarketTabsHandler';
  const MARKET_ENDPOINTS = {
    crypto: '/crypto/coins/partials/list',
    fiat:   '/crypto/coins/partials/fiat',
  };

  function getMarketBar() {
    return document.getElementById('coinsMarketBar');
  }

  function applyMarket(market) {
    const bar = getMarketBar();
    if (!bar) return;
    bar.setAttribute('data-active-market', market);
    bar.querySelectorAll('.coins-tab[data-market]').forEach(function (btn) {
      const isActive = btn.getAttribute('data-market') === market;
      btn.classList.toggle('is-active', isActive);
      btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
    });
  }

  function urlForMarket(market) {
    return (market === 'fiat')
      ? '/panel?section=markets&market=fiat'
      : '/panel?section=markets';
  }

  if (window[HANDLER_KEY]) {
    document.removeEventListener('click', window[HANDLER_KEY]);
  }
  window[HANDLER_KEY] = async function (e) {
    const btn = e.target && e.target.closest
      ? e.target.closest('.coins-tab[data-market]')
      : null;
    if (!btn) return;
    const bar = getMarketBar();
    if (!bar || !bar.contains(btn)) return;
    if (btn.disabled) return;

    const targetMarket = btn.getAttribute('data-market');
    if (!targetMarket) return;
    if (targetMarket === bar.getAttribute('data-active-market')) return;

    const endpoint = MARKET_ENDPOINTS[targetMarket];
    if (!endpoint) return;

    try {
      window.history.pushState(
        { section: 'markets', market: targetMarket },
        '',
        urlForMarket(targetMarket)
      );
    } catch (_) { /* ignore */ }

    applyMarket(targetMarket);

    const cc = document.querySelector('content-container');
    if (cc && typeof cc.load === 'function') {
      await cc.load(endpoint);
    }
  };
  document.addEventListener('click', window[HANDLER_KEY]);

  // Initial state from the URL.
  (function init() {
    try {
      const params = new URLSearchParams(window.location.search);
      const m = (params.get('market') || 'crypto').trim().toLowerCase();
      applyMarket(m === 'fiat' ? 'fiat' : 'crypto');
    } catch (_) {
      applyMarket('crypto');
    }
  })();
})();
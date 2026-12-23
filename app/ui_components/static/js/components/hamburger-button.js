import { defineComponent } from '../_base.js';

/**
 * <ramz-hamburger-btn>
 *
 * Opens the sidebar's mobile drawer. Locates the closest <ramz-sidebar>
 * in the document and calls its public open() method.
 *
 * Only displayed on small screens (handled by CSS via the .hamburger-btn
 * selector and the media query in style.css).
 */
class RamzHamburgerBtn extends HTMLElement {
  connectedCallback() {
    this._render();
    this.addEventListener('click', this._onClick);
  }

  disconnectedCallback() {
    this.removeEventListener('click', this._onClick);
  }

  _onClick = (e) => {
    const btn = e.target.closest('.hamburger-btn');
    if (!btn || !this.contains(btn)) return;

    const sidebar = document.querySelector('ramz-sidebar');
    if (sidebar && typeof sidebar.open === 'function') {
      sidebar.open();
    }
  };

  _render() {
    this.innerHTML = `
      <button class="hamburger-btn" type="button" aria-label="Open menu">
        ${(window.__ramz && window.__ramz.icons && window.__ramz.icons['icon.menu']) || ''}
      </button>
    `;
  }
}

defineComponent('ramz-hamburger-btn', RamzHamburgerBtn);
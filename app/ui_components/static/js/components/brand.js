import { defineComponent, attr } from '../_base.js';

/**
 * <ramz-brand>
 *
 * Attributes:
 *   • name      — brand name (default: "Nebula")
 *   • subtitle  — brand subtitle (default: "Admin Suite")
 *
 * Renders the standard brand block used in the sidebar and login card.
 * The logo SVG is embedded as a string and rendered once at connect time.
 */
class RamzBrand extends HTMLElement {
  static get observedAttributes() {
    return ['name', 'subtitle'];
  }

  connectedCallback() {
    this._render();
  }

  attributeChangedCallback(name, oldVal, newVal) {
    if (oldVal !== newVal && this.isConnected) {
      this._render();
    }
  }

  _render() {
    const name     = attr(this, 'name', 'Nebula');
    const subtitle = attr(this, 'subtitle', 'Admin Suite');

    this.innerHTML = `
      <div class="brand">
        <div class="brand-logo">
          ${(window.__ramz && window.__ramz.icons && window.__ramz.icons['icon.box']) || ''}
        </div>
        <div class="brand-text">
          <span class="brand-name">${name}</span>
          <span class="brand-sub">${subtitle}</span>
        </div>
      </div>
    `;
  }
}

defineComponent('ramz-brand', RamzBrand);
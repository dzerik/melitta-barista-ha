/**
 * `<melitta-system>` — single top-level tab containing all
 * machine-side / system-level subviews: Status, Settings,
 * Diagnostics, Machine recipes (the existing DirectKey editor —
 * still "coming soon", but moved out of the top nav).
 *
 * Renders an inner tab strip and forwards .hass / .entryId / .lang
 * (plus the shell's .contract and .serverStrings, UI Contract §6.1/§6.3)
 * to the matching child component.
 */

import { LitElement, html, css } from "../lit-base.js";
import { sharedStyles } from "../design-tokens.js";
import { t } from "../i18n/index.js";

const SUBTABS = ["status", "maintenance", "settings", "diagnostics", "recipes"];

class MelittaSystem extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      entryId: { type: String },
      lang: { type: String },
      contract: { attribute: false },
      serverStrings: { attribute: false },
      _sub: { state: true },
    };
  }

  constructor() {
    super();
    this.contract = null;
    this.serverStrings = null;
    this._sub = SUBTABS[0];
  }

  _t(key, params) { return t(key, this.lang || "en", params); }

  get _display() {
    return this.hass?.user?.is_admin && this.contract?.capabilities?.flying_picture;
  }

  get _active() {
    return this._sub === "picture" && !this._display ? "status" : this._sub;
  }

  _renderSubtabs() {
    const tabs = this._display ? [...SUBTABS, "picture"] : SUBTABS;
    return html`
      <nav class="subtabs">
        ${tabs.map((id) => html`
          <button
            class=${this._active === id ? "active" : ""}
            @click=${() => { this._sub = id; }}
          >${this._t(`system.subtabs.${id}`)}</button>
        `)}
      </nav>
    `;
  }

  _renderActive() {
    const props = { hass: this.hass, entryId: this.entryId, lang: this.lang };
    switch (this._active) {
      case "picture":
        return html`<melitta-picture .hass=${props.hass} .entryId=${props.entryId}
          .lang=${props.lang} .display=${this._display}></melitta-picture>`;
      case "status":
        return html`<melitta-status .hass=${props.hass} .entryId=${props.entryId} .lang=${props.lang} .serverStrings=${this.serverStrings}></melitta-status>`;
      case "maintenance":
        return html`<melitta-maintenance .hass=${props.hass} .entryId=${props.entryId} .lang=${props.lang} .contract=${this.contract} .serverStrings=${this.serverStrings}></melitta-maintenance>`;
      case "settings":
        return html`<melitta-settings .hass=${props.hass} .entryId=${props.entryId} .lang=${props.lang}></melitta-settings>`;
      case "diagnostics":
        return html`<melitta-diagnostics .hass=${props.hass} .entryId=${props.entryId} .lang=${props.lang}></melitta-diagnostics>`;
      case "recipes":
        return html`<melitta-recipes .hass=${props.hass} .entryId=${props.entryId} .lang=${props.lang} .contract=${this.contract} .serverStrings=${this.serverStrings}></melitta-recipes>`;
      default:
        return "";
    }
  }

  render() {
    return html`
      ${this._renderSubtabs()}
      <div class="content">${this._renderActive()}</div>
    `;
  }

  static get styles() {
    return [
      sharedStyles,
      css`
        :host { display: block; }
        nav.subtabs {
          display: flex;
          flex-wrap: wrap;
          gap: var(--mb-space-xs);
          margin-bottom: var(--mb-space-lg);
          border-bottom: 1px solid var(--divider-color);
        }
        nav.subtabs button {
          background: transparent;
          border: 1px solid transparent;
          border-bottom: none;
          border-radius: var(--mb-radius-sm) var(--mb-radius-sm) 0 0;
          padding: var(--mb-space-sm) var(--mb-space-md);
          color: var(--secondary-text-color);
          cursor: pointer;
          font-size: var(--mb-font-size-md);
        }
        nav.subtabs button:hover { background: var(--secondary-background-color); }
        nav.subtabs button.active {
          color: var(--primary-color);
          border-color: var(--divider-color);
          border-bottom-color: var(--card-background-color);
          background: var(--card-background-color);
          margin-bottom: -1px;
        }
      `,
    ];
  }
}

if (!customElements.get("melitta-system")) customElements.define("melitta-system", MelittaSystem);

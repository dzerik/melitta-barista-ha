/**
 * Status / Health tab.
 *
 * Renders an at-a-glance card of the machine: BLE connection (with the
 * Melitta-style white/blue/red analogue), current process / manipulation
 * prompt, firmware, model, family, capabilities, total cup counter and
 * per-recipe counters, plus the time of the last successful HU handshake.
 *
 * Polls `melitta_barista/status` every 5 seconds so brews show up live.
 *
 * Process/manipulation tokens render via server-served strings
 * (`status.process.*` / `status.manipulation.*`, UI Contract §6.3) with a
 * humanized-token fallback — never the raw UPPER_SNAKE token. Since 0.94
 * the server also serves one-sentence state descriptions
 * (`status.process.<TOKEN>.description`, `status.sub_process.<TOKEN>.description`,
 * §6.3.7); they render under the label when present and are simply absent
 * otherwise — a missing description means "show the label alone".
 */

import { LitElement, html, css } from "../lit-base.js";
import { t } from "../i18n/index.js";
import { labelFor, serverString } from "../i18n/server-strings.js";

const POLL_INTERVAL_MS = 5000;

class MelittaStatus extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      entryId: { type: String },
      lang: { type: String },
      serverStrings: { attribute: false },
      _data: { type: Object },
      _error: { type: String },
      _loading: { type: Boolean },
    };
  }

  constructor() {
    super();
    this.serverStrings = null;
    this._data = null;
    this._error = "";
    this._loading = false;
    this._timer = null;
  }

  _t(key, params) {
    return t(key, this.lang || "en", params);
  }

  connectedCallback() {
    super.connectedCallback();
    this._load();
    this._timer = setInterval(() => this._load(), POLL_INTERVAL_MS);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    if (this._timer) {
      clearInterval(this._timer);
      this._timer = null;
    }
  }

  updated(changedProps) {
    if (changedProps.has("entryId") && this.entryId) {
      this._load();
    }
  }

  async _load() {
    if (!this.hass || !this.entryId) return;
    const entryId = this.entryId;
    if (this._pendingEntry === entryId) return;
    this._pendingEntry = entryId;
    const request = this._request = Symbol();
    this._loading = true;
    try {
      const data = await this.hass.callWS({
        type: "melitta_barista/status",
        entry_id: entryId,
      });
      if (request !== this._request || entryId !== this.entryId) return;
      this._dataEntry = entryId;
      this._data = data;
      this._error = "";
    } catch (e) {
      if (request === this._request && entryId === this.entryId) this._error = e.message || String(e);
    } finally {
      if (request === this._request) {
        this._loading = false;
        this._pendingEntry = null;
      }
    }
  }

  /**
   * Map the live state to a coloured pill that matches the BLE icon on the
   * machine (white = idle, blue = connected & responding, red = handshake
   * stalled). The names map to the `--status-{kind}-bg` CSS variables below.
   */
  _connectionColor() {
    if (!this._data || !this._data.available) return "white";
    if (!this._data.connected) return "white";
    if (!this._data.status || !this._data.status.process) return "red";
    return "blue";
  }

  _formatTimestamp(epochSeconds) {
    if (!epochSeconds) return this._t("common.never");
    const date = new Date(epochSeconds * 1000);
    return date.toLocaleString(this.lang || undefined);
  }

  _renderRow(label, value) {
    return html`
      <div class="row">
        <span class="label">${label}:</span>
        <span class="value">${value ?? this._t("common.unknown")}</span>
      </div>
    `;
  }

  /**
   * Display label for a status-domain token (UI Contract §6.3.5): server
   * string `status.<kind>.<TOKEN>` first, then a humanized token — never
   * the raw UPPER_SNAKE token.
   */
  _statusToken(kind, token) {
    return labelFor(`status.${kind}.${token}`, null, token);
  }

  /**
   * One-sentence description of a status token (§6.3.7), or null.
   *
   * Server-only by design: the panel bundles carry no descriptions, and a
   * missing `.description` key means "show the label alone", never an
   * error — so there is nothing to fall back to and nothing to humanize.
   */
  _statusDescription(kind, token) {
    return serverString(`status.${kind}.${token}.description`);
  }

  /** The served description of a token as its own line, or nothing. */
  _renderDescription(kind, token) {
    const description = this._statusDescription(kind, token);
    return description
      ? html`<span class="token-desc">${description}</span>`
      : "";
  }

  _renderStatusBlock() {
    const status = this._data?.status;
    if (!status) {
      return html`<div class="hint">${this._t("status.no_status")}</div>`;
    }
    const subProcess =
      status.sub_process && status.sub_process !== "NONE"
        ? status.sub_process
        : null;
    return html`
      ${this._renderRow(
        this._t("status.process"),
        status.process
          ? html`${(status.process_label_key && serverString(status.process_label_key)) ||
                this._statusToken("process", status.process)}
              ${this._renderDescription("process", status.process)}
              ${subProcess
                ? html`<span class="token-sub">
                    ${this._statusToken("sub_process", subProcess)}
                    ${this._renderDescription("sub_process", subProcess)}
                  </span>`
                : ""}`
          : status.process,
      )}
      ${status.manipulation && status.manipulation !== "NONE"
        ? this._renderRow(
            this._t("status.manipulation"),
            this._statusToken("manipulation", status.manipulation),
          )
        : status.bean_notices?.length
          ? this._renderRow(
              this._t("status.manipulation"),
              status.bean_notices.map(token => this._statusToken("info_message", token)).join(" · "),
            )
        : ""}
    `;
  }

  _renderCupCounters() {
    const counters = this._data?.cup_counters || {};
    const entries = Object.entries(counters).filter(([, v]) => v > 0);
    if (entries.length === 0) {
      return html`<div class="hint">${this._t("common.empty")}</div>`;
    }
    entries.sort((a, b) => b[1] - a[1]);
    return html`
      <table class="counters">
        <tbody>
          ${entries.map(([recipe, count]) => html`
            <tr>
              <td>${recipe}</td>
              <td class="num">${count}</td>
            </tr>
          `)}
        </tbody>
      </table>
    `;
  }

  _renderReading(entity, formatter, numbers) {
    const attrs = entity.attributes;
    const label = attrs.friendly_name || entity.entity_id;
    const stamp = Math.max(Date.parse(attrs.last_read) || 0, Date.parse(attrs.last_write) || 0);
    const value = this.hass.formatEntityState?.(entity) ??
      [entity.state, attrs.unit_of_measurement].filter(Boolean).join(" ");
    const cups = attrs.reading_section === "cups";
    const counters = cups ? Object.entries(attrs).filter(([, n]) => typeof n === "number" && Number.isFinite(n))
      .sort((a, b) => b[1] - a[1]) : [];
    return html`
      <div class="reading ${cups ? "total" : ""}" ?data-warning=${!!attrs.care_action_due}>
        <dt>${attrs.care_action_due ? html`<ha-icon icon="mdi:alert-circle-outline" aria-hidden="true"></ha-icon>` : ""}${attrs.recipe_name ? `${label} · ${attrs.recipe_name}` : label}</dt>
        <dd>${value}
          ${stamp ? html`<time datetime=${new Date(stamp).toISOString()}>${formatter.format(stamp)}</time>` : ""}
        </dd>
      </div>
      ${counters.map(([name, count]) => html`<div class="reading counter">
        <dt>${name}</dt><dd>${numbers.format(count)}</dd>
      </div>`)}
    `;
  }

  _renderReadings(offline) {
    if (!this.entryId) return "";
    const lang = this.lang || undefined;
    const readings = Object.values(this.hass.states || {}).filter(({state, attributes: a}) =>
      a.reading_entry_id === this.entryId && (a.last_read || a.last_write) &&
      state !== "unknown" && state !== "unavailable");
    if (!readings.length) return "";
    readings.sort((a, b) => (a.attributes.friendly_name || a.entity_id)
      .localeCompare(b.attributes.friendly_name || b.entity_id, lang, { numeric: true }));
    const formatter = new Intl.DateTimeFormat(lang, {
      dateStyle: "short", timeStyle: "short", timeZone: this.hass.config?.time_zone,
    });
    const numbers = new Intl.NumberFormat(lang);
    const sections = [
      { key: "stats", title: this._t("status.statistics"), icon: "mdi:chart-bar", open: offline },
      { key: "care", title: this._t("system.subtabs.maintenance"), icon: "mdi:water-sync", open: offline },
      { key: "mycoffee", title: "MyCoffee", icon: "mdi:coffee-outline" },
      { key: "settings", title: this._t("settings.title"), icon: "mdi:tune-variant" },
      { key: "identity", title: this._t("status.dis"), icon: "mdi:information-outline" },
    ];
    const grouped = new Map(sections.map(s => [s.key, []]));
    for (const entity of readings) {
      const key = entity.attributes.reading_section;
      if (key === "cups") {
        if (offline || this._data?.total_cups == null) grouped.get("stats").unshift(entity);
      } else {
        const group = grouped.get(key);
        if (group) group.push(entity);
      }
    }
    return html`<div class="readings">
      ${sections.map(({key, title, icon, open}) => {
        const rows = grouped.get(key);
        if (!rows.length) return "";
        return html`<details class="reading-group" data-section=${key} ?open=${open}>
          <summary><ha-icon class="group-icon" .icon=${icon} aria-hidden="true"></ha-icon>
            <span>${title}</span><span class="chevron" aria-hidden="true"></span>
          </summary>
          <dl>${rows.map(entity => this._renderReading(entity, formatter, numbers))}</dl>
        </details>`;
      })}
    </div>`;
  }

  _renderOffline(data) {
    const model = data.model || data.capabilities?.model_name;
    return html`
      <section class="card">
        <header class="card-head"><h2>${this._t("status.title")}</h2>
          <span class="pill white">${this._t("status.disconnected")}</span></header>
        ${this._renderRow(this._t("status.ble_state"), data.address)}
        ${model ? this._renderRow(this._t("status.model"), model) : ""}
        ${data.last_handshake_at ? this._renderRow(this._t("diag.handshake"), this._formatTimestamp(data.last_handshake_at)) : ""}
        ${this._renderReadings(true)}
      </section>
    `;
  }

  render() {
    if (this._error) {
      return html`<div class="error">${this._t("common.error")}: ${this._error}</div>`;
    }
    if (this._dataEntry !== this.entryId || (!this._data && this._loading)) {
      return html`<div class="hint">${this._t("common.loading")}</div>`;
    }
    if (!this._data || !this._data.available) {
      return html`<div class="hint">${this._t("common.unknown")}</div>`;
    }

    const data = this._data;
    const colorKind = this._connectionColor();
    if (!data.connected) return this._renderOffline(data);

    return html`
      <section class="card">
        <header class="card-head">
          <h2>${this._t("status.title")}</h2>
          <span class="pill ${colorKind}">
            ${data.connected ? this._t("status.connected") : this._t("status.disconnected")}
          </span>
        </header>

        <div class="grid">
          ${this._renderRow(this._t("status.ble_state"), data.address)}
          ${this._renderRow(this._t("status.firmware"), data.firmware)}
          ${this._renderRow(this._t("status.model"),
            data.model || data.capabilities?.model_name)}
          ${this._renderRow(this._t("status.family"), data.capabilities?.family_key)}
          ${this._renderRow(this._t("status.slots"), data.capabilities?.my_coffee_slots)}
          ${this._renderRow(this._t("status.machine_type"), data.machine_type)}
          ${this._renderRow(this._t("status.profile_active"), data.active_profile)}
          ${this._renderRow(this._t("status.selected_recipe"),
            data.selected_recipe ?? this._t("common.unknown"))}
          ${this._renderRow(this._t("diag.handshake"),
            this._formatTimestamp(data.last_handshake_at))}
          ${data.total_cups != null ? this._renderRow(this._t("status.cup_total"), data.total_cups) : ""}
        </div>

        <melitta-maintenance notices-only .hass=${this.hass} .entryId=${this.entryId} .lang=${this.lang} .serverStrings=${this.serverStrings}></melitta-maintenance>
        <h3>${this._t("status.machine_state")}</h3>
        <div class="grid">${this._renderStatusBlock()}</div>

        ${data.dis ? html`
          <h3>${this._t("status.dis")}</h3>
          <div class="grid">
            ${Object.entries(data.dis).map(([k, v]) => this._renderRow(k, v))}
          </div>
        ` : ""}

        ${data.total_cups != null || Object.keys(data.cup_counters || {}).length ? html`
          <h3>${this._t("status.cup_by_recipe")}</h3>
          ${this._renderCupCounters()}` : ""}
        ${this._renderReadings(false)}
      </section>
    `;
  }

  static get styles() {
    return css`
      .card {
        background: var(--card-background-color);
        border-radius: 8px;
        padding: 16px 20px;
        box-shadow: var(--ha-card-box-shadow);
      }
      .card-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 16px;
      }
      h2 { margin: 0; font-size: 18px; }
      h3 {
        margin: 20px 0 8px;
        font-size: 14px;
        color: var(--secondary-text-color);
        text-transform: uppercase;
        letter-spacing: 0.5px;
      }
      /* Compact key-value list: label and value sit on the same line, side
         by side, with a small gap. Pages stack vertically — no two-column
         layout that pushes value to the right edge of the screen. */
      .grid {
        display: flex;
        flex-direction: column;
        gap: 2px;
      }
      .row {
        display: flex;
        align-items: baseline;
        gap: 8px;
        padding: 4px 0;
        border-bottom: 1px solid var(--divider-color);
        font-size: 13px;
        line-height: 1.35;
      }
      .readings {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 19rem), 1fr));
        align-items: start; gap: .75rem; margin-top: 1rem;
      }
      .reading-group { border: 1px solid var(--divider-color); border-radius: 12px; min-width: 0; overflow: hidden; }
      .reading-group summary {
        display: flex; align-items: center; gap: .65rem; padding: .8rem 1rem; cursor: pointer;
        font-size: .94rem; font-weight: 600; list-style: none;
        background: var(--secondary-background-color, var(--card-background-color));
      }
      .reading-group summary::-webkit-details-marker { display: none; }
      .reading-group summary:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -3px; }
      .group-icon { --mdc-icon-size: 19px; color: var(--primary-color); }
      .chevron { width: .43rem; height: .43rem; border: solid var(--secondary-text-color);
        border-width: 0 1.5px 1.5px 0; margin-inline-start: auto; transform: rotate(45deg); }
      [open] > summary .chevron { transform: rotate(225deg); }
      .reading-group dl { margin: 0; padding: 0 1rem; }
      .reading { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, auto);
        align-items: baseline; gap: .75rem; padding: .65rem 0; border-top: 1px solid var(--divider-color);
        line-height: 1.35; font-size: .88rem; overflow-wrap: anywhere; }
      .reading dt { color: var(--secondary-text-color); }
      .reading dd { margin: 0; text-align: end; font-weight: 600; font-variant-numeric: tabular-nums; }
      .reading[data-warning] dt { color: var(--primary-text-color); font-weight: 600; }
      .reading[data-warning] { box-shadow: inset 3px 0 var(--warning-color, #d78b00); padding-inline-start: .55rem; }
      .reading dt ha-icon { color: var(--warning-color, #d78b00); --mdc-icon-size: 15px; margin-inline-end: .3rem; }
      .reading.total dd { font-size: 1.25rem; }
      .reading time { display: block; font-size: .73rem; font-weight: normal; color: var(--secondary-text-color); }
      .reading.counter { padding-block: .4rem; }
      .row .label { white-space: normal; overflow-wrap: anywhere; flex-shrink: 1; }
      .row:last-child { border-bottom: none; }
      .label {
        color: var(--secondary-text-color);
        flex: 0 0 auto;
        white-space: nowrap;
      }
      .value {
        font-weight: 500;
        word-break: break-word;
      }
      .token-desc,
      .token-sub {
        display: block;
        font-weight: 400;
        color: var(--secondary-text-color);
        font-size: var(--mb-font-size-sm, 0.85rem);
      }
      .token-sub {
        margin-top: 2px;
        color: var(--primary-text-color);
      }
      .pill {
        padding: 4px 12px;
        border-radius: 12px;
        font-size: 13px;
        font-weight: 500;
        color: white;
      }
      .pill.white  { background: #888; }
      .pill.blue   { background: var(--info-color, #2196f3); }
      .pill.red    { background: var(--error-color, #f44336); }
      .hint { color: var(--secondary-text-color); font-size: 14px; padding: 8px 0; }
      .error {
        margin: 12px 0;
        padding: 12px;
        background: var(--error-color);
        color: var(--text-primary-color);
        border-radius: 4px;
      }
      table.counters {
        width: 100%;
        border-collapse: collapse;
      }
      table.counters td {
        padding: 6px 0;
        border-bottom: 1px solid var(--divider-color);
      }
      table.counters td.num {
        text-align: right;
        font-weight: 500;
      }
    `;
  }
}

if (!customElements.get('melitta-status')) customElements.define('melitta-status', MelittaStatus);

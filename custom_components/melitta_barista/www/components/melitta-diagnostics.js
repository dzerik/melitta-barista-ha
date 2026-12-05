/**
 * Diagnostics tab.
 *
 * Surfaces what previously required ssh + grep on the HA host: ring-buffered
 * recent BLE errors and the last few notification frames, plus runtime
 * configuration (poll interval, timeouts, transport, last handshake time).
 *
 * Refreshes every 8 s while the tab is open. The "Clear log" button asks the
 * backend to drop the in-memory ring buffers — useful when reproducing an
 * issue and you want a clean baseline.
 */

import { LitElement, html, css } from "../lit-base.js";
import { t } from "../i18n/index.js";

const POLL_INTERVAL_MS = 8000;

class MelittaDiagnostics extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      entryId: { type: String },
      lang: { type: String },
      _data: { type: Object },
      _llmCalls: { type: Array },
      _error: { type: String },
    };
  }

  constructor() {
    super();
    this._data = null;
    this._llmCalls = [];
    this._error = "";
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
    if (changedProps.has("entryId") && this.entryId) this._load();
  }

  async _load() {
    if (!this.hass || !this.entryId) return;
    const entryId = this.entryId;
    const request = this._request = (this._request || 0) + 1;
    try {
      const [diag, llm] = await Promise.all([
        this.hass.callWS({
          type: "melitta_barista/diagnostics",
          entry_id: this.entryId,
        }),
        this.hass.callWS({ type: "melitta_barista/diagnostics/llm_calls" }),
      ]);
      if (request !== this._request || this.entryId !== entryId || !this.isConnected) return;
      this._loadedEntry = entryId;
      this._data = diag;
      this._llmCalls = llm.llm_calls || [];
      this._error = "";
    } catch (e) {
      if (request === this._request && this.entryId === entryId) this._error = e.message || String(e);
    }
  }

  async _clear() {
    try {
      await this.hass.callWS({
        type: "melitta_barista/diagnostics/clear",
        entry_id: this.entryId,
      });
      await this._load();
    } catch (e) {
      this._error = e.message || String(e);
    }
  }

  _formatTimestamp(epochSeconds) {
    if (!epochSeconds) return this._t("common.never");
    return new Date(epochSeconds * 1000).toLocaleString(this.lang || undefined);
  }

  _proxyLabel(kind) {
    if (kind === "remote") return this._t("diag.proxy_remote");
    if (kind === "local") return this._t("diag.proxy_local");
    return this._t("common.unknown");
  }

  _renderConfig() {
    const d = this._data;
    const rows = [
      [this._t("diag.address"), d.address],
      [this._t("diag.brand"), d.brand || this._t("common.unknown")],
      [this._t("diag.proxy"), this._proxyLabel(d.proxy)],
      [this._t("diag.poll_interval"),
        d.poll_interval ? `${d.poll_interval} s` : this._t("common.unknown")],
    ];
    if (d.bluetooth) {
      const link = d.bluetooth;
      const scanner = source => d.scanner_names?.[source] || source || this._t("common.unknown");
      const adv = link.last_advertisement;
      rows.push(
        [this._t("diag.last_advertisement"), adv
          ? `${scanner(adv.source)} · ${this._formatTimestamp(adv.timestamp)}`
          : this._t("common.never")],
        [this._t("diag.active_connection"), link.connected
          ? `${this._t("status.connected")} · ${scanner(link.active_source)}`
          : this._t("status.disconnected")],
        [this._t("diag.bound_adapter"), scanner(link.bound_source)],
        [this._t("diag.last_hx"), this._formatTimestamp(link.last_valid_status_at)],
      );
    }
    return html`
      <div class="grid">
        ${rows.map(([k, v]) => html`
          <div class="row">
            <span class="label">${k}:</span>
            <span class="value">${v}</span>
          </div>
        `)}
      </div>
    `;
  }

  /**
   * Collapse adjacent rows whose dedup key matches into a single row showing
   * the latest timestamp and the repeat count. The input is reversed (newest
   * first) before grouping, so the rendered order remains "newest at top".
   */
  _collapseDuplicates(rows, keyFn) {
    const reversed = rows.slice().reverse();
    const out = [];
    for (const row of reversed) {
      const key = keyFn(row);
      const last = out.length ? out[out.length - 1] : null;
      if (last && last._key === key) {
        last._count += 1;
        continue;
      }
      out.push({ ...row, _key: key, _count: 1 });
    }
    return out;
  }

  _renderErrors() {
    const errors = this._data?.recent_errors || [];
    if (errors.length === 0) {
      return html`<div class="hint">${this._t("diag.no_errors")}</div>`;
    }
    const collapsed = this._collapseDuplicates(
      errors,
      (e) => `${e.source || ""}::${e.message || ""}`,
    );
    return html`
      <table class="log">
        <thead>
          <tr>
            <th>${this._t("status.last_update")}</th>
            <th>${this._t("diag.brand")}</th>
            <th>${this._t("recipes.name")}</th>
          </tr>
        </thead>
        <tbody>
          ${collapsed.map((err) => html`
            <tr>
              <td class="ts">
                ${this._formatTimestamp(err.ts)}
                ${err._count > 1 ? html`<span class="badge">×${err._count}</span>` : ""}
              </td>
              <td>${err.source || ""}</td>
              <td>${err.message || ""}</td>
            </tr>
          `)}
        </tbody>
      </table>
    `;
  }

  _renderFrames() {
    const frames = this._data?.recent_frames || [];
    if (frames.length === 0) {
      return html`<div class="hint">${this._t("diag.no_frames")}</div>`;
    }
    const collapsed = this._collapseDuplicates(frames, (f) => f.hex);
    return html`
      <table class="log">
        <thead>
          <tr>
            <th>${this._t("status.last_update")}</th>
            <th class="num">${this._t("recipes.portion").replace(" (ml)", "")}</th>
            <th>HEX</th>
          </tr>
        </thead>
        <tbody>
          ${collapsed.map((f) => html`
            <tr>
              <td class="ts">
                ${this._formatTimestamp(f.ts)}
                ${f._count > 1 ? html`<span class="badge">×${f._count}</span>` : ""}
              </td>
              <td class="num">${f.len}</td>
              <td class="mono">${f.hex}</td>
            </tr>
          `)}
        </tbody>
      </table>
    `;
  }

  render() {
    if (this._error) {
      return html`<div class="error">${this._t("common.error")}: ${this._error}</div>`;
    }
    if (!this._data || this._loadedEntry !== this.entryId) {
      return html`<div class="hint">${this._t("common.loading")}</div>`;
    }
    if (!this._data.available) {
      return html`<div class="hint">${this._t("common.unknown")}</div>`;
    }

    return html`
      <section class="card">
        <header class="card-head">
          <h2>${this._t("diag.title")}</h2>
          <button class="action" @click=${() => this._clear()}>
            ${this._t("diag.clear")}
          </button>
        </header>
        ${this._renderConfig()}
        ${this._data.debugger_available ? html`<melitta-ble-debugger
          .hass=${this.hass} .entryId=${this.entryId} .lang=${this.lang}
          .brand=${this._data.brand} .model=${this._data.debugger_model}
          .connected=${!!this._data.bluetooth?.connected}></melitta-ble-debugger>` : ""}

        <h3>${this._t("diag.recent_errors")}</h3>
        ${this._renderErrors()}

        <h3>${this._t("diag.recent_frames")}</h3>
        ${this._renderFrames()}

        <h3>${this._t("diag.llm_calls")}</h3>
        ${this._renderLlmCalls()}
      </section>
    `;
  }

  _renderLlmCalls() {
    const calls = this._llmCalls || [];
    if (calls.length === 0) {
      return html`<div class="hint">${this._t("diag.no_llm_calls")}</div>`;
    }
    return html`
      <table class="log">
        <thead><tr>
          <th>${this._t("status.last_update")}</th>
          <th>slot</th>
          <th>via</th>
          <th>agent</th>
          <th>chars</th>
          <th></th>
        </tr></thead>
        <tbody>
          ${calls.slice().reverse().map((c) => html`
            <tr>
              <td class="ts">${this._formatTimestamp(c.ts)}</td>
              <td><code>${c.slot}</code></td>
              <td><code>${c.via}</code></td>
              <td>${c.agent_id || "—"}</td>
              <td class="num">${c.prompt_len} → ${c.raw_len}</td>
              <td>
                ${c.validation_errors && c.validation_errors.length
                  ? html`<span class="badge err">×${c.validation_errors.length}</span>` : ""}
              </td>
            </tr>
            <tr class="details-row">
              <td colspan="6">
                <details>
                  <summary>${this._t("diag.llm_show_prompt")}</summary>
                  <pre>${c.prompt}</pre>
                </details>
                <details>
                  <summary>${this._t("diag.llm_show_response")}</summary>
                  <pre>${c.raw || "(empty — native structured output)"}</pre>
                </details>
                ${c.validation_errors && c.validation_errors.length ? html`
                  <details open>
                    <summary>validation errors</summary>
                    <pre>${JSON.stringify(c.validation_errors, null, 2)}</pre>
                  </details>
                ` : ""}
              </td>
            </tr>
          `)}
        </tbody>
      </table>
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
      .row:last-child { border-bottom: none; }
      .label { color: var(--secondary-text-color); flex: 0 0 auto; white-space: nowrap; }
      .value { font-weight: 500; word-break: break-word; }
      .badge {
        display: inline-block;
        margin-left: 6px;
        padding: 1px 6px;
        background: var(--secondary-background-color);
        border-radius: 8px;
        font-size: 11px;
        color: var(--secondary-text-color);
        font-variant-numeric: tabular-nums;
      }
      .badge.err {
        background: var(--error-color);
        color: var(--text-primary-color);
      }
      .details-row > td { padding: 0 8px 8px; }
      .details-row details {
        margin-top: 4px;
        background: var(--primary-background-color);
        border-radius: 4px;
        padding: 4px 8px;
      }
      .details-row details summary {
        cursor: pointer;
        font-size: 12px;
        color: var(--secondary-text-color);
      }
      .details-row details pre {
        margin: 6px 0 0;
        max-height: 320px;
        overflow: auto;
        white-space: pre-wrap;
        word-break: break-word;
        font-family: var(--code-font-family, monospace);
        font-size: 11px;
        line-height: 1.4;
        color: var(--primary-text-color);
      }
      .hint { color: var(--secondary-text-color); padding: 8px 0; }
      .error {
        margin: 12px 0;
        padding: 12px;
        background: var(--error-color);
        color: var(--text-primary-color);
        border-radius: 4px;
      }
      table.log {
        width: 100%;
        border-collapse: collapse;
        font-size: 13px;
      }
      table.log th {
        text-align: left;
        padding: 6px 8px;
        color: var(--secondary-text-color);
        font-weight: 500;
        border-bottom: 1px solid var(--divider-color);
      }
      table.log td {
        padding: 4px 8px;
        border-bottom: 1px solid var(--divider-color);
        vertical-align: top;
      }
      table.log td.num { text-align: right; font-variant-numeric: tabular-nums; }
      table.log td.ts {
        white-space: nowrap;
        color: var(--secondary-text-color);
        font-variant-numeric: tabular-nums;
      }
      table.log td.mono {
        font-family: var(--code-font-family, monospace);
        font-size: 12px;
        word-break: break-all;
      }
      button.action {
        background: var(--primary-color);
        color: var(--text-primary-color);
        border: none;
        padding: 6px 14px;
        border-radius: 4px;
        cursor: pointer;
        font-size: 13px;
      }
      button.action:hover { opacity: 0.9; }
    `;
  }
}

if (!customElements.get('melitta-diagnostics')) customElements.define('melitta-diagnostics', MelittaDiagnostics);

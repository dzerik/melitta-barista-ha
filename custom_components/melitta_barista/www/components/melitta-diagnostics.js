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
import { serverString } from "../i18n/server-strings.js";
import { statusFields } from "../status-fields.js";
import { commandLabel, filterJournal, groupNotifications } from "../debug-journal.js";
import "./melitta-frame-filter.js";

const POLL_INTERVAL_MS = 8000;

class MelittaDiagnostics extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      entryId: { type: String },
      lang: { type: String },
      debug: { type: Boolean },
      _tool: { state: true },
      _frozen: { state: true },
      _filter: { state: true },
      _hiddenTypes: { state: true },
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
    if (this.hasUpdated) this._load();
    this._timer = setInterval(() => this._load(), POLL_INTERVAL_MS);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    if (this._timer) {
      clearInterval(this._timer);
      this._timer = null;
    }
  }

  willUpdate(changed) {
    if (changed.has("entryId") || changed.has("debug")) {
      this._tool = "yaml";
      this._filter = "";
      this._hiddenTypes = new Set();
      this._frozen = null;
      this._data = null;
      this._error = "";
      this._load();
    }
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
        this.debug ? null : this.hass.callWS({ type: "melitta_barista/diagnostics/llm_calls" }),
      ]);
      if (request !== this._request || this.entryId !== entryId || !this.isConnected) return;
      this._loadedEntry = entryId;
      this._data = diag;
      this._llmCalls = llm?.llm_calls || [];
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

  _fields(reply) {
    return statusFields(reply, reply.codes, key => this._t(key), serverString);
  }

  _recipeLabel(reply) {
    const name = (reply.name_key && serverString("recipes.name." + reply.name_key)) || reply.name;
    const ml = new Intl.NumberFormat(this.lang || "en", {style:"unit", unit:"milliliter"});
    if (reply.components.length === 1) {
      const c = reply.components[0];
      if (reply.name_key === "hot_water" && c.process === "water" && name) return name + " · " + ml.format(c.portion_ml);
      if (["milk", "milk_froth"].includes(reply.name_key) && c.process === "milk" && c.shots) {
        const kind = c.shots === "none" ? "milk_froth" : "warm_milk";
        return this._t("recipes.opt." + kind) + " · " + ml.format(c.portion_ml);
      }
    }
    const ingredients = reply.components.map(c => {
      let key = c.process;
      if (key === "milk" && c.shots) key = c.shots === "none" ? "milk_froth" : "warm_milk";
      const label = key ? this._t("recipes.opt." + key) : this._t("recipes.process") + " #" + c.process_code;
      return label + " " + ml.format(c.portion_ml);
    });
    return [name || (this._t("modal.type") + " " + reply.recipe_type), ...ingredients].join(" · ");
  }

  _renderReply(reply, expanded) {
    if (reply.cmd === "HC") {
      return html`<div class="reply"><b>HC · #${reply.recipe_id}</b> ${this._recipeLabel(reply)}</div>`;
    }
    if (reply.cmd === "HR") {
      return html`<div class="reply"><b>HR · #${reply.register}</b> ${reply.name}
        · ${reply.meaning ?? reply.value} ${reply.unit || ""}
        ${reply.meaning != null && reply.meaning !== reply.value ? "(" + reply.value + ")" : ""}</div>`;
    }
    if (reply.cmd !== "HX") {
      return html`<div class="reply"><b>${commandLabel(reply.cmd)}</b></div>`;
    }
    const label = (kind, token) => token && (serverString(`status.${kind}.${token}`) || token);
    const parts = [
      reply.care || label("process", reply.process) || this._t("common.unknown"),
      label("sub_process", reply.phase),
      label("manipulation", reply.action) || (reply.message !== "none" && reply.message),
      ...reply.info.map(flag => label("info_message", flag)),
      reply.progress > 0 && reply.progress <= 100 && reply.progress + "%",
    ];
    return html`<div class="reply">
      <b>HX</b> ${parts.filter(Boolean).join(" · ")}
      ${reply.local ? html`<span class="badge">${this._t("hx.local")}</span>` : ""}
      <details class="positions" ?open=${expanded}>
        <summary><code>${reply.codes.join("/")}</code> · ${this._t("hx.fields")}</summary>
        <ol>${this._fields(reply).map(({name, value, code}, i) => html`
          <li><span>${i + 1}. ${name}</span><code>${code}</code><strong>${value}</strong></li>
        `)}</ol>
      </details>
    </div>`;
  }

  _renderFrames(journal) {
    const all = journal.visible;
    if (journal.total > 0 && !all.length) return "";
    const filter = this._filter.trim().toLowerCase();
    const frames = filter ? all.filter(f =>
      f.hex.includes(filter.replace(/\s/g, "")) ||
      f.decoded?.some(d => [d.cmd, commandLabel(d.cmd), d.recipe_id, d.recipe_type,
        d.cmd === "HC" ? this._recipeLabel(d) : "",
        d.name, d.register, d.process, d.phase, d.message, d.action, d.care, d.codes?.join("/"),
        ...(d.cmd === "HX" ? this._fields(d).map(f => f.value) : [])]
        .join(" ").toLowerCase().includes(filter))
    ) : all;
    if (frames.length === 0) {
      return html`<div class="hint">${this._t("diag.no_frames")}</div>`;
    }
    const collapsed = this._collapseDuplicates(frames, f => JSON.stringify([f.hex, f.len, f.decoded, f.parts?.map(p => p.len)]));
    const newest = collapsed.find(f => f.decoded?.some(d => d.cmd === "HX"));
    const latestHX = newest?.decoded.filter(d => d.cmd === "HX").at(-1);
    return html`
      <table class="log frames">
        <thead>
          <tr>
            <th>${this._t("status.last_update")}</th>
            <th class="num">B</th>
            <th>BLE / HEX</th>
          </tr>
        </thead>
        <tbody>
          ${collapsed.map((f) => html`
            <tr>
              <td class="ts">
                <time title=${this._formatTimestamp(f.ts)}>${new Date(f.ts * 1000).toLocaleTimeString(this.lang || undefined)}</time>
                ${f._count > 1 ? html`<span class="badge">×${f._count}</span>` : ""}
              </td>
              <td class="num">${f.len ?? "—"}</td>
              <td class="frame">
                ${(f.decoded || []).map(reply => this._renderReply(reply, reply === latestHX))}
                ${f.parts ? html`<details class="positions fragments">
                  <summary>BLE · ${f.parts.map(p => p.len).join(" + ")} B · HEX</summary>
                  ${f.parts.map((p, i) => html`<div><code>${i+1}/${f.parts.length} · ${p.hex}${p.len * 2 > p.hex.length ? "…" : ""}</code></div>`)}
                </details>` : f.hex ? html`<code>${f.hex}${f.len * 2 > f.hex.length ? "…" : ""}</code>` : ""}
              </td>
            </tr>
          `)}
        </tbody>
      </table>
    `;
  }

  _renderDebug() {
    const d = this._data;
    const rows = this._frozen ?? d.recent_frames ?? [];
    const journal = filterJournal(groupNotifications(rows), this._hiddenTypes);
    const label = this._t("diag.recent_frames");
    const model = d.debugger_model || d.brand || "Melitta";
    return html`
      <div class="workspace">
        <section class="card tools">
          <div class="switch">
            <button aria-pressed=${this._tool === "yaml"} @click=${() => { this._tool = "yaml"; }}>
              ${this._t("hx.title")} · YAML</button>
            <button aria-pressed=${this._tool === "ble"} @click=${() => { this._tool = "ble"; }}>
              ${this._t("debug.title")}</button>
            <button class="jump" @click=${() => this.renderRoot.querySelector("aside").scrollIntoView()}>${label} ↓</button>
          </div>
          <melitta-status-editor ?hidden=${this._tool !== "yaml"} .hass=${this.hass}
            .entryId=${this.entryId} .demo=${d.brand !== "nivona"} .lang=${this.lang}
            @profile-changed=${() => { this._frozen = null; this._load(); }}></melitta-status-editor>
          ${this._tool !== "ble" ? "" : d.debugger_available ? html`
            <melitta-ble-debugger .hass=${this.hass} .entryId=${this.entryId} .lang=${this.lang}
              .brand=${d.brand} .model=${d.debugger_model}
              .connected=${!!d.bluetooth?.connected}></melitta-ble-debugger>` : html`
            <p class="note">${this._t("debug.activate")}</p>`}
        </section>
        <aside class="card journal" aria-label=${label}>
          <header class="card-head">
            <h2>${label}</h2><span class="badge">${journal.total}</span>
          </header>
          <div class="machine">
            <strong>${model}</strong>
            <span class=${d.bluetooth?.connected ? "online" : ""}>
              ${this._t(d.bluetooth?.connected ? "status.connected" : "status.disconnected")}</span>
          </div>
          <details class="legend">
            <summary>${this._t("hx.reference")} · HX / HR${d.brand === "melitta" ? " / HC" : ""}</summary>
            <p>${this._t("debug.legend")}</p>
            ${d.brand === "melitta" ? html`<p>HC · ${this._t("recipes.title")} · ${this._t("recipes.portion")}</p>` : ""}
            <p>HX · ${d.brand === "nivona" ? "Nivona" : "Melitta"}<br>
              ${[this._t("status.process"), this._t("hx.phase"),
                ...(d.brand === "nivona" ? [this._t("hx.message")] : [this._t("hx.info"), this._t("hx.action")]),
                this._t("hx.progress")].join(" / ")}</p>
          </details>
          <div class="controls">
            <input type="search" aria-label=${this._t("debug.filter")} placeholder=${this._t("debug.filter")}
              .value=${this._filter} @input=${e => { this._filter = e.target.value; }}>
            <button @click=${() => { this._frozen = this._frozen ? null : rows; }}>
              ${this._t(this._frozen ? "debug.resume" : "debug.pause")}</button>
          </div>
          <melitta-frame-filter .counts=${journal.counts} .choices=${journal.choices} .hiddenTypes=${this._hiddenTypes} .lang=${this.lang}
            @filter-change=${e => { this._hiddenTypes = e.detail; }}></melitta-frame-filter>
          ${this._error ? html`<p class="error" role="alert">${this._error}</p>` : ""}
          <div class="stream" tabindex="0">${this._renderFrames(journal)}</div>
          <button class="jump" @click=${() => this.renderRoot.querySelector(".tools").scrollIntoView()}>↑ ${this._t("tabs.debug")}</button>
        </aside>
      </div>`;
  }

  render() {
    if (this._error && (!this.debug || !this._data)) {
      return html`<div class="error">${this._t("common.error")}: ${this._error}</div>`;
    }
    if (!this._data || this._loadedEntry !== this.entryId) {
      return html`<div class="hint">${this._t("common.loading")}</div>`;
    }
    if (!this._data.available) {
      return html`<div class="hint">${this._t("common.unknown")}</div>`;
    }

    if (this.debug) return this.hass?.user?.is_admin ? this._renderDebug() : "";
    return html`
      <section class="card">
        <header class="card-head">
          <h2>${this._t("diag.title")}</h2>
          <button class="action" @click=${() => this._clear()}>
            ${this._t("diag.clear")}
          </button>
        </header>
        ${this._renderConfig()}

        <h3>${this._t("diag.recent_errors")}</h3>
        ${this._renderErrors()}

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
      :host { display:block; container: diagnostic / inline-size; }
      .workspace {
        display:grid; grid-template-columns:minmax(0, 1fr) clamp(340px, 35%, 560px);
        align-items:start; gap:16px;
      }
      .workspace .card { min-width:0; padding:16px; }
      .workspace [hidden] { display:none; }
      .switch,.machine,.controls { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
      .switch { padding-bottom:12px; border-bottom:1px solid var(--divider-color); }
      .workspace button,.controls input {
        color:inherit; font:inherit; font-size:13px; padding:8px 10px; min-height:36px;
        background:transparent; border:1px solid var(--divider-color,#aaa); border-radius:6px;
        cursor:pointer; overflow-wrap:anywhere;
      }
      .workspace button:hover,.workspace button[aria-pressed=true] {
        border-color:var(--primary-color); color:var(--primary-color);
        background:color-mix(in srgb,var(--primary-color) 8%,transparent);
      }
      .workspace button[aria-pressed=true] { font-weight:600; }
      .controls input { min-width:100px; flex:1; cursor:text; }
      .journal { position:sticky; top:12px; display:flex; flex-direction:column;
        max-height:calc(100dvh - 60px); scroll-margin-top:12px; }
      .journal .card-head { margin-bottom:8px; }
      .machine { justify-content:space-between; color:var(--secondary-text-color); font-size:13px; }
      .machine strong { color:var(--primary-text-color); overflow-wrap:anywhere; }
      .online::before { content:""; display:inline-block; width:7px; height:7px;
        border-radius:50%; margin-inline-end:6px; background:var(--success-color,#168358); }
      .legend,.note { color:var(--secondary-text-color); font-size:13px; line-height:1.55; margin:12px 0; }
      .legend { overflow-wrap:anywhere; max-height:28dvh; overflow:auto; }
      .legend summary { cursor:pointer; color:var(--primary-color); }
      .stream { overflow:auto; margin-top:12px; min-height:72px; scrollbar-gutter:stable; }
      .stream table.log td.frame { padding-bottom:10px; }
      .stream .hint { margin-block:12px; }
      .workspace .jump { display:none; }
      @container diagnostic (max-width: 840px) {
        .workspace { grid-template-columns:minmax(0,1fr); gap:12px; }
        .workspace .card { padding:12px; }
        .workspace .jump { display:block; font-size:12px; color:var(--primary-color); border:0; }
        .journal { position:static; max-height:none; }
        .stream { max-height:62dvh; }
      }
      @media (max-height: 490px) {
        .journal { position:static; max-height:none; }
        .stream { max-height:85dvh; }
      }
      .card {
        container-type: inline-size;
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
      .frame { overflow-wrap: anywhere; }
      .reply { margin-bottom: 4px; line-height: 1.5; }
      .reply b { color: var(--primary-color); }
      .positions { margin-top:5px; }
      .positions summary { cursor:pointer; font-size:12px; color:var(--primary-color); }
      .positions summary code { color:var(--primary-color); font-weight:600; }
      .positions ol { list-style:none; margin:6px 0; padding:6px 8px; border-radius:6px;
        background:var(--secondary-background-color); }
      .positions li { display:grid; grid-template-columns:minmax(0,1.15fr) minmax(3ch,auto) minmax(0,1fr);
        align-items:baseline; gap:8px; font-size:12px; padding:3px 0; }
      .positions li span { color:var(--secondary-text-color); }
      .positions li code { color:var(--primary-text-color); text-align:end; }
      .positions li strong { font-weight:500; text-align:end; }
      .frame code {
        font-family: var(--code-font-family, monospace);
        font-size: 12px;
        color: var(--secondary-text-color);
        word-break: break-all;
      }
      @container (max-width: 580px) {
        table.frames, .frames tbody { display: block; }
        .frames thead { display: none; }
        .frames tr { display: grid; grid-template-columns: minmax(0, 1fr) auto; padding-top: 6px; }
        table.frames td { padding-inline: 0; }
        table.frames td:not(.frame) { border: none; color: var(--secondary-text-color); font-size: 12px; }
        table.frames td.num::after { content: " B"; }
        .frame { grid-column: 1 / -1; padding-bottom: 8px; }
      }
      button.action {
        background: var(--primary-color);
        color: var(--text-primary-color, #fff);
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

/** Edit and replay a private status profile in the debug tab. */
import { LitElement, html, css, nothing } from "../lit-base.js";
import { t } from "../i18n/index.js";
import { serverString } from "../i18n/server-strings.js";
import { statusFields } from "../status-fields.js";
import { statusCompletion } from "../status-completion.js";

function download(name, text) {
  const blob = new Blob([text], {type: "text/plain;charset=utf-8"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function reading(row) {
  const tokens = [
    row.care || serverString(`status.process.${row.process}`) || row.process || "—",
    row.phase && (serverString(`status.sub_process.${row.phase}`) || row.phase),
    row.action && serverString(`status.manipulation.${row.action}`) || (row.message !== "none" && row.message),
    row.progress > 0 && row.progress <= 100 && row.progress + "%",
    ...row.events,
  ];
  return tokens.filter(Boolean).join(" · ");
}

function recording(data) {
  const rows = (data?.data ?? data)?.ble_trace?.frame_log_decoded ?? data?.frames ?? data;
  if (!Array.isArray(rows)) throw new Error("invalid_frame");
  const frames = rows.filter(r => r?.cmd === "HX").map(({ts, hex}) => ({cmd: "HX", ts, hex}));
  if (!frames.length || frames.length > 200) throw new Error("invalid_frame");
  return frames;
}

class MelittaStatusEditor extends LitElement {
  static properties = {
    demo: {type: Boolean},
    hass: {attribute: false}, entryId: {type: String}, lang: {type: String},
    _profile: {state: true}, _text: {state: true}, _problem: {state: true},
    _validated: {state: true}, _report: {state: true}, _busy: {state: true},
    _error: {state: true}, _frames: {state: true},
    _menu: {state: true}, _hint: {state: true},
  };

  constructor() {
    super();
    this._sequence = 0;
    this._text = "";
  }

  _t(key) { return t(key, this.lang || "en"); }

  updated(changed) {
    if (changed.has("entryId") || changed.has("demo")) {
      this._clear();
      if (this.entryId && this.hass) this._request("read");
    }
  }

  disconnectedCallback() {
    ++this._sequence;
    clearTimeout(this._debounce);
    super.disconnectedCallback();
  }

  _clear() {
    this._menu = this._hint = null;
    ++this._sequence;
    clearTimeout(this._debounce);
    this._profile = this._frames = this._problem = this._report = null;
    this._error = this._text = "";
    this._validated = this._busy = false;
  }

  _edit(text) {
    this._hint = null;
    ++this._sequence;
    clearTimeout(this._debounce);
    this._busy = false;
    this._text = text;
    this._validated = false;
    this._problem = this._report = null;
    this._error = "";
    this._debounce = setTimeout(() => this._request("validate"), 350);
  }

  async _request(action) {
    if (this.demo && !["read", "validate", "compare"].includes(action)) return;
    if (action !== "validate") this._menu = this._hint = null;
    clearTimeout(this._debounce);
    const sequence = ++this._sequence;
    const entryId = this.entryId;
    const message = {type: "melitta_barista/status_profile", entry_id: entryId, action};
    if (this.demo) message.demo = true;
    if (action !== "read") {
      const {revision, model, profile} = this._profile;
      Object.assign(message, {revision, model, profile});
      if (action !== "reset") message.yaml = this._text;
      if (action === "compare" && this._frames) message.frames = this._frames;
    }
    this._busy = action !== "validate";
    this._error = "";
    const current = () => this.isConnected && this.entryId === entryId && sequence === this._sequence;
    try {
      const result = await this.hass.callWS(message);
      if (!current()) return;
      this._problem = result.valid === false ? result : null;
      this._validated = !this._problem;
      if (this._problem) return;
      if (action === "compare") {
        this._report = result.report;
      } else if (action !== "validate") {
        this._profile = result;
        this._text = result.yaml;
        this._report = result.report || null;
        if (action === "read") this._frames = null;
        else this.dispatchEvent(new CustomEvent("profile-changed"));
        if (result.saved && !result.active) this._edit(this._text);
      }
    } catch (error) {
      if (current()) this._error = error.message || String(error);
    } finally {
      if (current()) this._busy = false;
    }
  }

  async _example() {
    if (!this.demo || this._busy || this._text !== this._profile.stock) return;
    this._edit(this._text.replace("1: GRINDING", "1: PREPARE"));
    await this._request("compare");
    await this.updateComplete;
    this.renderRoot.querySelector("tr.changed")?.scrollIntoView({block: "center"});
  }

  async _import(file) {
    if (!file) return;
    const entry = this.entryId;
    const sequence = this._sequence;
    try {
      if (file.size > 3 * 1024 * 1024) throw new Error("YAML / HX JSON > 3 MiB");
      const text = await file.text();
      if (entry !== this.entryId || sequence !== this._sequence || !this.isConnected) return;
      if (/\.ya?ml$/i.test(file.name)) {
        if (text.length > 16384) throw new Error("YAML > 16 KiB");
        this._edit(text);
        return;
      }
      const data = JSON.parse(text);
      const frames = recording(data);
      this._frames = frames;
      this._report = null;
      if (data.format === "nivona-hx-report-v1" && typeof data.yaml === "string") {
        this._edit(data.yaml);
      } else {
        this._request("compare");
      }
    } catch (error) {
      if (entry === this.entryId) this._error = error.message;
    }
  }

  _complete(typing = false) {
    const el = this.renderRoot.querySelector("textarea");
    if (!el || this._busy) return;
    if (!typing) el.focus({preventScroll: true});
    const menu = statusCompletion(el.value, el.selectionStart, el.selectionEnd, this._profile.schema, typing);
    this._menu = null;
    this._hint = !menu && !typing;
    if (!menu) return;
    const lines = el.value.slice(0, menu.from).split("\n");
    const y = Math.max(0, Math.min(el.clientHeight - 21, 10 + (lines.length - 1) * 21 - el.scrollTop));
    const above = y > (el.clientHeight - 21) / 2;
    const x = el.offsetLeft + 8 + lines.at(-1).length * 7.8 - el.scrollLeft;
    const left = Math.max(4, Math.min(x, el.parentElement.clientWidth - 354));
    const anchor = above ? "bottom:" + (el.clientHeight - y) : "top:" + (y + 21);
    const room = (above ? y : el.clientHeight - y - 21) - 4;
    const height = Math.min(7, Math.floor(room / 33)) * 33;
    this._menu = {...menu, style: "left:" + left + "px;" + anchor + "px;max-height:" + height + "px"};
    this._reveal();
  }

  async _reveal() {
    await this.updateComplete;
    const item = this.renderRoot.querySelector('[aria-selected="true"]');
    if (!item) return;
    const list = item.parentElement;
    if (item.offsetTop < list.scrollTop) list.scrollTop = item.offsetTop;
    if (item.offsetTop + item.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = item.offsetTop + item.offsetHeight - list.clientHeight;
    }
  }

  _insert(index) {
    const el = this.renderRoot.querySelector("textarea");
    const menu = this._menu;
    if (!menu || this._busy) return;
    const value = menu.prepend + menu.values[index] + menu.append;
    el.setRangeText(value, menu.from, menu.to, "end");
    this._menu = null;
    el.focus({preventScroll: true});
    this._edit(el.value);
  }

  _key(e) {
    if (this._busy || e.isComposing) return;
    if ((e.ctrlKey || e.metaKey) && (e.code === "Space" || e.key === " ")) {
      e.preventDefault();
      e.stopPropagation();
      this._complete();
      return;
    }
    const menu = this._menu;
    if (menu && ["ArrowUp", "ArrowDown", "Enter", "Tab", "Escape"].includes(e.key) && !e.shiftKey) {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === "Escape") this._menu = null;
      else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        const n = menu.values.length;
        this._menu = {...menu, active: (menu.active + (e.key === "ArrowDown" ? 1 : -1) + n) % n};
        this._reveal();
      } else this._insert(menu.active);
      return;
    }
    if (["ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown", "Tab"].includes(e.key)) {
      this._menu = null;
    }
    if (e.key === "Tab" && !e.shiftKey) {
      e.preventDefault();
      const el = e.target;
      el.setRangeText("  ", el.selectionStart, el.selectionEnd, "end");
      this._edit(el.value);
    }
  }

  _options() {
    const menu = this._menu;
    if (!menu) return nothing;
    const scope = {processes: "process", phases: "sub_process", messages: "manipulation"}[menu.key];
    return html`<div id="options" class="options" role="listbox" aria-label=${menu.key} style=${menu.style}
        @mousedown=${e => e.preventDefault()}>
      ${menu.values.map((token, i) => html`
        <div id=${"option-" + i} role="option" aria-selected=${String(menu.active === i)}
          @click=${() => this._insert(i)}>
          <code>${token}</code><span>${serverString("status." + scope + "." + token.toUpperCase()) || ""}</span>
        </div>`)}
    </div>`;
  }

  _focusError() {
    const input = this.renderRoot.querySelector("textarea");
    const line = this._problem.line - 1;
    const lines = input.value.split("\n");
    const start = lines.slice(0, line).reduce((offset, s) => offset + s.length + 1, 0);
    input.focus();
    input.setSelectionRange(start, start + (lines[line]?.length || 0));
    input.scrollTop = Math.max(0, (line - 3) * 21);
  }

  _result() {
    const report = this._report;
    if (!report) return nothing;
    const events = new Set([...Object.keys(report.before), ...Object.keys(report.after)]);
    return html`
      <div class="summary">
        <strong>HX · ${report.frames.length}</strong>
        ${[...events].map(e => html`<span>${e} ${report.before[e] || 0} → ${report.after[e] || 0}</span>`)}
      </div>
      ${report.frames.length ? html`<div class="scroll"><table>
        <thead><tr><th>Δt · s</th><th>HX</th><th>${this._t("debug.before_value")}</th>
          <th>${this._t("debug.after_value")}</th></tr></thead>
        <tbody>${report.timeline.map(row => html`
          <tr class=${reading(row.before) !== reading(row.after) ? "changed" : ""}>
            <td>${row.ts.toFixed(1)}</td><td><details class="codes">
              <summary><code>${row.codes.join("/")}</code>${row.count > 1 ? " ×" + row.count : ""}</summary>
              ${statusFields(row.after, row.codes, key => this._t(key), serverString).map((field, i) => html`
                <div>${i+1}. ${field.name} <code>${field.code}</code> · ${field.value}</div>`)}
            </details></td>
            <td data-label=${this._t("debug.before_value")}>${reading(row.before)}</td>
            <td data-label=${this._t("debug.after_value")}>${reading(row.after)}</td>
          </tr>`)}</tbody>
      </table></div>` : html`<p>${this._t("diag.no_frames")}</p>`}
      ${report.diff ? html`<pre class="diff">${report.diff}</pre>` : nothing}
      <button ?disabled=${this._busy || !report.frames.length}
        @click=${() => this._export()}>${this._t("hx.report")}</button>
    `;
  }

  _export() {
    const {profile, model, firmware} = this._profile;
    const report = {...this._report, profile, model, firmware};
    download((this.demo ? "demo-" : "") + "nivona-" + model + "-hx.json", JSON.stringify(report, null, 2));
  }

  _body() {
    const data = this._profile;
    if (!data) return nothing;
    const issue = this._problem;
    const locked = this._busy || !this._validated;
    const lineNumbers = this._text.split("\n").map((_, i) => html`
      <div class=${issue?.line === i + 1 ? "bad" : ""}>${i + 1}</div>`);
    return html`
      <div class="bar">
        ${this.demo ? html`<span class="badge">${this._t("hx.demo")}</span>` : nothing}
        <strong>Nivona ${data.model} · ${data.profile}</strong>
        <span>${data.firmware}</span>
        ${data.saved ? html`<b class=${data.active ? "active" : "bad"}>
          ${this._t(data.active ? "hx.local" : "hx.inactive")}</b>` : nothing}
        ${this.demo ? nothing : html`
          <button @click=${() => this._request("read")} ?disabled=${this._busy}>${this._t("common.refresh")}</button>`}
      </div>
      ${this.demo ? html`
        <div class="demo">
          <p>${this._t("hx.demo_help")}</p>
          <button ?disabled=${this._busy || this._text !== data.stock || !!this._frames}
            @click=${this._example}>GRINDING → PREPARE</button>
        </div>` : html`<p>${this._t("hx.help")}</p>`}
      <details class="guide">
        <summary>${this._t("hx.reference")} · YAML / JSON Schema</summary>
        <p>${this._t("hx.guide")}</p>
        <p><kbd>Ctrl</kbd> + <kbd>Space</kbd> · ↑ ↓ · <kbd>Enter</kbd> / <kbd>Tab</kbd> · <kbd>Esc</kbd></p>
        ${["processes", "phases", "messages"].map(name => html`
          <div><strong>${name}</strong> · ${this._t(({processes:"status.process",phases:"hx.phase",messages:"hx.message"})[name])}
            · <span>${name === "messages" ? "−32768…−1, 1…32767" : "−32768…32767"}</span>
            <code>${data.schema.properties[name].additionalProperties.enum.join(" · ")}</code>
          </div>`)}
      </details>
      <div class="insert">
        <button ?disabled=${this._busy} @mousedown=${e => e.preventDefault()} @click=${() => this._complete()}>
          ${this._t("hx.insert")} <kbd>Ctrl + Space</kbd>
        </button>
      </div>
      <div class="source" ?invalid=${!!issue}>
        <div class="numbers" aria-hidden="true">${lineNumbers}</div>
        <textarea spellcheck="false" maxlength="16384" aria-label="YAML" autocapitalize="off"
          wrap="off" .value=${this._text} ?readonly=${this._busy}
          aria-autocomplete="list" aria-controls=${this._menu ? "options" : nothing}
          aria-activedescendant=${this._menu ? "option-" + this._menu.active : nothing}
          aria-invalid=${issue ? "true" : "false"}
          @scroll=${e => { e.target.previousElementSibling.scrollTop = e.target.scrollTop; this._menu = null; }}
          @pointerdown=${() => { this._menu = this._hint = null; }}
          @blur=${() => { this._menu = null; }}
          @input=${e => { this._edit(e.target.value); if (this._menu) this._complete(true); }}
          @keydown=${this._key}></textarea>
        ${this._options()}
      </div>
      <div class="feedback" aria-live="polite">
        ${this._hint ? html`<p>${this._t("hx.guide")}</p>` : nothing}
        ${issue ? html`<button class="bad" @click=${this._focusError}>
          ${issue.line}:${issue.column} · ${issue.error}</button>` :
          this._validated ? html`<span class="active">✓ ${this._t("hx.valid")}</span>` : "…"}
      </div>
      <div class="bar">
        <button class="primary" ?disabled=${locked} @click=${() => this._request("compare")}>
          ${this._t("hx.compare")}</button>
        ${this.demo ? nothing : html`
          <button ?disabled=${locked || (data.active && data.yaml === this._text) || data.stock === this._text}
            @click=${() => this._request("apply")}>${this._t("hx.apply")}</button>`}
        <button ?disabled=${this._busy || (this.demo ? this._text === data.stock && !this._frames : !data.saved)}
          @click=${() => this._request(this.demo ? "read" : "reset")}>${this._t("hx.reset")}</button>
      </div>
      <div class="bar">
        <input hidden type="file" accept=".json,.yaml,.yml" @change=${e => {
          this._import(e.target.files[0]);
          e.target.value = "";
        }}>
        <button ?disabled=${this._busy} @click=${() => this.renderRoot.querySelector("input").click()}>
          ${this._t("backup.import")} YAML / HX JSON</button>
        <button ?disabled=${locked}
          @click=${() => download((this.demo ? "demo-" : "") + data.profile + ".yaml", this._text)}>↓ YAML</button>
        <button @click=${() => download("status.schema.json", JSON.stringify(data.schema, null, 2))}>
          ↓ JSON Schema</button>
      </div>
      ${this._frames ? html`<button ?disabled=${locked} @click=${() => {
        this._frames = null;
        this._request("compare");
      }}>HX · ${this._frames.length} · ${this.demo ? "↩ NIVO 8112" : this._t("hx.live")}</button>` : nothing}
      ${this._result()}
    `;
  }

  render() {
    return html`
      ${this._error ? html`<div role="alert" class="bad">${this._error}
        <button @click=${() => this._request("read")}>${this._t("common.refresh")}</button></div>` : nothing}
      ${this._busy ? html`<p role="status">${this._t("common.loading")}</p>` : nothing}
      ${this._body()}
    `;
  }

  static styles = css`
    :host {display:block; min-width:0; margin:18px 0; color:var(--primary-text-color); container-type:inline-size}
    .insert {display:flex; justify-content:flex-end; margin-bottom:5px}
    .insert button {font-size:12px; padding:5px 8px; border:none; color:var(--primary-color)}
    kbd {font:12px ui-monospace,monospace; padding:2px 4px; color:var(--secondary-text-color);
      border:1px solid var(--divider-color); border-radius:4px}
    .source {position:relative}
    .options {position:absolute; width:min(350px,calc(100% - 8px)); overflow:auto;
      background:var(--card-background-color,#fff); color:var(--primary-text-color);
      border:1px solid var(--divider-color,#999); border-radius:6px; box-shadow:0 3px 14px #0003}
    [role=option] {display:flex; flex-wrap:wrap; align-items:center; gap:0 12px; justify-content:space-between;
      padding:6px 10px; cursor:pointer; font-size:12px}
    [role=option] span {color:var(--secondary-text-color)}
    [role=option]:hover {background:var(--secondary-background-color)}
    [role=option][aria-selected=true] {background:color-mix(in srgb,var(--primary-color) 14%,transparent);
      box-shadow:inset 3px 0 var(--primary-color)}
    .codes summary {font-weight:400}
    .codes div {white-space:normal; min-width:118px; overflow-wrap:anywhere; padding-top:5px}
    summary {cursor:pointer; font-weight:600; line-height:1.6}
    .badge,.demo {background:color-mix(in srgb,var(--primary-color) 9%,transparent); border-radius:8px}
    .badge {color:var(--primary-color); display:inline-block; padding:2px 9px; font-size:12px}
    .demo {margin:10px 0; padding:12px}
    .demo p {margin:0 0 8px; color:var(--primary-text-color)}
    .demo button {font-family:var(--code-font-family,monospace); background:var(--card-background-color)}
    .guide {font-size:13px; padding:0; border:0; margin-bottom:10px}
    .guide code {display:block; overflow-wrap:anywhere; margin:4px 0 10px; line-height:1.6}
    .bar,.summary {display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin:10px 0}
    .summary, p {font-size:13px; color:var(--secondary-text-color); line-height:1.5}
    .summary span {border-inline-start:2px solid var(--primary-color); padding-inline-start:8px}
    .source {display:flex; overflow:hidden; background:var(--secondary-background-color,#eee);
      border:1px solid var(--divider-color,#aaa); border-radius:8px}
    .source:focus-within {outline:2px solid var(--primary-color)}
    .source[invalid] {border-color:var(--error-color,#c33)}
    textarea,.numbers,code,pre {font:13px/21px ui-monospace,monospace}
    textarea,.numbers {padding:10px 8px; background:transparent; color:inherit; border:0}
    .numbers {text-align:right; color:var(--secondary-text-color); border-right:1px solid var(--divider-color);
      overflow:hidden; user-select:none; height:0; min-height:100%; box-sizing:border-box}
    .source {height:clamp(210px,38vh,420px)}
    textarea {min-width:0; flex:1; outline:none; resize:none; tab-size:2}
    .feedback {margin:8px 0; font-size:13px; overflow-wrap:anywhere}
    button {padding:8px 12px; font:inherit; font-size:13px; font-weight:500; cursor:pointer;
      border-radius:6px; background:transparent; border:1px solid var(--divider-color,#aaa); color:inherit}
    button:hover:enabled {border-color:var(--primary-color)}
    .primary {background:var(--primary-color,#007781); color:var(--text-primary-color,#fff)}
    .bad {color:var(--error-color,#c33); overflow-wrap:anywhere; text-align:left}
    .active {color:var(--success-color,#168358)}
    button:disabled {opacity:.55; cursor:default}
    .scroll,pre {overflow:auto; max-height:320px; margin-block:12px}
    table {width:100%; font-size:13px; border-collapse:collapse; text-align:left}
    td,th {padding:7px; border-bottom:1px solid var(--divider-color,#aaa)}
    th {position:sticky; top:0; background:var(--card-background-color,#fff)}
    td:nth-child(2) {white-space:nowrap}
    .changed,pre {background:color-mix(in srgb,var(--primary-color) 12%,transparent)}
    pre {padding:10px}
    @container (max-width: 540px) {
      table,tbody {display:block}
      thead {display:none}
      tr {display:grid; grid-template-columns:auto minmax(0,1fr); padding:6px; gap:4px 12px;
        border-bottom:1px solid var(--divider-color,#aaa)}
      td {padding:0; border:0; overflow-wrap:anywhere; line-height:1.45}
      td:first-child {color:var(--secondary-text-color)}
      td:first-child::after {content:" s"}
      td[data-label] {grid-column:1 / -1}
      td[data-label]::before {content:attr(data-label) " · "; color:var(--secondary-text-color)}
    }
  `;
}

if (!customElements.get("melitta-status-editor")) {
  customElements.define("melitta-status-editor", MelittaStatusEditor);
}

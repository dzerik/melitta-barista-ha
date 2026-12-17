import { LitElement, html, css, nothing } from "../lit-base.js";
import { t } from "../i18n/index.js";
import { serverString } from "../i18n/server-strings.js";
import { compareSamples, sampleText, snapshotReport, publicSnapshot } from "../debug-samples.js";
import { parseRequest, requestFrame } from "../debug-frame.js";
import { commandLabel, filterJournal } from "../debug-journal.js";
import "./melitta-frame-filter.js";

const PREFIX = "melitta_barista/debug/";
const MAX_IMPORT_BYTES = 256 * 1024;
const pretty = data => JSON.stringify(data, null, 2);

class MelittaBleDebugger extends LitElement {
  static properties = {
    hass: {attribute: false}, entryId: {}, model: {}, lang: {}, brand: {}, connected: {type: Boolean},
  };

  constructor() {
    super();
    this._generation = 0;
    this._reset();
  }

  _reset() {
    this.session = "";
    this.tab = "trace";
    this.fields = [];
    this.commands = {};
    this._draft = null;
    this._revision = 0;
    this.field = "";
    this.op = "";
    this.value = "";
    this.preview = null;
    this.result = null;
    this.busy = false;
    this.error = "";
    this.rows = [];
    this.dropped = 0;
    this.layers = [];
    this.checked = new Set();
    this.traceExport = null;
    this.filter = "";
    this.hiddenTypes = new Set();
    this.paused = false;
    this.profile = this.brand === "nivona" ? "nivona" : "melitta";
    this.variant = "";
    this.decoderVariants = {};
    this.layer = "application";
    this.hex = "";
    this.decoded = null;
    this.imported = null;
    this.selection = new Set();
    this.before = null;
    this.after = null;
    this.report = null;
  }

  willUpdate(changed) {
    if (changed.has("entryId") && this.boundEntry !== this.entryId) {
      this._leave();
      this.boundEntry = this.entryId;
    }
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._leave();
  }

  _leave() {
    const session = this.session;
    const entry = this.boundEntry;
    this._generation++;
    clearInterval(this._timer);
    this._polling = false;
    this._reset();
    if (session && entry) this._closeRemote(entry, session);
  }

  _closeRemote(entry_id, session_id) {
    this.hass?.callWS({type: PREFIX + "close", entry_id, session_id}).catch(() => {});
  }

  updated(changed) {
    if (changed.has("lang") && this.lang && this.hass) {
      this._loadEntityLabels(this.lang);
    }
  }

  async _loadEntityLabels(language) {
    this.entityLabels = {};
    try {
      const {resources} = await this.hass.callWS({
        type: "frontend/get_translations", language, category: "entity", integration: ["melitta_barista"],
      });
      if (this.lang === language) {
        this.entityLabels = resources;
        this.requestUpdate();
      }
    } catch { /* The catalog also supplies display names for offline use. */ }
  }

  _t(key) { return t(key, (this.lang || "en").split("-")[0]); }
  _label(key) { return this._t("debug." + key); }

  _entityLabel(path) {
    const key = "component.melitta_barista.entity." + path;
    const label = this.entityLabels?.[key] || this.hass?.localize?.(key);
    return label && label !== key ? label : null;
  }

  _fieldTitle(field) {
    if (field.field.startsWith("statistic:")) {
      if (["frother_rinse_warning", "care_flag_642"].includes(field.key)) return this._label(field.key);
      return this._entityLabel(`sensor.${field.key}.name`) || field.title;
    }
    return serverString(`settings.${field.key}.label`) ||
      this._entityLabel(`select.${field.key}.name`) || this._entityLabel(`number.${field.key}.name`) ||
      this._entityLabel(`switch.${field.key}.name`) || field.title;
  }

  _optionLabel(field, option) {
    const duration = /^(\d+) (h|min)$/.exec(option.label);
    if (duration) {
      return new Intl.NumberFormat(this.lang || "en", {
        style: "unit", unit: duration[2] === "h" ? "hour" : "minute",
      }).format(Number(duration[1]));
    }
    const token = option.label.toLowerCase().replaceAll(" ", "_");
    return serverString(`settings.${field.key}.levels.${token}`) ||
      serverString(`settings._levels.${token}`) || this._entityLabel(`select.${field.key}.state.${token}`) ||
      (field.key === "profile" && this._entityLabel(`select.brew_aroma_profile.state.${token}`)) ||
      (field.key.endsWith("temperature") && serverString(`values.temperature.${token}`)) || option.label;
  }

  _valueLabel(field, raw, value) {
    const option = field?.options?.find(item => item.value === raw);
    if (option) return this._optionLabel(field, option);
    return value == null ? "—" : [value, field?.unit].filter(v => v != null).join(" ");
  }

  _statusLabel(status) {
    if (status === "read") return this._label("read_ok");
    if (status === "timeout" || status === "no_response") return this._label("no_response");
    if (status === "disconnected") return this._t("status.disconnected");
    if (status === "busy") return serverString("status.process.BUSY") || status;
    const label = this._label(status);
    return label === "debug." + status ? status : label;
  }

  _serverError(error) {
    const code = error.code || error.message;
    if (["invalid_session","stale_session"].includes(code)) {
      const {before,after} = this;
      this._leave();
      this.before = before;
      this.after = after;
    }
    this.error = error.message || String(error);
    this.requestUpdate();
  }

  _call(action, data = {}) {
    return this.hass.callWS({
      type: PREFIX + action, entry_id: this.boundEntry,
      ...(this.session ? {session_id: this.session} : {}), ...data,
    });
  }

  async _run(work, apply) {
    if (this.busy) return;
    const generation = this._generation;
    this.busy = true;
    this.error = "";
    this.requestUpdate();
    try {
      const result = await work();
      if (generation === this._generation) apply(result);
    } catch (e) {
      if (generation === this._generation) this._serverError(e);
    } finally {
      if (generation === this._generation) { this.busy = false; this.requestUpdate(); }
    }
  }

  _start() {
    const entry = this.boundEntry;
    const generation = this._generation;
    this._run(async () => {
      const opened = await this._call("open");
      if (generation !== this._generation) {
        this._closeRemote(entry, opened.session_id);
        return;
      }
      this.session = opened.session_id;
      if (this.before?.comparison_id !== opened.comparison_id) this.before = null;
      if (this.after?.comparison_id !== opened.comparison_id) this.after = null;
      try { return await this._call("catalog"); }
      catch (error) {
        this._closeRemote(entry, opened.session_id);
        if (generation === this._generation) this.session = "";
        throw error;
      }
    }, catalog => {
      this.profile = catalog.profile || this.profile;
      this.variant = catalog.variant || "";
      this.decoderVariants = catalog.decoder_variants || {};
      this.fields = catalog.fields;
      this.commands = catalog.commands;
      this._chooseField(this.fields[0]?.field || "");
      const care = ["621", "630", "641", "642"].map(id => "statistic:" + id);
      this.selection = new Set(care.every(id => this.fields.some(f => f.field === id)) ? care : []);
      this._poll();
      this._timer = setInterval(() => this._poll(), 2000);
    });
  }

  async _poll() {
    if (this._polling || this.paused || this.tab !== "trace" || !this.session) return;
    const generation = this._generation;
    this._polling = true;
    try {
      const data = await this._call("trace");
      if (generation !== this._generation || this.paused) return;
      this.rows = data.rows;
      this.dropped = data.dropped;
      this.layers = data.layers || [];
      const retained = new Set(this.rows.map(row => row.seq));
      this.checked = new Set([...this.checked].filter(id => retained.has(id)));
      this.requestUpdate();
    } catch (error) {
      if (generation === this._generation) this._serverError(error);
    } finally {
      if (generation === this._generation) this._polling = false;
    }
  }

  _chooseField(id) {
    this.field = id;
    const spec = this.fields.find(f => f.field === id);
    this.op = spec?.operations[0] || "";
    this.value = "";
    this._clearPreview();
  }
  _clearPreview(draft = null) {
    this._draft = draft;
    this._revision++;
    this.error = "";
    this.preview = null;
    this.result = null;
    this.requestUpdate();
  }

  _editHex(text) {
    this._clearPreview(text);
    const parsed = parseRequest(this.commands, this.fields, text);
    if (!parsed) return;
    this.field = parsed.field;
    this.op = parsed.operation;
    this.value = parsed.input;
  }

  _currentFrame() {
    if (this._draft != null && !parseRequest(this.commands, this.fields, this._draft)) return null;
    const field = this.fields.find(f => f.field === this.field);
    return requestFrame(this.commands, field, this.op, this.value);
  }

  _command(execute) {
    const frame = this._currentFrame();
    if (this.busy || !frame?.complete) return;
    const payload = {operation: this.op, field: this.field};
    if (this.op === "write_setting") {
      payload.value = frame.value;
      if (execute) {
        if (!this.preview?.confirmation || this.preview.encoded_hex !== frame.payload) return;
        payload.confirmation = this.preview.confirmation;
      }
    }
    const revision = this._revision;
    this.preview = null;
    this.result = null;
    this._run(() => this._call(execute ? "execute" : "preview", payload), data => {
      if (revision !== this._revision) return;
      if (execute) this.result = data;
      else if (data.command === frame.command && data.encoded_hex === frame.payload &&
               data.operation === payload.operation && data.field === payload.field &&
               data.value === frame.value) this.preview = data;
      else this.error = this._label("invalid_frame");
    });
  }

  _frameEditor(spec, frame) {
    const labels = [
      this._label(this.op),
      this._fieldTitle(spec),
      frame?.complete ? this._valueLabel(spec, frame.value, frame.value) : "—",
    ];
    const codes = [frame?.command, spec.register, frame?.value];
    return html`<div class="editor">
      <label>HEX · TX
        <input class="bytes" aria-label="HEX" maxlength="64" spellcheck="false" autocomplete="off"
          .value=${this._draft ?? frame?.hex ?? ""} aria-invalid=${String(!frame)}
          @input=${e => this._editHex(e.target.value)}>
      </label>
      <small>${this._label("frame_help")}</small>
      ${frame ? html`<div class="parts">${frame.parts.map((part, i) => html`
        <div class="part">
          <small>${part.offset} · ${part.type}</small>
          <code>${part.hex}</code>
          <span>${codes[i] ?? "—"} · ${labels[i]}</span>
        </div>`)}</div>` :
        html`<p role="alert">${this._label("invalid_frame")}</p>
          <button @click=${() => this._clearPreview()}>${this._t("common.cancel")}</button>
          <button @click=${() => {
            this.hex = this._draft || ""; this.layer = "application";
            this.decoded = null; this.tab = "decoder"; this.requestUpdate();
          }}>${this._label("decoder")}</button>`}
    </div>`;
  }

  _builder() {
    const spec = this.fields.find(f => f.field === this.field);
    if (!spec) return this._t("common.empty");
    const write = this.op === "write_setting";
    const frame = this._currentFrame();
    return html`
      <div class="controls">
      <label>${this._label("field")}<select .value=${this.field} @change=${e => this._chooseField(e.target.value)}>
        ${this.fields.map(f => html`<option value=${f.field} .selected=${f.field === this.field}>${f.register} · ${this._fieldTitle(f)}</option>`)}
      </select></label>
      <label>${this._label("operation")}<select @change=${e => {this.op = e.target.value; this._clearPreview();}}>
        ${spec.operations.map(op => html`<option value=${op} .selected=${op === this.op}>${this._label(op)}</option>`)}
      </select></label>
      ${write ? html`<label>${this._label("value")} ${spec.unit || ""}
        ${spec.options?.length ? html`<select @change=${e => {this.value = e.target.value; this._clearPreview();}}>
          <option value="" .selected=${this.value === ""}>—</option>
          ${spec.options.map(o => html`<option value=${o.value} .selected=${this.value === String(o.value)}>${o.value} · ${this._optionLabel(spec, o)}</option>`)}
        </select>` : html`<input type="number" step="1" min=${spec.min ?? nothing} max=${spec.max ?? nothing}
          .value=${this.value} @input=${e => {this.value = e.target.value; this._clearPreview();}}>`}
      </label>` : nothing}
      </div>
      ${this._frameEditor(spec, frame)}
      <button ?disabled=${!this.connected || !frame?.complete} @click=${() => this._command(false)}>${this._label("preview")}</button>
      ${this.preview ? html`
        ${write ? html`<p>${this._label("before_value")} · ${this._valueLabel(spec, this.preview.old_value, this.preview.old_value)}
          → ${this._label("after_value")} · ${this._valueLabel(spec, this.preview.value, this.preview.value)}</p>` : nothing}
        <details><summary>${this._label("details")}</summary><pre>${pretty(this.previewPublic())}</pre></details>
        <button class=${write ? "warning-button" : ""} ?disabled=${!this.connected} @click=${() => this._command(true)}>
          ${write ? this._label("confirm_write") : this._label("read")}
        </button>` : nothing}
      ${this.result ? html`<output>${this._statusLabel(this.result.status)}
        ${this.result.status === "read" ? this._valueLabel(spec, this.result.raw, this.result.value) :
          this.result.read_back != null ? this._valueLabel(spec, this.result.read_back, this.result.read_back) : nothing}</output>
        <details><summary>${this._label("details")}</summary><pre>${pretty(this.result)}</pre></details>
        ${["unknown_outcome", "acknowledged", "no_response", "timeout"].includes(this.result.status) ? html`<button ?disabled=${!this.connected} @click=${() => {
          this.op = spec.operations.find(op => op !== "write_setting");
          this._clearPreview(); this._command(true);
        }}>${this._label("read")}</button>` : nothing}` : nothing}`;
  }
  previewPublic() {
    const {confirmation, ...display} = this.preview;
    return display;
  }

  _inspect(row) {
    const input = {profile: row.profile, layer: row.layer, hex: row.hex};
    if (row.direction) input.direction = row.direction;
    if (row.variant) input.variant = row.variant;
    this._run(() => this._call("decode", input), data => {
      this.profile = row.profile; this.layer = row.layer; this.hex = row.hex;
      this.variant = row.variant || "";
      this.decoded = data; this.tab = "decoder";
    });
  }

  _toggle(set, key) {
    if (set.has(key)) set.delete(key);
    else set.add(key);
    this.requestUpdate();
  }

  _trace() {
    const journal = filterJournal(this.rows, this.hiddenTypes);
    const filter = this.filter.trim().toLowerCase();
    const visible = journal.visible.filter(row =>
      [row.direction, commandLabel(row.operation), row.operation, row.status, row.seq, row.value, row.hex]
        .join(" ").toLowerCase().includes(filter));
    return html`<div class="tools">
      <label>${this._label("filter")}<input type="search" .value=${this.filter}
        @input=${e => {this.filter = e.target.value; this.requestUpdate();}}></label>
      <button @click=${() => {this.paused = !this.paused; this.requestUpdate(); this._poll();}}>
        ${this._label(this.paused ? "resume" : "pause")}</button>
      <button ?disabled=${!this.checked.size} @click=${() => this._run(
        () => this._call("export", {ids: [...this.checked]}), data => { this.traceExport = data; }
      )}>${this._t("backup.export")}</button></div>
      <melitta-frame-filter .counts=${journal.counts} .choices=${journal.choices} .hiddenTypes=${this.hiddenTypes} .lang=${this.lang}
        @filter-change=${e => {this.hiddenTypes = e.detail; this.requestUpdate();}}></melitta-frame-filter>
      ${this.layers.length ? html`<small>${this._label("layer")} · ${this.layers.join(" / ")}</small>` : nothing}
      ${this.dropped ? html`<p>${this._label("dropped")} · ${this.dropped}</p>` : nothing}
      ${visible.length ? visible.slice().reverse().map(row => html`<div class="frame">
        <label><input type="checkbox" .checked=${this.checked.has(row.seq)} aria-label=${"#" + row.seq}
          @change=${() => {this._toggle(this.checked, row.seq); this.traceExport = null;}}>
          #${row.seq} · ${new Date(row.timestamp * 1000).toLocaleTimeString(this.lang)}</label>
        <span>${row.direction.toUpperCase()} · ${commandLabel(row.operation)} · ${row.layer} · ${row.operation === "HC" ?
          "#" + row.value + " · " + this._t("modal.type") + " " + row.recipe_type :
          row.length == null ? String(row.value ?? "—") : row.length + " B"} · ${row.status} · ${row.correlation}</span>
        ${row.hex ? html`<button class="bytes" @click=${() => this._inspect(row)}>${row.hex}</button>` : nothing}
        ${row.direction === "tx" && parseRequest(this.commands, this.fields, row.hex) ?
          html`<button @click=${() => {this.tab = "builder"; this._editHex(row.hex);}}>${this._label("builder")}</button>` : nothing}
      </div>`) : journal.total && !journal.visible.length ? nothing : html`<p>${this._t("diag.no_frames")}</p>`}
      ${this._exportView(this.traceExport, "ble-trace.json")}`;
  }

  _decode() {
    const data = {profile: this.profile, layer: this.layer, hex: this.hex};
    if (this.variant) data.variant = this.variant;
    this._run(() => this._call("decode", data), result => {this.decoded = result;});
  }
  _import(file) {
    if (!file) return;
    const generation = this._generation;
    this._run(async () => {
      if (file.size > MAX_IMPORT_BYTES) throw Error(this._label("limit") + " · 256 KiB");
      const text = new TextDecoder("utf-8", {fatal:true}).decode(await file.arrayBuffer());
      if (generation !== this._generation) return;
      return this._call("import", {text});
    }, result => {this.imported = result; this.decoded = null;});
  }
  _decoder() {
    return html`<div class="tools">
      <label>${this._t("diag.brand")}<select @change=${e => {
        [this.profile, this.variant] = e.target.value.split("/");
        this.decoded = null; this.requestUpdate();
      }}>
        ${["melitta","nivona"].map(brand => ["", ...(this.decoderVariants[brand] || [])].map(variant =>
          html`<option value=${brand + "/" + variant} .selected=${brand === this.profile && variant === this.variant}>
            ${variant ? brand + " · " + variant : brand}</option>`))}</select></label>
      <label>${this._label("layer")}<select @change=${e => {this.layer = e.target.value; this.decoded = null; this.requestUpdate();}}>
        ${["application","transport"].map(key => html`<option .selected=${key === this.layer}>${key}</option>`)}</select></label></div>
      <label>HEX<textarea spellcheck="false" maxlength="1024" .value=${this.hex}
        @input=${e => {this.hex = e.target.value; this.decoded = null; this.requestUpdate();}}></textarea></label>
      <button ?disabled=${!this.hex.trim()} @click=${this._decode}>${this._label("decode")}</button>
      <label>${this._t("backup.import")}<input type="file" accept=".json,application/json" @change=${e => this._import(e.target.files[0])}></label>
      ${this.imported?.rows.map(row => html`<button ?disabled=${!row.hex} @click=${() => this._inspect(row)}>#${row.seq} · ${row.operation}</button>`)}
      ${this.decoded ? html`<output>${this.decoded.status}</output>
        ${this.decoded.fields.map(f => html`<div class="frame"><b>${f.name}</b>
          <code>[${f.offset}…${f.offset + f.length}) · ${f.hex}</code>
          <span>${f.type} · ${f.value ?? "—"} ${f.unit || ""}
            ${f.interpretation != null ? html` · ${f.interpretation} ${f.interpretation_unit || ""}` : nothing}</span></div>`)}` : nothing}`;
  }

  _snapshot(slot) {
    this._run(() => this._call("snapshot", {fields: [...this.selection]}), data => {
      this[slot] = data; this.report = null;
    });
  }
  _snapshots() {
    const rows = compareSamples(this.before, this.after);
    return html`<div class="fields">
      ${this.fields.map(f => html`<label><input type="checkbox" .checked=${this.selection.has(f.field)}
        ?disabled=${this.selection.size >= 32 && !this.selection.has(f.field)}
        @change=${() => this._toggle(this.selection, f.field)}>${this._fieldTitle(f)} · ${f.register}</label>`)}
      </div><div class="tools">
        ${["before","after"].map(slot => html`<button ?disabled=${!this.selection.size} @click=${() => this._snapshot(slot)}>${this._label(slot)}</button>`)}
        <button ?disabled=${!rows.length} @click=${() => {
          this.report = {format:"ble-debug-snapshots",version:1,before:publicSnapshot(this.before),after:publicSnapshot(this.after)}; this.requestUpdate();
        }}>${this._t("backup.export")}</button>
      </div>
      ${rows.map(row => {
        const field = this.fields.find(item => item.field === row.field);
        return html`<div class="frame"><strong>${row.changed === true ? "Δ " : ""}${field ? this._fieldTitle(field) : (row.before ?? row.after).label} · ${row.field}</strong>
          ${["before", "after"].map(slot => {
            const sample = row[slot];
            return html`<span>${this._label(slot + "_value")} · ${sample ? html`
              ${this._valueLabel(field, sample.raw, sample.value)} · ${sample.source === "missing" ? "—" : sample.source.toUpperCase()}
              · ${this._statusLabel(sample.status)} · ${new Date(sample.at).toLocaleString(this.lang)}` : "—"}</span>`;
          })}
          <details><summary>${this._label("details")}</summary>
            <div>A · ${sampleText(row.before)}</div><div>B · ${sampleText(row.after)}</div></details>
        </div>`;
      })}
      ${this.report ? html`<label>${this._label("report")}<textarea readonly .value=${snapshotReport(this.before,this.after)}></textarea></label>` : nothing}
      ${this._exportView(this.report, "ble-snapshots.json")}`;
  }

  _exportView(data, filename) {
    if (!data) return nothing;
    return html`<pre>${pretty(data)}</pre><button @click=${() => {
      const url = URL.createObjectURL(new Blob([pretty(data)], {type:"application/json"}));
      const link = document.createElement("a");
      link.href = url; link.download = filename; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }}>${this._t("backup.snapshot_download")}</button>`;
  }

  render() {
    return html`<section><header><h3>${this._label("title")}</h3>
      <span>${this.model || this.brand} · ${this._t(this.connected ? "status.connected" : "status.disconnected")}</span></header>
      <p class="warning" role="note"><strong>⚠ ${this._label("warning")}</strong></p>
      ${this.error ? html`<p role="alert">${this.error}</p>` : nothing}
      ${this.session ? html`<div class="tools">
        ${["trace","builder","decoder","snapshots"].map(tab => html`<button aria-pressed=${String(this.tab === tab)} @click=${() => {this.tab = tab; this.requestUpdate(); this._poll();}}>${this._label(tab)}</button>`)}
        <button @click=${() => {this._leave(); this.requestUpdate();}}>${this._label("close")}</button>
      </div><fieldset ?disabled=${this.busy}>
        ${this.tab === "trace" ? this._trace() : this.tab === "builder" ? this._builder() : this.tab === "decoder" ? this._decoder() : this._snapshots()}
      </fieldset>` : html`<button ?disabled=${this.busy} @click=${this._start}>${this._label("open")}</button>`}
    </section>`;
  }

  static styles = css`
    :host {display:block;margin:16px 0;color:var(--primary-text-color)}
    section {border:1px solid var(--divider-color,#8886);border-radius:8px;padding:12px}
    header,.tools {display:flex;align-items:center;gap:8px;flex-wrap:wrap}
    header {justify-content:space-between} h3 {margin:0}
    .warning {background:#ffe5a0;color:#3a2600;border-inline-start:5px solid #ad5400;border-radius:4px;padding:12px}
    fieldset {border:0;padding:0;min-width:0;margin:12px 0 0}
    button,select,input,textarea {font:inherit;color:inherit;max-width:100%;box-sizing:border-box}
    button,select,input,textarea {background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#888);border-radius:4px;padding:6px}
    button {cursor:pointer} button:disabled {opacity:.55;cursor:default}
    button[aria-pressed=true] {border:2px solid var(--primary-color);font-weight:bold}
    label {display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:5px 0}
    textarea {width:100%;min-height:4em} .fields {max-height:14rem;overflow:auto}
    .frame {border-bottom:1px solid var(--divider-color,#8886);padding:6px 0;display:grid;gap:3px}
    .bytes,pre,code {font-family:monospace;text-align:start;overflow-wrap:anywhere;white-space:pre-wrap}
    .controls,.parts {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,165px),1fr));gap:10px}
    .controls label {display:grid;align-content:start;min-width:0}
    .controls select,.controls input {width:100%;min-width:0}
    .editor {margin:14px 0}
    .editor input {flex:1;min-width:min(100%,24ch);font-size:15px;letter-spacing:.03em}
    .editor small {color:var(--secondary-text-color,#777)}
    .parts {margin-top:12px}
    .part {display:grid;gap:7px;align-content:start;padding:10px;border-radius:6px;overflow-wrap:anywhere;
      background:var(--secondary-background-color,#8881);border-top:3px solid var(--primary-color,#1685bf)}
    .part:nth-child(2) {border-color:#239982}
    .part:nth-child(3) {border-color:#d59131}
    .part code {font-size:16px;font-weight:bold}
    .warning-button,output {display:block;margin-top:12px}
    pre {max-height:20em;overflow:auto}
    .warning-button {background:#ffcb70;color:#301c00}
    [role=alert] {color:var(--error-color,#b00020)}
  `;
}

if (!customElements.get("melitta-ble-debugger")) customElements.define("melitta-ble-debugger", MelittaBleDebugger);

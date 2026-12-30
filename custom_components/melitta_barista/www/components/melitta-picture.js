/** Compose the lock screen locally. Only an explicitly confirmed canvas leaves the browser. */
import { LitElement, html, css } from "../lit-base.js";
import { sharedStyles } from "../design-tokens.js";
import { t } from "../i18n/index.js";
import { labelFor } from "../i18n/server-strings.js";

class MelittaPicture extends LitElement {
  static get properties() {
    return {
      hass: {}, entryId: {}, display: {}, lang: {},
      _status: { state: true }, _photo: { state: true }, _zoom: { state: true },
      _confirm: { state: true }, _error: { state: true }, _pending: { state: true },
    };
  }

  constructor() {
    super();
    this._epoch = 0;
    this._selection = 0;
    this._zoom = 1;
  }

  _t(key) { return t(key.includes(".") ? key : `picture.${key}`, this.lang); }
  get _scope() {
    const user = this.hass?.user;
    return user?.is_admin && this.display && this.entryId
      ? JSON.stringify([user.id, this.entryId, this.display]) : "";
  }
  get _active() { return ["sending", "finishing"].includes(this._status?.state); }
  get _locked() { return this._active || this._pending || !!this._confirm; }
  get _canvas() { return this.shadowRoot?.querySelector("canvas"); }

  _reset() {
    clearTimeout(this._timer);
    this._epoch++;
    this._selection++;
    this._zoom = this._cover = 1;
    this._draftRevision = null;
    this._photo?.close();
    this._photo = this._confirm = this._status = this._error = this._drag = null;
    this._pending = false;
    this._key = null;
    if (this._canvas) this._canvas.width = this._canvas.width;
  }

  disconnectedCallback() {
    this._reset();
    super.disconnectedCallback();
  }

  updated() {
    if (!this.isConnected) return;
    if (this._key !== this._scope) {
      this._reset();
      this._key = this._scope;
      if (this._key) this._request("status", { inspect: !!this.display.toggle });
    }
  }

  async _request(action, fields = {}) {
    const scope = this._scope;
    if (!scope || scope !== this._key || this._pending) return;
    const write = action !== "status";
    if (write && !this._status) return;
    const epoch = ++this._epoch;
    clearTimeout(this._timer);
    this._pending = write;
    const guard = write ? { session: this._status.session, revision: this._status.revision } : {};
    const valid = () => this.isConnected && this._epoch === epoch && this._scope === scope;
    try {
      const result = await this.hass.callWS({
        type: `melitta_barista/flying_picture/${action}`, entry_id: this.entryId, ...guard, ...fields,
      });
      if (!valid()) return;
      if (result.session !== this._status?.session || result.revision !== this._status?.revision) {
        this._confirm = null;
      }
      if (write || this._error === "offline" || ["sending", "finishing"].includes(result.state)) {
        this._error = null;
      }
      this._status = result;
    } catch (e) {
      if (!valid()) return;
      this._confirm = null;
      this._error = ["invalid_image", "busy", "offline"].includes(e?.code) ? e.code : "failed";
      this._status = null;
    } finally {
      if (valid()) {
        this._pending = false;
        this._timer = setTimeout(() => this._request("status"), this._active ? 850 : 5000);
      }
    }
  }

  async _select(file) {
    if (!file || this._locked) return;
    const selection = ++this._selection;
    const scope = this._scope;
    try {
      if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 12 * 1024 ** 2) {
        throw new Error();
      }
      const photo = await createImageBitmap(file, { imageOrientation: "from-image" });
      if (selection !== this._selection || scope !== this._scope || this._locked) {
        photo.close();
        return;
      }
      if (Math.max(photo.width, photo.height) > 8192 || photo.width * photo.height > 20000000) {
        photo.close();
        throw new Error();
      }
      this._photo?.close();
      this._photo = photo;
      this._draftRevision = this._status?.revision;
      this._error = null;
      this._fit(false);
    } catch {
      if (selection === this._selection) this._error = "invalid_image";
    }
  }

  _fit(fill) {
    const w = this.display.width / this._photo.width;
    const h = this.display.height / this._photo.height;
    this._base = Math.min(1, w, h);
    this._cover = Math.max(w, h) / this._base;
    this._zoom = fill ? this._cover : 1;
    this._x = this._y = 0;
    this._draw();
  }

  _layout() {
    const width = Math.round(this._photo.width * this._base * this._zoom);
    const height = Math.round(this._photo.height * this._base * this._zoom);
    const offset = (space, shift) => Math.round(Math.max(Math.min(0, space), Math.min(Math.max(0, space), space / 2 + shift)));
    const x = offset(this.display.width - width, this._x);
    const y = offset(this.display.height - height, this._y);
    return { x, y, width, height };
  }

  _draw() {
    if (!this._photo || !this._canvas) return;
    const { x, y, width, height } = this._layout();
    this._x = x - (this.display.width - width) / 2;
    this._y = y - (this.display.height - height) / 2;
    const ctx = this._canvas.getContext("2d");
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, this.display.width, this.display.height);
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(this._photo, x, y, width, height);
  }

  _move(event) {
    if (this._locked || !this._photo) return;
    const shifts = { ArrowLeft: [-5, 0], ArrowRight: [5, 0], ArrowUp: [0, -5], ArrowDown: [0, 5] };
    if (event.type === "keydown") {
      if (!shifts[event.key]) return;
      event.preventDefault();
      const [x, y] = shifts[event.key];
      this._x += x;
      this._y += y;
    } else if (event.type === "pointerdown") {
      this._canvas.setPointerCapture(event.pointerId);
      this._drag = event;
      return;
    } else {
      if (!this._drag || !this._canvas.hasPointerCapture(event.pointerId)) return;
      const scale = this.display.width / this._canvas.getBoundingClientRect().width;
      this._x += (event.clientX - this._drag.clientX) * scale;
      this._y += (event.clientY - this._drag.clientY) * scale;
      this._drag = event;
    }
    this._draw();
  }

  _ask(action) {
    if (this._locked || !this._status || !this._scope) return;
    const { session, revision } = this._status;
    this._confirm = { action, session, revision, scope: this._scope };
  }

  _accept() {
    const proposal = this._confirm;
    this._confirm = null;
    if (!proposal || proposal.scope !== this._scope || proposal.session !== this._status?.session
        || proposal.revision !== this._status?.revision || this._active) return;
    if (proposal.action === "clear") return this._request("clear");
    if (this._photo) return this._request("start", { image: this._canvas.toDataURL("image/png").split(",")[1] });
  }

  _choose() { this.shadowRoot.querySelector("input[type=file]").click(); }

  _feedback() {
    const s = this._status;
    if (!this._error && !this._active && (this._confirm || this._draftRevision === s?.revision)) return "";
    const failure = this._error || s?.error;
    if (failure === "fill_beans") {
      return html`<p role="alert">${labelFor("status.info_message.FILL_BEANS", null, "FILL_BEANS")}</p>`;
    }
    const code = failure === "offline" ? "status.disconnected"
      : failure === "activation" && s?.delivered ? "activation"
      : ["invalid_image", "busy", "cancelled"].includes(failure) ? failure : "failed";
    if (failure === "cancelled") return html`<p role="status">${this._t(code)}</p>`;
    if (failure) return html`<p role="alert">${this._t(code)}</p>`;
    if (!s || s.state === "idle") return "";
    return html`<div role="status">
      <div class="line"><strong>${this._t(s.state)}</strong><span>${s.size ? `${(s.size / 1024).toFixed(1)} KiB · ` : ""}${s.percent}%</span></div>
      <progress max="100" .value=${s.percent}></progress>
      ${s.state === "sending" ? html`<button ?disabled=${this._pending} @click=${() => this._request("cancel")}>
        ${this._t("common.cancel")}</button>` : ""}
    </div>`;
  }

  _tools() {
    const disabled = this._locked || !this._photo;
    return html`
      <button class="choose" ?disabled=${this._locked} @click=${this._choose}>
        <ha-icon icon="mdi:image-plus-outline"></ha-icon>${this._t("choose")}
      </button>
      <div class="pair">
        <button ?disabled=${disabled} @click=${() => this._fit(false)}>${this._t("fit")}</button>
        <button ?disabled=${disabled} @click=${() => this._fit(true)}>${this._t("fill")}</button>
      </div>
      <label class="line" for="zoom">${this._t("zoom")}<output>${Math.round(this._zoom * 100)}%</output></label>
      <input id="zoom" type="range" min="1" max=${Math.max(4, (this._cover || 1) * 1.5)} step="0.01"
        .value=${String(this._zoom)} ?disabled=${disabled}
        @input=${e => { this._zoom = e.target.valueAsNumber; this._draw(); }}>
      ${this.display.toggle ? html`
        <label class="line switch">${this._t("system.subtabs.picture")}
          <input type="checkbox" role="switch" .checked=${!!this._status?.enabled}
            .indeterminate=${this._status?.enabled == null}
            ?disabled=${this._locked || !this._status}
            @click=${e => { e.preventDefault(); this._request("toggle", { enabled: !this._status?.enabled }); }}>
        </label>` : ""}
      ${this._confirm ? html`
        <div class="confirm" role="alert">${this._t(this._confirm.action === "clear" ? "erase" : "replace")}
          <div class="pair">
            <button @click=${() => { this._confirm = null; }}>${this._t("common.cancel")}</button>
            <button class="primary" @click=${this._accept}>${this._t("common.confirm")}</button>
          </div>
        </div>` : html`
        <button class="primary" ?disabled=${disabled || !this._status} @click=${() => this._ask("start")}>
          ${this._t("upload")}</button>
        <button class="delete" ?disabled=${this._locked || !this._status} @click=${() => this._ask("clear")}>
          ${this._t("common.delete")}</button>`}
    `;
  }

  render() {
    if (!this._scope) return "";
    const { width, height } = this.display;
    return html`
      <section>
        <div class="preview">
          <div class="line title"><strong>Flying Picture</strong><span>${width} × ${height} px</span></div>
          <div class="bezel" @dragover=${e => e.preventDefault()}
              @drop=${e => { e.preventDefault(); this._select(e.dataTransfer.files[0]); }}>
            <canvas width=${width} height=${height} tabindex=${this._photo ? 0 : -1}
              aria-label=${this._t("move")} @pointerdown=${this._move} @pointermove=${this._move}
              @lostpointercapture=${() => { this._drag = null; }} @keydown=${this._move}></canvas>
            ${this._photo ? "" : html`<button class="drop" ?disabled=${this._locked} @click=${this._choose}>
              <svg viewBox="0 0 64 48" width="64" fill="none" stroke="currentColor"
                  stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M43 5H9a5 5 0 0 0-5 5v27a5 5 0 0 0 5 5h40a5 5 0 0 0 5-5V23"/>
                <circle cx="18" cy="17" r="4"/><path d="m5 36 13-9 10 5 12-14 14 15M54 2v14m-7-7h14"/>
              </svg>
              <strong>${this._t("choose")}</strong><small>JPG · PNG · WEBP</small>
            </button>`}
          </div>
          ${this._locked ? "" : html`<p>${this._photo ? this._t("move") : "12 MiB · 20 MP · 8192 px"}</p>`}
          ${this._feedback()}
        </div>
        <div class="tools">
          <input type="file" accept="image/png,image/jpeg,image/webp" hidden
            @change=${e => { this._select(e.target.files[0]); e.target.value = ""; }}>
          ${this._tools()}
        </div>
      </section>`;
  }

  static get styles() {
    return [sharedStyles, css`
      :host { display:block; container-type:inline-size; color:var(--primary-text-color); }
      * { box-sizing:border-box; }
      section { display:grid; grid-template-columns:minmax(0, 1fr) minmax(230px, 32%); gap:clamp(20px,4cqw,42px);
        align-items:center; max-width:1100px; margin:auto; padding:clamp(14px,3cqw,32px);
        border:1px solid var(--divider-color); border-radius:var(--ha-card-border-radius,16px);
        background:var(--card-background-color); }
      .line, .pair { display:flex; align-items:center; justify-content:space-between; gap:10px; }
      .line { font-size:14px; font-variant-numeric:tabular-nums; }
      .title { margin-bottom:16px; }
      .title strong { font-size:20px; letter-spacing:-.4px; font-weight:550; }
      span, output, p { font-size:13px; color:var(--secondary-text-color); }
      p { text-align:center; line-height:1.55; margin:14px 0 0; }
      .bezel { position:relative; border-radius:18px; padding:10px; width:100%;
        background:linear-gradient(140deg,#444849,#121416 30%,#272a2b 82%,#141515);
        box-shadow:inset 0 1px 2px #ffffff57,0 6px 12px -6px #0006; }
      canvas { width:100%; display:block; background:black; cursor:grab; border-radius:9px; touch-action:none; }
      canvas:active { cursor:grabbing; }
      .tools { min-width:0; display:grid; gap:12px; }
      button { min-height:42px; padding:8px 12px; font:inherit; font-size:14px; font-weight:500;
        border:1px solid var(--divider-color); border-radius:10px; background:transparent;
        color:var(--primary-text-color); cursor:pointer; overflow-wrap:anywhere; }
      .pair button { flex:1; }
      .choose { display:flex; align-items:center; gap:10px; justify-content:center; }
      button:disabled { opacity:.45; cursor:default; }
      button:hover:enabled { border-color:var(--primary-color); }
      :focus-visible { outline:2px solid var(--primary-color); outline-offset:3px; }
      .primary { color:var(--text-primary-color,#fff); background:var(--primary-color); border-color:transparent; }
      .delete { color:var(--secondary-text-color); border-color:transparent; }
      .drop { position:absolute; inset:10px; display:flex; flex-direction:column; gap:9px;
        justify-content:center; align-items:center; background:radial-gradient(ellipse at 40% -20%,#363835,#111313 78%);
        color:#f8f6f1; border:1px solid #ffffff0f; }
      .drop svg { color:#e4bb88; width:clamp(36px,7cqw,62px); }
      .drop small { letter-spacing:1px; color:#bdbfbe; }
      [role=status] { margin-top:16px; }
      progress, input { margin:0; width:100%; accent-color:var(--primary-color); cursor:pointer; }
      progress { margin:8px 0; cursor:auto; }
      .switch { padding:12px 0; border-top:1px solid var(--divider-color); cursor:pointer; }
      input[type=checkbox] { appearance:none; width:40px; height:24px; padding:3px; border-radius:14px;
        background:var(--secondary-text-color); }
      input[type=checkbox]::before { content:""; display:block; width:18px; height:18px;
        border-radius:50%; background:var(--card-background-color); }
      input:checked { background:var(--primary-color); }
      input:checked::before { transform:translateX(16px); }
      input:indeterminate::before { transform:translateX(8px); }
      input:disabled { opacity:.55; cursor:default; }
      .confirm { padding-top:14px; border-top:1px solid var(--divider-color); line-height:1.5; font-size:14px; }
      .confirm .pair { margin-top:12px; }
      p[role=alert] { color:var(--error-color); }
      @container (max-width:660px) {
        section { grid-template-columns: minmax(0,1fr); gap:18px; }
        .title strong { font-size:17px; }
        .bezel { padding:7px; border-radius:14px; }
        .drop { inset:7px; }
      }
    `];
  }
}

if (!customElements.get("melitta-picture")) customElements.define("melitta-picture", MelittaPicture);

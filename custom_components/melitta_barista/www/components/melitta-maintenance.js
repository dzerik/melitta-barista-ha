/** Machine-scoped care reminders and verified maintenance buttons. */
import { LitElement, html, css } from "../lit-base.js";
import { t } from "../i18n/index.js";
import { labelFor } from "../i18n/server-strings.js";

class MelittaMaintenance extends LitElement {
  static properties = {
    hass: { attribute: false }, entryId: { type: String }, lang: { type: String },
    contract: { attribute: false }, serverStrings: { attribute: false },
    noticesOnly: { type: Boolean, attribute: "notices-only" }, _busy: { state: true }, _error: { state: true },
  };

  _view() {
    const buttons = new Map(), due = new Set(), notices = new Set();
    let connected = false;
    for (const entity of Object.values(this.hass?.states ?? {})) {
      const a = entity.attributes;
      if (a.contract_version && a.entry_id === this.entryId && a.connected === true) connected = true;
      if (!this.entryId || (a.maintenance_entry_id !== this.entryId && a.reading_entry_id !== this.entryId)) continue;
      if (entity.state === "unavailable") continue;
      if (entity.entity_id.startsWith("button.") && a.maintenance_action) buttons.set(a.maintenance_action, entity);
      if (entity.state === "unknown") continue;
      if (a.care_action_due) due.add(a.care_action_due);
      for (const token of Array.isArray(a.info_messages) ? a.info_messages : []) notices.add(labelFor(`status.info_message.${token}`, null, token));
      if (a.care_action_due && a.last_read) notices.add(a.friendly_name || entity.entity_id);
    }
    const actions = this.entryId && this.contract?.entry_id === this.entryId && Array.isArray(this.contract.actions)
      ? this.contract.actions : [];
    return { connected, buttons, due, notices, actions: actions.filter(a =>
      a.available && a.invocation?.kind === "button" &&
      (["cleaning", "filter"].includes(a.group) || a.action === "evaporating")) };
  }

  async _press(action) {
    const view = this._view();
    const target = view.buttons.get(action);
    if (!view.connected || !target || this._busy || !view.actions.some(a => a.action === action)) return;
    const entryId = this.entryId;
    this._busy = true;
    this._error = "";
    const dialog = document.createElement("melitta-confirm");
    document.body.appendChild(dialog);
    try {
      const label = labelFor(`actions.${action}.label`, target.attributes.friendly_name, action);
      const confirmed = await dialog.ask({ title: label, message: target.attributes.friendly_name || label,
        confirmLabel: t("common.confirm", this.lang), cancelLabel: t("common.cancel", this.lang) });
      const now = this._view();
      if (confirmed && this.isConnected && this.entryId === entryId && now.connected &&
          now.buttons.get(action)?.entity_id === target.entity_id && now.actions.some(a => a.action === action)) {
        await this.hass.callService("button", "press", { entity_id: target.entity_id });
      }
    } catch (error) {
      if (this.entryId === entryId) this._error = error.message || String(error);
    } finally {
      dialog.remove();
      this._busy = false;
    }
  }

  render() {
    const { connected, buttons, due, notices, actions } = this._view();
    const alerts = connected ? [...notices].map(label => html`<p role="status"><ha-icon icon="mdi:alert-circle-outline"></ha-icon> ${label}</p>`) : "";
    if (this.noticesOnly) return html`${alerts}`;
    return html`
      <h2>${t("system.subtabs.maintenance", this.lang)}</h2>
      ${alerts}
      ${!connected ? html`<p>${t("status.disconnected", this.lang)}</p>` : ""}
      ${connected && !actions.length ? html`<p>${t("common.empty", this.lang)}</p>` : ""}
      ${actions.map(a => html`<button ?disabled=${!connected || !buttons.has(a.action) || this._busy}
        class=${due.has(a.action) && connected ? "due" : ""} @click=${() => this._press(a.action)}>
        <ha-icon .icon=${due.has(a.action) && connected ? "mdi:alert-circle-outline" : a.icon}></ha-icon>
        ${labelFor(`actions.${a.action}.label`, buttons.get(a.action)?.attributes.friendly_name, a.action)}
      </button>`)}
      ${this._error ? html`<p role="alert">${this._error}</p>` : ""}
    `;
  }

  static styles = css`
    :host { display:block; } h2 { font-size:1.15rem; }
    button { font:inherit; border:1px solid var(--divider-color); border-radius:8px; padding:10px;
      background:var(--card-background-color); color:var(--primary-text-color); margin:0 6px 6px 0; cursor:pointer; }
    button:disabled { opacity:.5; cursor:default; } .due, [role=status] ha-icon { color:var(--warning-color,#d78b00); }
    button.due { border-color:currentColor; } ha-icon { --mdc-icon-size:19px; }
  `;
}
if (!customElements.get("melitta-maintenance")) customElements.define("melitta-maintenance", MelittaMaintenance);

import { LitElement, html, css, nothing } from "../lit-base.js";
import { t } from "../i18n/index.js";

class MelittaFrameFilter extends LitElement {
  static properties = {
    lang: {}, counts: {attribute: false}, choices: {attribute: false}, hiddenTypes: {attribute: false},
  };

  _change(key) {
    const next = new Set(this.hiddenTypes);
    if (!key) next.clear();
    else if (next.has(key)) next.delete(key);
    else next.add(key);
    this.dispatchEvent(new CustomEvent("filter-change", {detail:next}));
  }

  render() {
    if (!this.counts?.length) return nothing;
    const label = t("debug.hide_frames", this.lang || "en");
    const choose = t("debug.choose_frame", this.lang || "en");
    return html`<div role="group" aria-label=${label}>
      <span>${label}</span>
      ${this.counts.map(([key, count]) => html`
        <button type="button" aria-pressed=${String(this.hiddenTypes.has(key))}
          aria-label=${label + " " + key} @click=${() => this._change(key)}>
          <b>${key}</b> <span>×${count}</span>
        </button>`)}
      ${this.choices?.length ? html`<select aria-label=${choose} @change=${e => {
        const key = e.target.value;
        e.target.selectedIndex = 0;
        if (key) this._change(key);
      }}>
        <option value="">${choose}</option>
        ${this.choices.map(([key,count]) => html`<option value=${key} ?disabled=${this.hiddenTypes.has(key)}>
          ${key} ×${count}</option>`)}
      </select>` : nothing}
      ${this.hiddenTypes.size ? html`<button class="reset" type="button"
        @click=${() => this._change()}>${t("debug.show_all", this.lang || "en")}</button>` : nothing}
    </div>`;
  }

  static styles = css`
    :host {display:block;flex:none}
    div {display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:10px;font-size:12px;
      color:var(--secondary-text-color);max-height:18dvh;overflow:auto}
    button,select {display:inline-flex;align-items:center;gap:5px;min-height:30px;font:inherit;cursor:pointer;
      color:var(--primary-text-color);padding:4px 8px;border:1px solid var(--divider-color,#8886);
      border-radius:7px;background:transparent;max-width:100%}
    select {width:fit-content;max-width:min(100%, 16em);field-sizing:content}
    option {background:var(--card-background-color,#fff);color:var(--primary-text-color,#202020)}
    b {overflow-wrap:anywhere;font-weight:600}
    button span {font-variant-numeric:tabular-nums;color:var(--secondary-text-color)}
    button:hover,button[aria-pressed=true] {border-color:var(--primary-color)}
    button[aria-pressed=true] {background:color-mix(in srgb,var(--primary-color) 10%,transparent)}
    button[aria-pressed=true] b {color:var(--primary-color);text-decoration:line-through}
    .reset {color:var(--primary-color);border-color:transparent}
  `;
}

if (!customElements.get("melitta-frame-filter")) customElements.define("melitta-frame-filter", MelittaFrameFilter);

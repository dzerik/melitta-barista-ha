/**
 * DirectKey profile recipe editor.
 *
 * Pulls the live recipe caches via `melitta_barista/recipes/list` and lets
 * the user edit the machine's per-profile DirectKey recipes:
 *   - profile selector (real profile names, "Profile N" fallback),
 *   - grid of the 7 DirectKey categories as cards (name + drink icon),
 *   - modal edit form for component 1 / component 2 (process, intensity,
 *     aroma, temperature, shots, portion), Save via the existing
 *     `melitta_barista.save_directkey` HA service,
 *   - per-recipe reset-to-default via `melitta_barista.reset_recipe`.
 *
 * Form option lists and portion clamps come from the UI Contract document
 * (`.contract` property fed by the panel shell's single contract fetch)
 * with the §6.1.5 three-tier fallback per parameter: the v2 `parameters`
 * catalog → the v1 `vocabularies.freestyle` / `limits.portion_ml` blocks
 * → hardcoded fallbacks matching the service schema defaults. Option and
 * DirectKey category labels prefer server-served strings
 * (`values.<family>.<token>` / `values.directkey_category.<token>`,
 * §6.3.5) over the panel bundle. Since 0.93 (UI Contract v3): row
 * category identity is the served `category` token (§9.3.4 — no BLE
 * slot-id math here), and empty-slot component defaults come from the
 * `save_directkey` action-catalog entry's introspected params (§9.3.5).
 * Editing is disabled gracefully while the machine is disconnected; the
 * base-recipe table stays available as a collapsed read-only reference.
 */

import { LitElement, html, css } from "../lit-base.js";
import { t } from "../i18n/index.js";
import { displayNameFor, labelFor } from "../i18n/server-strings.js";
import { panelStateKey, readPanelState, writePanelState } from "../panel-state.js";
import "./melitta-confirm.js";
import "./ui/melitta-drink-icon.js";

/**
 * Fallback DirectKey category tokens, index-aligned with the enum order.
 * Since 0.93 every `recipes/list` DirectKey row carries its own
 * `category` token (UI Contract §9.3.4) — this array is only the
 * positional tier-2 fixture for a row without one (§5.3.6). The BLE
 * slot-id math this file used to duplicate is gone: the server derives
 * the token.
 */
const DIRECTKEY_CATEGORIES = [
  "espresso", "cafe_creme", "cappuccino", "latte_macchiato",
  "milk_froth", "milk", "water",
];

/**
 * Fallback freestyle vocabularies matching the save_directkey service
 * schema — used when the UI Contract document is unavailable (older
 * backend, pre-handshake machine).
 */
const FALLBACK_FREESTYLE = {
  process: ["none", "coffee", "milk", "water"],
  intensity: ["very_mild", "mild", "medium", "strong", "very_strong"],
  aroma: ["standard", "intense"],
  temperature: ["cold", "normal", "high"],
  shots: ["none", "one", "two", "three"],
  milk_mode: ["warm_milk", "milk_froth"],
  blend: ["hopper_1"],
};

/** Fallback portion clamps matching the service schema defaults. */
const FALLBACK_PORTION_LIMITS = {
  c1: { min: 5, max: 250, step: 5 },
  c2: { min: 0, max: 250, step: 5 },
};

// recipes/list returns the numeric hopper selection, including machine default (0).
const FREESTYLE_HOPPERS = [undefined, "hopper_1", "hopper_2"];

/**
 * Fallback component defaults for empty slots, mirroring the service
 * schema. Tier 2 only (§5.3.6): the live defaults come from the
 * `save_directkey` action-catalog entry's introspected params (§9.3.5)
 * via `_componentDefaults()`.
 */
const FALLBACK_DEFAULT_C1 = {
  process: "coffee", intensity: "medium", aroma: "standard",
  temperature: "normal", shots: "one", portion_ml: 40,
};
const FALLBACK_DEFAULT_C2 = {
  process: "none", intensity: "medium", aroma: "standard",
  temperature: "normal", shots: "none", portion_ml: 0,
};

class MelittaRecipes extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      entryId: { type: String },
      lang: { type: String },
      contract: { attribute: false },
      serverStrings: { attribute: false },
      _data: { type: Object },
      _status: { type: Object },
      _profileId: { state: true },
      _editing: { state: true },
      _busy: { state: true },
      _error: { type: String },
      _loading: { type: Boolean },
    };
  }

  constructor() {
    super();
    this.contract = null;
    this.serverStrings = null;
    this._data = null;
    this._status = null;
    this._profileId = null;
    this._editing = null;
    this._busy = false;
    this._error = "";
    this._loading = false;
    this._preferencesKey = null;
    this._scopeVersion = 0;
    this._loadRequest = 0;
    this._loadedEntry = null;
  }

  _restorePreferences() {
    const key = this.entryId ? panelStateKey(this.hass, "recipes", this.entryId) : null;
    if (key === this._preferencesKey && this.entryId === this._loadedEntry) return false;
    this._preferencesKey = key;
    this._loadedEntry = this.entryId;
    this._scopeVersion++;
    const saved = readPanelState(key);
    this._profileId = Number.isInteger(saved?.profile) ? saved.profile : null;
    this._data = null;
    this._status = null;
    this._editing = null;
    this._error = "";
    this._busy = false;
    return true;
  }

  _savePreferences() {
    if (this._profile()) writePanelState(this._preferencesKey, { profile: this._profileId });
  }

  _t(key, params) {
    return t(key, this.lang || "en", params);
  }

  connectedCallback() {
    super.connectedCallback();
    this._load();
  }

  updated(changedProps) {
    const changedScope = this._restorePreferences();
    if (changedScope || (changedProps.has("entryId") && this.entryId)) this._load();
    if (changedProps.has("_profileId")) this._savePreferences();
  }

  /** Fetch the recipe caches and a status snapshot (connection, profile). */
  async _load() {
    if (!this.hass || !this.entryId) return;
    this._restorePreferences();
    const entryId = this.entryId;
    const scope = this._scopeVersion;
    const request = ++this._loadRequest;
    const current = () => entryId === this.entryId && scope === this._scopeVersion
      && request === this._loadRequest;
    this._loading = true;
    try {
      const [data, status] = await Promise.all([
        this.hass.callWS({
          type: "melitta_barista/recipes/list",
          entry_id: this.entryId,
        }),
        this.hass.callWS({
          type: "melitta_barista/status",
          entry_id: this.entryId,
        }),
      ]);
      if (!current()) return;
      this._data = data;
      this._status = status;
      this._error = "";
      this._pickDefaultProfile();
      this._savePreferences();
    } catch (e) {
      if (!current()) return;
      this._error = e.message || String(e);
    } finally {
      if (current()) this._loading = false;
    }
  }

  _profiles() {
    return this._data?.directkey || [];
  }

  _profile() {
    return this._profiles().find((p) => p.profile_id === this._profileId) || null;
  }

  /** Keep the selection; else prefer the machine's active profile. */
  _pickDefaultProfile() {
    const profiles = this._profiles();
    if (!profiles.length) return; // Cache may still be warming after HA startup.
    if (profiles.some((p) => p.profile_id === this._profileId)) return;
    const active = this._status?.active_profile;
    const match = profiles.find((p) => p.profile_id === active);
    this._profileId = (match || profiles[0])?.profile_id ?? null;
  }

  _connected() {
    return Boolean(this._status?.connected);
  }

  // ── contract-driven vocabularies & limits ──────────────────────────

  /**
   * Enum descriptor from the v2 `parameters` catalog for a freestyle
   * family, or null when the catalog is absent / the descriptor has an
   * unknown kind or a scope without "freestyle" (UI Contract §6.1.5 —
   * such parameters fall back tier by tier, never error).
   */
  _enumParameter(key) {
    const desc = this.contract?.parameters?.[key];
    if (!desc || typeof desc !== "object" || desc.kind !== "enum") return null;
    if (Array.isArray(desc.scope) && !desc.scope.includes("freestyle")) {
      return null;
    }
    return Array.isArray(desc.tokens) && desc.tokens.length ? desc : null;
  }

  /**
   * Freestyle token list with the §6.1.5 three-tier fallback:
   * `parameters.<family>.tokens` → `vocabularies.freestyle.<family>` →
   * hardcoded service-schema defaults.
   */
  _vocab(key) {
    const desc = this._enumParameter(key);
    if (desc) return desc.tokens;
    const list = this.contract?.vocabularies?.freestyle?.[key];
    return Array.isArray(list) && list.length ? list : FALLBACK_FREESTYLE[key];
  }

  /**
   * Portion clamps ({min,max,step}) for "c1"/"c2" with the §6.1.5
   * three-tier fallback: `parameters.portion_ml.<comp>` →
   * `limits.portion_ml.<comp>` → service-schema defaults.
   */
  _portionLimits(comp) {
    const range = this.contract?.parameters?.portion_ml;
    if (
      range && typeof range === "object" && range.kind === "range"
      && range.per_component && range[comp] && typeof range[comp] === "object"
    ) {
      return range[comp];
    }
    const limits = this.contract?.limits?.portion_ml?.[comp];
    return limits && typeof limits === "object"
      ? limits
      : FALLBACK_PORTION_LIMITS[comp];
  }

  /** Smallest amount an active component dispenses; an active c2 shares the c1 minimum. */
  _firstPortion(comp) {
    const { min, step } = { ...FALLBACK_PORTION_LIMITS[comp], ...this._portionLimits(comp) };
    if (min > 0 || comp === "c1") return min || step;
    const floor = { ...FALLBACK_PORTION_LIMITS.c1, ...this._portionLimits("c1") }.min;
    return Math.max(1, Math.ceil(floor / step)) * step;
  }

  /** Show the expected pour while retaining the stored amount for unrelated edits. */
  _raisePortion(form, comp) {
    const first = this._firstPortion(comp);
    return form.process !== "none" && form.portion_ml > 0 && form.portion_ml < first
      ? { ...form, storedPortion: form.portion_ml, portion_ml: first } : form;
  }

  /** Clamp + step-snap a portion value against the contract limits. */
  _clampPortion(value, comp) {
    const { min, max, step } = { ...FALLBACK_PORTION_LIMITS[comp], ...this._portionLimits(comp) };
    let v = Number(value);
    if (!Number.isFinite(v)) v = min;
    const last = min + Math.floor((max - min) / step) * step;
    v = min + Math.round((v - min) / step) * step;
    v = Math.min(last, Math.max(min, v));
    return comp === "c2" && this._editing?.c2?.process !== "none"
      ? Math.max(this._firstPortion(comp), v) : v;
  }

  /**
   * Introspected params of the `save_directkey` action-catalog entry
   * (UI Contract §9.3.5), or null when the contract/catalog/entry is
   * absent (pre-handshake, older backend) — graceful absence per §9.0.4.
   */
  _saveDirectkeyParams() {
    const actions = this.contract?.actions;
    if (!Array.isArray(actions)) return null;
    const entry = actions.find(
      (a) => a && typeof a === "object" && a.action === "save_directkey",
    );
    const params = entry?.invocation?.params;
    return Array.isArray(params) ? params : null;
  }

  /**
   * Default component values ("c1"/"c2") for empty slots, from the
   * `save_directkey` catalog entry's introspected param defaults
   * (§9.3.5 — the DEFAULT_C1/C2 hand-copy is dead) with the hardcoded
   * service-schema mirror as the §5.3.6 fallback tier.
   */
  _componentDefaults(slot) {
    const n = slot === "c2" ? "2" : "1";
    const fallback = slot === "c2" ? FALLBACK_DEFAULT_C2 : FALLBACK_DEFAULT_C1;
    const params = this._saveDirectkeyParams();
    if (!params) return fallback;
    const fields = {
      [`process${n}`]: "process",
      [`intensity${n}`]: "intensity",
      [`aroma${n}`]: "aroma",
      [`temperature${n}`]: "temperature",
      [`shots${n}`]: "shots",
      [`portion${n}_ml`]: "portion_ml",
    };
    const defaults = { ...fallback };
    for (const param of params) {
      const field = fields[param?.name];
      if (field && param.default !== undefined && param.default !== null) {
        defaults[field] = param.default;
      }
    }
    return defaults;
  }

  // ── labels ─────────────────────────────────────────────────────────

  /**
   * DirectKey category token for a recipe row: the served `category`
   * field (§9.3.4 — the server derives it from the enum) with the
   * positional fixture as fallback for rows without one.
   */
  _categoryToken(recipe, index) {
    if (typeof recipe?.category === "string" && recipe.category) {
      return recipe.category;
    }
    return DIRECTKEY_CATEGORIES[index] || null;
  }

  /**
   * DirectKey category label (§6.3.5): server string
   * `values.directkey_category.<token>` → panel bundle
   * (`recipes.cat.<token>`) → provided fallback / raw token.
   */
  _categoryLabel(token, fallback) {
    const key = `recipes.cat.${token}`;
    const value = this._t(key);
    const bundled = value === key ? (fallback || token) : value;
    return labelFor(`values.directkey_category.${token}`, bundled, token);
  }

  /** Resolve the cached drink identity without changing the DirectKey target. */
  _recipeLabel(recipe, index) {
    const identity = recipe?.configured_recipe;
    if (identity && typeof identity === "object" && !Array.isArray(identity)
        && Number.isInteger(identity.type) && identity.type >= 0 && identity.type < 24
        && typeof identity.name === "string" && identity.name.trim()
        && typeof identity.name_key === "string" && /^[a-z][a-z0-9_]*$/.test(identity.name_key)) {
      return labelFor(`recipes.name.${identity.name_key}`, identity.name, identity.name_key);
    }
    return this._categoryLabel(this._categoryToken(recipe, index), recipe?.name);
  }

  /**
   * Family-scoped label for a vocabulary token (§6.3.5): server string
   * `values.<family>.<token>` → panel bundle (`recipes.opt.<token>`) →
   * humanized token.
   */
  _optionLabel(family, token) {
    const key = `recipes.opt.${token}`;
    const value = this._t(key);
    return displayNameFor(family, token, value === key ? null : value);
  }

  // ── service plumbing ───────────────────────────────────────────────

  /**
   * Entity id of a button belonging to this machine, for entity-targeted
   * services. Prefers device-registry scoping to the active config entry;
   * falls back to the brew wizard's suffix convention.
   */
  _findServiceEntity(requireSelectedEntry = false) {
    const states = this.hass?.states || {};
    const entities = this.hass?.entities || {};
    const devices = this.hass?.devices || {};
    const buttons = Object.keys(states).filter((id) => id.startsWith("button."));
    const scoped = buttons.find((id) => {
      const device = devices[entities[id]?.device_id];
      const entity = entities[id];
      if (entity?.platform && entity.platform !== "melitta_barista") return false;
      return entity?.config_entry_id
        ? entity.config_entry_id === this.entryId
        : Boolean(device?.config_entries?.includes?.(this.entryId));
    });
    if (scoped) return scoped;
    if (requireSelectedEntry) return null;
    const ids = buttons.filter((id) => id.endsWith("confirm_prompt"));
    if (ids.length <= 1) return ids[0] || null;
    return ids.find((id) => entities[id]?.platform === "melitta_barista") || ids[0];
  }

  /** Surface a toast via the panel shell's shared <melitta-toast>. */
  _showToast(message, kind = "success") {
    const toast = document.querySelector("melitta-panel")
      ?.renderRoot?.querySelector?.("#toast")
      || document.querySelector("melitta-toast");
    toast?.show?.(message, kind);
  }

  /** Open <melitta-confirm> and await user decision. */
  async _confirmReset() {
    let dialog = this.renderRoot.querySelector("melitta-confirm");
    if (!dialog) {
      dialog = document.createElement("melitta-confirm");
      this.renderRoot.appendChild(dialog);
    }
    return dialog.ask({
      title: this._t("recipes.reset_confirm_title"),
      message: this._t("recipes.reset_confirm"),
      confirmLabel: this._t("recipes.reset_default"),
      cancelLabel: this._t("common.cancel"),
      destructive: true,
    });
  }

  // ── editing ────────────────────────────────────────────────────────

  _componentForm(comp, defaults) {
    const src = comp && typeof comp === "object" ? comp : {};
    return {
      process: src.process || defaults.process,
      intensity: src.intensity || defaults.intensity,
      aroma: src.aroma || defaults.aroma,
      temperature: src.temperature || defaults.temperature,
      shots: src.shots || defaults.shots,
      portion_ml: Number.isFinite(Number(src.portion_ml))
        ? Number(src.portion_ml)
        : defaults.portion_ml,
    };
  }

  _openEditor(recipe, index) {
    if (!this._connected()) return;
    const category = this._categoryToken(recipe, index);
    if (!category) return;
    const components = recipe?.components || [];
    this._editing = {
      category,
      recipeId: recipe?.id ?? null,
      name: recipe?.name || this._categoryLabel(category),
      configured_recipe: recipe?.configured_recipe || null,
      icon: recipe?.icon || null,
      empty: !components[0],
      c1: this._raisePortion(this._componentForm(components[0], this._componentDefaults("c1")), "c1"),
      c2: this._raisePortion(this._componentForm(components[1], this._componentDefaults("c2")), "c2"),
    };
  }

  _closeEditor() {
    this._editing = null;
  }

  _updateComponent(slot, key, value) {
    if (!this._editing) return;
    const next = { ...this._editing[slot], [key]: value };
    if (key === "portion_ml" || key === "process") delete next.storedPortion;
    if (key === "process") {
      next.portion_ml = value === "none" ? 0 : Math.max(next.portion_ml, this._firstPortion(slot));
    }
    this._editing = { ...this._editing, [slot]: next };
    if (this._editing.freestyle && (key === "portion_ml" || key === "process")) {
      this._resetCupRatio();
    }
  }

  _freestyleLabel() {
    return labelFor("actions.brew_freestyle.label", "Freestyle", "freestyle");
  }

  _openFreestyle(recipe) {
    if (!this.contract?.capabilities?.supports_freestyle || !this._connected() || this._busy) return;
    const components = recipe?.components || [];
    const form = (index, slot) => {
      const component = components[index];
      const result = this._raisePortion(this._componentForm(component, this._componentDefaults(slot)), slot);
      if (component && Object.hasOwn(component, "blend")) {
        // source_recipe_id preserves the original hopper, including the machine default (0).
        result.blend = Number.isInteger(component.blend) && component.blend >= 0
          && component.blend < FREESTYLE_HOPPERS.length ? FREESTYLE_HOPPERS[component.blend] : null;
        result.needsBlendChoice = result.blend === null;
      }
      if (component && Object.hasOwn(component, "milk_mode")) result.milk_mode = component.milk_mode;
      else if (component?.process === "milk" && component.shots === null) result.milk_mode = null;
      return result;
    };
    this._editing = {
      freestyle: true,
      name: recipe ? this._recipeLabel(recipe) : this._freestyleLabel(),
      recipeId: recipe?.id ?? null,
      c1: form(0, "c1"),
      c2: form(1, "c2"),
    };
    this._resetCupRatio();
  }

  /** Active liquid amounts in pouring order, with this machine's legal steps. */
  _cupPortions() {
    const portions = [];
    const range = this.contract?.parameters?.portion_ml;
    for (const slot of ["c1", "c2"]) {
      const component = this._editing[slot];
      const { min, max, step, unit } = { ...FALLBACK_PORTION_LIMITS[slot], ...this._portionLimits(slot) };
      if ((unit ?? range?.unit ?? "ml") !== "ml"
          || !["coffee", "milk", "water"].includes(component.process)
          || !this._vocab("process").includes(component.process)
          || !(component.portion_ml > 0) || !(step > 0)) continue;
      const first = this._firstPortion(slot);
      const last = min + Math.floor((max - min) / step) * step;
      if (first <= last) portions.push({ slot, ml: component.portion_ml, first, last, step });
    }
    return portions;
  }

  /** Keep original proportions through successive cup edits until the composition changes. */
  _resetCupRatio() {
    const basis = this._cupPortions();
    const total = basis.reduce((sum, part) => sum + part.ml, 0);
    this._editing = { ...this._editing, basis, cupMl: String(total) };
  }

  _resizeCup(input) {
    const draft = this._editing;
    if (!draft?.freestyle) return;
    const target = Number(input);
    const next = { ...draft, cupMl: input };
    if (Number.isSafeInteger(target) && target > 0 && draft.basis.length) {
      // Keep the scale as a fraction: 15 * (245 / 30) would round an exact
      // 122.5 ml tie down because the ratio is a repeating decimal.
      let numerator = target;
      let denominator = draft.basis.reduce((sum, part) => sum + part.ml, 0);
      for (const { ml, first, last } of draft.basis) {
        if (ml * numerator < first * denominator) {
          numerator = first;
          denominator = ml;
        } else if (ml * numerator > last * denominator) {
          numerator = last;
          denominator = ml;
        }
      }
      for (const { slot, ml, first, last, step } of draft.basis) {
        const increments = (ml * numerator - first * denominator) / (step * denominator);
        const snapped = first + Math.round(increments) * step;
        next[slot] = { ...draft[slot], portion_ml: Math.min(last, Math.max(first, snapped)) };
      }
    }
    this._editing = next;
  }

  _canBrewFreestyle() {
    const draft = this._editing;
    if (!draft?.freestyle || !this._connected() || !this.contract?.capabilities?.supports_freestyle
        || !Number.isSafeInteger(Number(draft.cupMl)) || !(Number(draft.cupMl) > 0)) return false;
    const portions = this._cupPortions();
    if (portions.some(({ slot }) => draft[slot].process === "milk" && !this._milkMode(draft[slot]))) return false;
    if (portions.some(({ slot }) => draft[slot].process === "coffee" && draft[slot].blend === null)) return false;
    if (portions.some(({ ml, first, last, step }) => ml < first || ml > last || (ml - first) % step !== 0)) {
      return false;
    }
    const slots = portions.map(part => part.slot);
    return slots.includes("c1") && (slots.includes("c2") || draft.c2.process === "none");
  }

  async _brewFreestyle() {
    if (this._busy || !this._canBrewFreestyle()) return;
    const entityId = this._findServiceEntity(true);
    if (!entityId) {
      this._showToast(this._t("recipes.no_entity"), "error");
      return;
    }
    const draft = this._editing;
    const scope = this._scopeVersion;
    const data = { entity_id: entityId, name: draft.name };
    if (draft.recipeId != null) data.source_recipe_id = draft.recipeId;
    for (const n of [1, 2]) {
      const comp = draft[`c${n}`];
      for (const key of ["process", "intensity", "aroma", "temperature", "blend"]) {
        if (comp[key] != null) data[`${key}${n}`] = comp[key];
      }
      data[`shots${n}`] = this._componentShots(comp);
      data[`portion${n}_ml`] = comp.process === "none" ? 0 : comp.portion_ml;
    }
    this._busy = true;
    try {
      await this.hass.callService("melitta_barista", "brew_freestyle", data);
      if (scope !== this._scopeVersion) return;
      this._closeEditor();
      this._showToast(this._t("sommelier.brew_ok"));
    } catch (err) {
      if (scope === this._scopeVersion) this._showToast(err?.message || this._t("sommelier.brew_failed"), "error");
    } finally {
      if (scope === this._scopeVersion) this._busy = false;
    }
  }

  /** Preserve explicit unknown preparation, otherwise use the contract's legacy shots mapping. */
  _milkMode(component) {
    if (component.milk_mode === null || FALLBACK_FREESTYLE.milk_mode.includes(component.milk_mode)) {
      return component.milk_mode;
    }
    if (component.shots === "none") return "milk_froth";
    return ["one", "two", "three"].includes(component.shots) ? "warm_milk" : null;
  }

  /** Resolve an explicitly chosen milk mode without mutating coffee shots. */
  _componentShots(component) {
    if (component.process === "milk") {
      if (component.milk_mode === "milk_froth") return "none";
      if (component.milk_mode === "warm_milk") return "one";
    }
    return component.shots;
  }

  async _save() {
    const e = this._editing;
    if (!e || e.freestyle || this._busy) return;
    const entityId = this._findServiceEntity();
    if (!entityId) {
      this._error = this._t("recipes.no_entity");
      return;
    }
    const c1 = e.c1;
    const c2 = e.c2;
    const scope = this._scopeVersion;
    this._busy = true;
    try {
      await this.hass.callService("melitta_barista", "save_directkey", {
        entity_id: entityId,
        category: e.category,
        profile_id: this._profileId,
        process1: c1.process === "none" ? "coffee" : c1.process,
        intensity1: c1.intensity,
        aroma1: c1.aroma,
        temperature1: c1.temperature,
        shots1: this._componentShots(c1),
        portion1_ml: c1.storedPortion ?? this._clampPortion(c1.portion_ml, "c1"),
        process2: c2.process,
        intensity2: c2.intensity,
        aroma2: c2.aroma,
        temperature2: c2.temperature,
        shots2: this._componentShots(c2),
        portion2_ml: c2.process === "none" ? 0 : (c2.storedPortion ?? this._clampPortion(c2.portion_ml, "c2")),
      });
      if (scope !== this._scopeVersion) return;
      this._closeEditor();
      await this._load();
      this._showToast(
        this._t("recipes.save_success", { category: this._recipeLabel(e) }),
        "success",
      );
      this._error = "";
    } catch (err) {
      if (scope !== this._scopeVersion) return;
      this._showToast(
        `${this._t("recipes.save_failed")}: ${err?.message || err}`,
        "error",
      );
    } finally {
      if (scope === this._scopeVersion) this._busy = false;
    }
  }

  async _reset(recipe, index) {
    if (this._busy || !this._connected()) return;
    const scope = this._scopeVersion;
    const category = this._categoryToken(recipe, index);
    if (!Number.isFinite(Number(recipe?.id))) return;
    if (!(await this._confirmReset())) return;
    if (scope !== this._scopeVersion) return;
    const entityId = this._findServiceEntity();
    if (!entityId) {
      this._error = this._t("recipes.no_entity");
      return;
    }
    this._busy = true;
    try {
      await this.hass.callService("melitta_barista", "reset_recipe", {
        entity_id: entityId,
        recipe_id: Number(recipe.id),
      });
      if (scope !== this._scopeVersion) return;
      this._closeEditor();
      await this._load();
      this._showToast(
        this._t("recipes.reset_success", { category: this._categoryLabel(category) }),
        "success",
      );
      this._error = "";
    } catch (err) {
      if (scope !== this._scopeVersion) return;
      this._showToast(
        `${this._t("recipes.reset_failed")}: ${err?.message || err}`,
        "error",
      );
    } finally {
      if (scope === this._scopeVersion) this._busy = false;
    }
  }

  // ── rendering: category grid ───────────────────────────────────────

  _componentSummary(comp) {
    if (!comp || comp.process === "none") return null;
    const parts = [this._optionLabel("process", comp.process)];
    if (comp.portion_ml) parts.push(`${comp.portion_ml} ml`);
    if (comp.process === "coffee" && comp.intensity) {
      parts.push(this._optionLabel("intensity", comp.intensity));
    }
    return parts.join(" · ");
  }

  _renderCategoryCard(recipe, index) {
    const connected = this._connected();
    const s1 = this._componentSummary(recipe.components?.[0]);
    const s2 = this._componentSummary(recipe.components?.[1]);
    return html`
      <button
        class="drink-card"
        ?disabled=${!connected || this._busy}
        title=${connected ? "" : this._t("recipes.disconnected")}
        @click=${() => this._openEditor(recipe, index)}
      >
        <melitta-drink-icon .spec=${recipe.icon} size="40"></melitta-drink-icon>
        <span class="drink-name">${this._recipeLabel(recipe, index)}</span>
        ${s1 ? html`<span class="drink-summary">${s1}</span>` : ""}
        ${s2 ? html`<span class="drink-summary">${s2}</span>` : ""}
      </button>
    `;
  }

  _renderProfilePicker() {
    const profiles = this._profiles();
    if (profiles.length === 0) return "";
    return html`
      <label class="profile-picker">
        ${this._t("recipes.profile")}
        <select @change=${(e) => { this._profileId = Number(e.target.value); }}>
          ${profiles.map((p) => html`
            <option value=${p.profile_id} ?selected=${p.profile_id === this._profileId}>
              ${p.profile_name || `Profile ${p.profile_id}`}
            </option>
          `)}
        </select>
      </label>
    `;
  }

  // ── rendering: edit modal ──────────────────────────────────────────

  _renderSelect(slot, key, options, disabled) {
    const component = this._editing?.[slot];
    const current = key === "milk_mode"
      ? this._milkMode(component)
      : component?.[key];
    return html`
      <label>${this._t(key === "blend" ? "beans.hopper" : `recipes.${key}`)}
        <select ?disabled=${disabled}
          @change=${(e) => this._updateComponent(slot, key, e.target.value)}>
          ${current === null ? html`<option value="" selected disabled>
            ${this._t("common.unknown")}</option>` : ""}
          ${options.map((opt) => html`
            <option value=${opt} ?selected=${opt === current}>
              ${this._optionLabel(key, opt)}
            </option>
          `)}
        </select>
      </label>
    `;
  }

  _renderPortion(slot, comp, disabled) {
    const { min: lowest, max, step } = this._portionLimits(comp);
    const min = disabled ? lowest : this._firstPortion(comp);
    const form = this._editing?.[slot];
    const value = disabled ? 0 : (form?.portion_ml ?? min);
    return html`
      <label>${this._t("recipes.portion")}
        <input type="number" min=${min} max=${max} step=${step}
          .value=${String(value)} ?disabled=${disabled}
          @change=${(e) => {
            const amount = this._clampPortion(e.target.value, comp);
            e.target.value = String(amount);
            this._updateComponent(slot, "portion_ml", amount);
          }} />
        ${form?.storedPortion != null
          ? html`<small>${form.storedPortion} ml → ☕ ${value} ml</small>` : ""}
      </label>
    `;
  }

  _renderComponentBlock(slot, titleKey) {
    const isC2 = slot === "c2";
    const comp = isC2 ? "c2" : "c1";
    const form = this._editing?.[slot];
    const processOptions = isC2
      ? this._vocab("process")
      : this._vocab("process").filter((p) => p !== "none");
    const rest = isC2 && form?.process === "none";
    return html`
      <fieldset class="component">
        <legend>${this._t(titleKey)}</legend>
        <div class="grid3">
          ${this._renderSelect(slot, "process", processOptions, false)}
          ${this._renderSelect(slot, "intensity", this._vocab("intensity"), rest)}
          ${this._renderSelect(slot, "aroma", this._vocab("aroma"), rest)}
        </div>
        <div class="grid3">
          ${this._renderSelect(slot, "temperature", this._vocab("temperature"), rest)}
          ${form?.process === "milk"
            ? this._renderSelect(slot, "milk_mode", this._vocab("milk_mode"), rest)
            : this._renderSelect(slot, "shots", this._vocab("shots"), rest || form?.process !== "coffee")}
          ${this._renderPortion(slot, comp, rest)}
          ${form?.process === "coffee" && form.needsBlendChoice
            ? this._renderSelect(slot, "blend", this._vocab("blend"), false) : ""}
        </div>
      </fieldset>
    `;
  }

  /** UI Contract §4 liquid layers, with the selected cup's capacity as a lower bound. */
  _cupIcon(parts, total) {
    const draft = this._editing;
    const cup = Math.max(total, Number(draft.cupMl) || 0);
    const milkFirst = parts.length === 2 && draft[parts[0].slot].process === "milk"
      && draft[parts[1].slot].process === "coffee";
    const glass = cup > 200 || milkFirst ? "tall_glass" : cup <= 60 ? "espresso_cup" : "cup";
    const nominal = { espresso_cup: 60, cup: 220, tall_glass: 320 }[glass];
    const layers = [];
    let foamMl = 0;
    let steam = false;
    for (const { slot, ml } of parts) {
      const comp = draft[slot];
      let body = ml;
      let intensity = 0;
      if (comp.process === "milk") {
        const mode = this._milkMode(comp);
        if (mode !== "warm_milk") {
          const dominant = parts.length === 1 && (mode === "milk_froth" || comp.temperature === "high");
          // build_icon_spec rounds symbolic foam to the nearest 5 ml, ties to even.
          const steps = ml / (dominant ? 10 : 25);
          const rounded = steps % 2 === 0.5 ? Math.floor(steps) : Math.round(steps);
          const foam = Math.min(ml, Math.max(10, rounded * 5));
          foamMl += foam;
          body -= foam;
        }
      } else if (comp.process === "coffee") {
        const index = FALLBACK_FREESTYLE.intensity.indexOf(comp.intensity);
        const shots = FALLBACK_FREESTYLE.shots.indexOf(comp.shots);
        const darkness = 300 + 125 * (index < 0 ? 2 : index)
          + 100 * Math.max(0, shots - 1) + (comp.aroma === "intense" ? 50 : 0);
        intensity = Math.round(Math.min(1000, darkness) / 10) / 100;
        steam ||= comp.temperature !== "cold";
      }
      if (body > 0) layers.push({ role: comp.process, ml: body, fraction: Math.round(body * 100 / total) / 100, intensity });
    }
    if (!foamMl && layers.at(-1)?.role === "coffee") layers.at(-1).crema = true;
    return {
      spec_version: 1, glass, total_ml: total, fill_level: total / Math.max(cup, nominal),
      layers, steam, foam: foamMl ? { role: "milk_foam", ml: foamMl, fraction: Math.round(foamMl * 100 / total) / 100 } : null,
    };
  }

  _renderFreestyleEditor() {
    const draft = this._editing;
    const recipes = (this._profile()?.recipes || []).filter(recipe => recipe.components?.[0]);
    const parts = this._cupPortions();
    const total = parts.reduce((sum, part) => sum + part.ml, 0);
    const measure = new Intl.NumberFormat(this.lang || "en", { style: "unit", unit: "milliliter" });
    const icon = this._cupIcon(parts, total);
    const composition = parts.map(({ slot, ml }) => {
      const component = draft[slot];
      const mode = component.process === "milk" && this._milkMode(component);
      const label = mode ? this._optionLabel("milk_mode", mode) : this._optionLabel("process", component.process);
      return `${label} ${measure.format(ml)}`;
    });
    return html`
      <melitta-modal .open=${true} .title=${this._freestyleLabel()}
        @close=${() => this._closeEditor()}>
        <div class="form">
          ${recipes.length ? html`
            <label>${this._t("recipes.name")}
              <select class="recipe-source" ?disabled=${this._busy}
                @change=${e => this._openFreestyle(recipes.find(r => String(r.id) === e.target.value))}>
                <option value="" ?selected=${draft.recipeId == null}>${this._freestyleLabel()}</option>
                ${recipes.map(r => html`<option value=${r.id} ?selected=${r.id === draft.recipeId}>
                  ${this._recipeLabel(r)}
                </option>`)}
              </select>
            </label>` : ""}
          <div class="cup-preview">
            ${total > 0 ? html`<melitta-drink-icon .spec=${icon} size="68"></melitta-drink-icon>` : ""}
            <label>${this._t("freestyle.cup_size")} (${measure.formatToParts(1).find(p => p.type === "unit").value})
              <input type="number" min="1" step="1" inputmode="numeric"
                id="cup-size" aria-describedby="actual-volume"
                .value=${draft.cupMl} ?disabled=${this._busy || !parts.length}
                @input=${e => this._resizeCup(e.target.value)} />
            </label>
            <output id="actual-volume" for="cup-size" aria-live="polite">
              ${this._t("freestyle.actual_volume", { volume: measure.format(total) })}
              <small>${composition.join(" · ")}</small>
            </output>
          </div>
          ${this._renderComponentBlock("c1", "recipes.component1")}
          ${this._renderComponentBlock("c2", "recipes.component2")}
          <div class="form-actions">
            <span class="spacer"></span>
            <button class="ghost" ?disabled=${this._busy}
              @click=${() => this._closeEditor()}>${this._t("common.cancel")}</button>
            <button class="primary" ?disabled=${this._busy || !this._canBrewFreestyle()}
              @click=${() => this._brewFreestyle()}>${this._t("favorites.brew")}</button>
          </div>
        </div>
      </melitta-modal>
    `;
  }

  _renderEditor() {
    const e = this._editing;
    if (!e) return "";
    if (e.freestyle) return this._renderFreestyleEditor();
    return html`
      <melitta-modal .open=${true}
        .title=${this._t("recipes.edit_title", { category: this._recipeLabel(e) })}
        @close=${() => this._closeEditor()}>
        <div class="form">
          <div class="editor-head">
            <melitta-drink-icon .spec=${e.icon} size="48"></melitta-drink-icon>
            ${e.empty ? html`<span class="hint small">${this._t("recipes.empty_slot")}</span>` : ""}
          </div>
          ${this._renderComponentBlock("c1", "recipes.component1")}
          ${this._renderComponentBlock("c2", "recipes.component2")}
          <div class="form-actions">
            <button class="ghost danger" ?disabled=${this._busy || e.recipeId == null}
              @click=${() => this._reset({ id: e.recipeId, name: e.name }, 0)}>
              ${this._t("recipes.reset_default")}
            </button>
            <span class="spacer"></span>
            <button class="ghost" ?disabled=${this._busy}
              @click=${() => this._closeEditor()}>${this._t("common.cancel")}</button>
            <button class="primary" ?disabled=${this._busy}
              @click=${() => this._save()}>
              ${this._busy ? this._t("common.loading") : this._t("common.save")}
            </button>
          </div>
        </div>
      </melitta-modal>
    `;
  }

  // ── rendering: read-only base-recipe reference ─────────────────────

  _renderComponentCell(comp) {
    if (!comp || comp.process === "none") return html`<span class="dim">—</span>`;
    return html`
      <div class="comp">
        <span class="proc">${this._optionLabel("process", comp.process)}</span>
        ${comp.portion_ml ? html`<span class="ml">${comp.portion_ml} ml</span>` : ""}
        ${comp.intensity && comp.intensity !== "medium" ? html`<span class="badge">${this._optionLabel("intensity", comp.intensity)}</span>` : ""}
        ${comp.aroma && comp.aroma !== "standard" ? html`<span class="badge">${this._optionLabel("aroma", comp.aroma)}</span>` : ""}
        ${comp.temperature && comp.temperature !== "normal" ? html`<span class="badge">${this._optionLabel("temperature", comp.temperature)}</span>` : ""}
        ${comp.shots && comp.shots !== "none" ? html`<span class="badge">${this._optionLabel("shots", comp.shots)}</span>` : ""}
      </div>
    `;
  }

  _renderBaseRecipes(rows) {
    if (!rows || rows.length === 0) {
      return html`<div class="hint">${this._t("common.empty")}</div>`;
    }
    return html`
      <table class="recipes">
        <thead>
          <tr>
            <th class="id">${this._t("recipes.id")}</th>
            <th>${this._t("recipes.name")}</th>
            <th>1</th>
            <th>2</th>
          </tr>
        </thead>
        <tbody>
          ${rows.map((r) => html`
            <tr>
              <td class="id">${r.id}</td>
              <td class="name-cell">
                <melitta-drink-icon .spec=${r.icon} size="22"></melitta-drink-icon>
                ${r.name || html`<span class="dim">—</span>`}
              </td>
              <td>${this._renderComponentCell(r.components?.[0])}</td>
              <td>${this._renderComponentCell(r.components?.[1])}</td>
            </tr>
          `)}
        </tbody>
      </table>
    `;
  }

  // ── render ─────────────────────────────────────────────────────────

  render() {
    if (this._error && !this._data) {
      return html`<div class="error">${this._t("common.error")}: ${this._error}</div>`;
    }
    if (!this._data && this._loading) {
      return html`<div class="hint">${this._t("common.loading")}</div>`;
    }
    const profile = this._profile();
    return html`
      <section class="card">
        <header class="card-head">
          <h2>${this._t("recipes.editor_title")}</h2>
          <div class="head-actions">
            ${this._renderProfilePicker()}
            ${this.contract?.capabilities?.supports_freestyle ? html`
              <button class="action" ?disabled=${!this._connected() || this._busy}
                @click=${() => this._openFreestyle()}>${this._freestyleLabel()}</button>` : ""}
            <button class="action" ?disabled=${this._loading}
              @click=${() => this._load()}>${this._t("common.refresh")}</button>
          </div>
        </header>

        ${this._connected() ? "" : html`
          <div class="notice">${this._t("recipes.disconnected")}</div>
        `}
        ${this._error ? html`<div class="error">${this._t("common.error")}: ${this._error}</div>` : ""}

        <p class="hint small">${this._t("recipes.editor_hint")}</p>

        ${profile && profile.recipes?.length
          ? html`
            <div class="drink-grid">
              ${profile.recipes.map((r, i) => this._renderCategoryCard(r, i))}
            </div>
          `
          : html`<div class="hint">${this._t("recipes.no_data")}</div>`}

        <details class="base-recipes">
          <summary>${this._t("recipes.base_recipes")}</summary>
          ${this._renderBaseRecipes(this._data?.base_recipes)}
        </details>

        ${this._renderEditor()}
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
        gap: 12px;
        flex-wrap: wrap;
        margin-bottom: 8px;
      }
      .head-actions {
        display: flex;
        align-items: center;
        gap: 12px;
      }
      h2 { margin: 0; font-size: 18px; }

      .profile-picker {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        font-size: 13px;
        color: var(--secondary-text-color);
      }
      .profile-picker select {
        padding: 6px 10px;
        border: 1px solid var(--divider-color);
        border-radius: 4px;
        background: var(--primary-background-color);
        color: var(--primary-text-color);
        font-size: 13px;
      }

      .notice {
        margin: 12px 0;
        padding: 10px 14px;
        background: var(--warning-color, #ff9800);
        color: var(--text-primary-color);
        border-radius: 4px;
        font-size: 13px;
      }
      .error {
        margin: 12px 0;
        padding: 12px;
        background: var(--error-color);
        color: var(--text-primary-color);
        border-radius: 4px;
      }
      .hint { color: var(--secondary-text-color); padding: 8px 0; }
      .hint.small { font-size: 12px; margin: 4px 0 12px; }
      .dim { color: var(--secondary-text-color); }

      .drink-grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(132px, 1fr));
        gap: 10px;
        margin: 8px 0 16px;
      }
      .drink-card {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 4px;
        padding: 14px 10px;
        border: 1px solid var(--divider-color);
        border-radius: 8px;
        background: var(--secondary-background-color);
        color: var(--primary-text-color);
        cursor: pointer;
        font-family: inherit;
        text-align: center;
      }
      .drink-card:hover:not(:disabled) {
        border-color: var(--primary-color);
      }
      .drink-card:disabled { opacity: 0.55; cursor: not-allowed; }
      .drink-name { font-size: 13px; font-weight: 500; }
      .drink-summary {
        font-size: 11px;
        color: var(--secondary-text-color);
        font-variant-numeric: tabular-nums;
      }

      /* editor form (inside modal) */
      .form { display: flex; flex-direction: column; gap: 12px; }
      .cup-preview {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px 14px;
      }
      .cup-preview label { flex: 0 1 9em; }
      .cup-preview small { display: block; color: var(--secondary-text-color); }
      .editor-head {
        display: flex;
        align-items: center;
        gap: 12px;
      }
      fieldset.component {
        border: 1px solid var(--divider-color);
        border-radius: 6px;
        padding: 8px 12px;
        display: flex;
        flex-direction: column;
        gap: 8px;
      }
      fieldset.component legend {
        padding: 0 4px;
        font-size: 12px;
        color: var(--secondary-text-color);
      }
      .grid3 {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 8px;
      }
      .form label {
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 12px;
        color: var(--secondary-text-color);
      }
      .form select, .form input {
        min-width: 0;
        width: 100%;
        box-sizing: border-box;
        padding: 7px 8px;
        border: 1px solid var(--divider-color);
        border-radius: 4px;
        background: var(--primary-background-color);
        color: var(--primary-text-color);
        font-size: 13px;
        font-family: inherit;
      }
      .form select:disabled, .form input:disabled { opacity: 0.5; }
      @media (max-width: 600px) {
        .grid3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      }
      .form-actions {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-top: 4px;
      }
      .form-actions .spacer { flex: 1; }

      button.primary {
        background: var(--primary-color);
        color: var(--text-primary-color);
        border: none;
        padding: 8px 14px;
        border-radius: 4px;
        cursor: pointer;
        font-size: 13px;
      }
      button.primary:hover:not(:disabled) { opacity: 0.9; }
      button.ghost {
        background: transparent;
        border: 1px solid var(--divider-color);
        color: var(--primary-text-color);
        padding: 8px 14px;
        border-radius: 4px;
        cursor: pointer;
        font-size: 13px;
      }
      button.ghost.danger { color: var(--error-color); border-color: var(--error-color); }
      button.action {
        background: var(--primary-color);
        color: var(--text-primary-color);
        border: none;
        padding: 6px 14px;
        border-radius: 4px;
        cursor: pointer;
        font-size: 13px;
      }
      button.action:hover:not(:disabled) { opacity: 0.9; }
      button:disabled { opacity: 0.5; cursor: not-allowed; }

      /* base recipes reference */
      details.base-recipes {
        margin-top: 8px;
        border-top: 1px solid var(--divider-color);
        padding-top: 8px;
      }
      details.base-recipes summary {
        cursor: pointer;
        font-size: 13px;
        color: var(--secondary-text-color);
      }
      table.recipes {
        width: 100%;
        border-collapse: collapse;
        font-size: 13px;
        margin-top: 8px;
      }
      table.recipes th {
        text-align: left;
        padding: 6px 8px;
        color: var(--secondary-text-color);
        font-weight: 500;
        border-bottom: 1px solid var(--divider-color);
      }
      table.recipes td {
        padding: 6px 8px;
        border-bottom: 1px solid var(--divider-color);
        vertical-align: top;
      }
      .id { width: 48px; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
      td.name-cell {
        white-space: nowrap;
      }
      td.name-cell melitta-drink-icon {
        vertical-align: middle;
        margin-right: 6px;
      }
      .comp {
        display: flex;
        flex-wrap: wrap;
        gap: 4px 8px;
        align-items: center;
      }
      .proc { font-weight: 500; }
      .ml { color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
      .badge {
        font-size: 11px;
        background: var(--secondary-background-color);
        padding: 2px 6px;
        border-radius: 3px;
        color: var(--secondary-text-color);
      }
    `;
  }
}

if (!customElements.get('melitta-recipes')) customElements.define('melitta-recipes', MelittaRecipes);

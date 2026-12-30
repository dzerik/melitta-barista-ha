import assert from "node:assert/strict";
import { test } from "node:test";
import { harness } from "./panel-harness.mjs";

const coffee = { process: "coffee", portion_ml: 40, blend: 2, shots: "two",
  aroma: "intense", temperature: "high", intensity: "strong" };
const milk = { ...coffee, process: "milk", portion_ml: 80, shots: "none" };
const recipe = { category: "cappuccino", id: 322, components: [coffee, milk] };

async function panel() {
  const { element } = await harness();
  const calls = [];
  element.contract = { capabilities: { supports_freestyle: true } };
  element.entryId = "selected";
  element._status = { connected: true, status: { process: "READY" } };
  element._data = { directkey: [{ profile_id: 0, recipes: [recipe] }] };
  element._profileId = 0;
  element._showToast = () => {};
  element.hass = {
    entities: { "button.other_confirm_prompt": { device_id: "other" },
      "button.my_coffee": { device_id: "mine" } },
    devices: { mine: { config_entries: ["selected"] }, other: { config_entries: ["other"] } },
    states: { "button.other_confirm_prompt": {}, "button.my_coffee": {} },
    callService: async (...args) => calls.push(args),
  };
  return { element, calls };
}

function* templates(view) {
  if (Array.isArray(view)) {
    for (const value of view) yield* templates(value);
  } else if (view?.strings) {
    yield view;
    for (const value of view.values) yield* templates(value);
  }
}

function handler(view, event, label) {
  const end = label ? view.values.indexOf(label) : view.values.length;
  return view.values[view.strings.slice(0, end).findLastIndex(string => string.endsWith('@' + event + '='))];
}

function amounts(element) {
  return [element._editing.c1.portion_ml, element._editing.c2.portion_ml];
}

test("open Freestyle, choose a profile recipe, resize, preview and brew once on the selected machine", async () => {
  const { element, calls } = await panel();
  const entry = [...templates(element.render())].find(view => view.values.includes("Freestyle"));
  assert.ok(entry, "Recipes offers a Freestyle action");
  handler(entry, "click")();
  const picker = [...templates(element._renderEditor())].find(view => view.strings.join("").includes("recipe-source"));
  handler(picker, "change")({ target: { value: "322" } });
  const control = [...templates(element._renderEditor())].find(view => view.values.includes("freestyle.cup_size"));
  handler(control, "input")({ target: { value: "180" } });
  assert.deepEqual(amounts(element), [60, 120]);
  assert.match(String(element._renderEditor()), /freestyle.actual_volume.*180/);
  const icon = [...templates(element._renderEditor())].flatMap(view => view.values).find(value => value?.layers);
  assert.deepEqual(Array.from(icon.layers, layer => [layer.role, layer.ml]), [["coffee", 60], ["milk", 95]]);
  assert.equal(icon.foam.ml, 25);
  assert.equal(calls.length, 0);
  assert.doesNotMatch(String(element._renderEditor()), /recipes.reset_default|common.save/);
  await element._save();
  assert.equal(calls.length, 0, "a Freestyle draft cannot be written to a profile slot");
  const brew = [...templates(element._renderEditor())].find(view => view.values.includes("favorites.brew"));
  await handler(brew, "click", "favorites.brew")();
  assert.equal(calls.length, 1);
  const [domain, service, data] = calls[0];
  assert.deepEqual([domain, service, data.entity_id], ["melitta_barista", "brew_freestyle", "button.my_coffee"]);
  assert.deepEqual([data.process1, data.portion1_ml, data.blend1, data.shots1, data.aroma1,
    data.temperature1, data.intensity1, data.process2, data.portion2_ml, data.shots2],
    ["coffee", 60, "hopper_2", "two", "intense", "high", "strong", "milk", 120, "none"]);
  assert.equal(data.source_recipe_id, 322);
  assert.equal(recipe.components[0].portion_ml, 40);
});

test("caps limit the common ratio, step ties round up and repeated size edits retain original ratios", async () => {
  const { element } = await panel();
  element.contract.limits = { portion_ml: { c1: { min: 5, max: 250, step: 5 },
    c2: { min: 0, max: 100, step: 10 } } };
  element._openFreestyle(recipe);
  element._resizeCup("300");
  assert.deepEqual(amounts(element), [50, 100]);
  assert.match(String(element._renderEditor()), /freestyle.actual_volume.*150/);
  element._resizeCup("15");
  assert.deepEqual(amounts(element), [5, 10]);
  element._resizeCup("126");
  assert.deepEqual(amounts(element), [40, 80]);
  element._updateComponent("c1", "portion_ml", 80);
  element._resizeCup("130");
  assert.deepEqual(amounts(element), [65, 70]);
});

test("zero and inactive portions stay untouched; all-zero recipes and time units cannot be resized", async () => {
  const { element } = await panel();
  for (const second of [{ ...milk, portion_ml: 0 }, { ...milk, process: "none" }, { ...milk, process: "steam" }]) {
    element._openFreestyle({ ...recipe, components: [coffee, second] });
    element._resizeCup("80");
    assert.deepEqual(amounts(element), [80, second.portion_ml]);
  }
  element._openFreestyle({ ...recipe, components: [{ ...coffee, portion_ml: 0 }, { ...milk, portion_ml: 0 }] });
  element._resizeCup("160");
  assert.deepEqual(amounts(element), [0, 0]);
  element.contract.parameters = { portion_ml: { kind: "range", unit: "s", per_component: true } };
  element._openFreestyle(recipe);
  element._resizeCup("160");
  assert.deepEqual(amounts(element), [40, 80]);
});

test("exact half steps round up even when the scaling factor is a repeating decimal", async () => {
  const { element } = await panel();
  element._openFreestyle({ ...recipe, components: [
    { ...coffee, portion_ml: 15 }, { ...milk, portion_ml: 15 },
  ] });
  element._resizeCup("245");
  assert.deepEqual(amounts(element), [125, 125]);
});

test("manual quantities and resized quantities use steps anchored at the supported minimum", async () => {
  const { element } = await panel();
  element.contract.limits = { portion_ml: { c1: { min: 5, max: 98, step: 10 } } };
  element._openFreestyle(recipe);
  const field = [...templates(element._renderComponentBlock("c1", "recipes.component1"))]
    .find(view => view.values.includes("recipes.portion"));
  handler(field, "change")({ target: { value: "30" } });
  assert.deepEqual(amounts(element), [35, 80]);
  element._resizeCup("900");
  assert.deepEqual(amounts(element), [95, 215]);
});

test("an unsupported machine and invalid draft cannot brew; another machine's button is never a fallback", async () => {
  const { element, calls } = await panel();
  element.contract.capabilities.supports_freestyle = false;
  assert.doesNotMatch(String(element.render()), /Freestyle/);
  element._openFreestyle(recipe);
  assert.equal(element._editing, null);
  element.contract.capabilities.supports_freestyle = true;
  element._openFreestyle(recipe);
  element._resizeCup("");
  await element._brewFreestyle();
  element._resizeCup("180");
  delete element.hass.states["button.my_coffee"];
  await element._brewFreestyle();
  assert.equal(calls.length, 0);
});

test("the cup fill grows with the served volume and the upper layer leaves the lower ingredient visible", async () => {
  const { element } = await panel();
  const { icon } = await harness();
  element._openFreestyle(recipe);
  const preview = () => [...templates(element._renderEditor())].flatMap(view => view.values)
    .find(value => value?.layers);
  const before = preview();
  element._resizeCup("180");
  const after = preview();
  assert.ok(after.total_ml > before.total_ml);
  assert.ok(!after.fill_level || after.fill_level > before.fill_level, "larger portion fills more of the glass");
  const rects = icon._renderLiquid({ bottom: 20, top: 0 }, {
    fillLevel: 0.9, entries: after.layers,
  });
  const [upperY, upperHeight] = rects.find(rect => rect.values.includes("var(--mb-icon-milk, #f3e9dc)")).values.map(Number);
  assert.ok(upperY + upperHeight < 20, "milk should stop above the coffee at the bottom");
});

test("milk mode has a distinct ingredient label and foam layer, and an oversized cup shows the shortfall", async () => {
  const { element } = await panel();
  element._openFreestyle(recipe);
  element._resizeCup("750");
  function preview() {
    return [...templates(element._renderEditor())].flatMap(view => view.values).find(value => value?.layers);
  }
  assert.equal(preview().total_ml, 375);
  assert.equal(preview().fill_level, 0.5);
  assert.equal(preview().foam.ml, 50);
  assert.match(String(element._renderEditor()), /Milk froth 250/);
  element._updateComponent("c2", "milk_mode", "warm_milk");
  assert.equal(preview().foam, null);
  assert.match(String(element._renderEditor()), /Warm milk 250/);
  assert.deepEqual(amounts(element), [125, 250]);
});

test("unknown milk preparation uses the contract fallback until a mode is chosen explicitly", async () => {
  const { element, calls } = await panel();
  for (const component of [
    { ...milk, temperature: "normal", shots: "none", milk_mode: null },
    { ...milk, temperature: "normal", shots: null },
  ]) {
    element._openFreestyle({ ...recipe, components: [component, { ...milk, process: "none" }] });
    const view = element._renderEditor();
    const icon = [...templates(view)].flatMap(t => t.values).find(value => value?.layers);
    assert.equal(icon.foam.ml, 15, "unknown single normal-temperature milk uses the visual fallback");
    assert.match(String(view), /Milk 80/);
    assert.match(String(element._renderComponentBlock("c1", "recipes.component1")), /common.unknown/);
    await element._brewFreestyle();
    assert.equal(calls.length, 0);
  }
  element._updateComponent("c1", "milk_mode", "warm_milk");
  await element._brewFreestyle();
  assert.equal(calls[0][2].shots1, "one");
});

test("small froth-only portions render even when there is no body layer", async () => {
  const { element } = await panel();
  const { icon } = await harness();
  for (const [portion_ml, foamMl] of [[5, 5], [25, 10]]) {
    element._openFreestyle({ ...recipe, components: [{ ...milk, portion_ml }, { ...milk, process: "none" }] });
    const spec = [...templates(element._renderEditor())].flatMap(t => t.values).find(value => value?.layers);
    assert.equal(spec.foam.ml, foamMl);
    icon.spec = spec;
    assert.ok([...templates(icon.render())].some(t => t.values.includes("var(--mb-icon-foam, #f8f0e0)")));
  }
});

test("the machine-default hopper is preserved, and an unknown coffee hopper requires a selection", async () => {
  const { element, calls } = await panel();
  for (const [raw, token] of [[0, undefined], [1, "hopper_1"], [2, "hopper_2"]]) {
    element._openFreestyle({ ...recipe, components: [{ ...coffee, blend: raw }, milk] });
    element._resizeCup("180");
    await element._brewFreestyle();
    assert.equal(calls.at(-1)[2].blend1, token);
    assert.equal(calls.at(-1)[2].source_recipe_id, 322);
  }
  element._openFreestyle({ ...recipe, components: [{ ...coffee, blend: 77 }, milk] });
  await element._brewFreestyle();
  assert.equal(calls.length, 3);
  const picker = [...templates(element._renderEditor())].find(v => v.values.includes("beans.hopper"));
  assert.match(String(picker), /common.unknown/);
  handler(picker, "change")({ target: { value: "hopper_1" } });
  await element._brewFreestyle();
  assert.equal(calls.length, 4);
  assert.equal(calls.at(-1)[2].blend1, "hopper_1");
});

test("a second component starts at the machine minimum once it is active", async () => {
  const { element, calls } = await panel();
  element.contract.limits = { portion_ml: { c1: { min: 25, max: 250, step: 5 }, c2: { min: 0, max: 250, step: 5 } } };
  const field = slot => [...templates(element._renderComponentBlock(slot, "recipes.component1"))]
    .find(view => view.values.includes("recipes.portion"));
  // Stored amounts the machine would raise anyway open at its minimum.
  for (const open of [r => element._openFreestyle(r), r => element._openEditor(r, 0)]) {
    open({ ...recipe, components: [{ ...coffee, portion_ml: 5 }, { ...milk, portion_ml: 10 }] });
    assert.deepEqual(amounts(element), [25, 25]);
  }
  handler(field("c2"), "change")({ target: { value: "10" } });
  assert.deepEqual(amounts(element), [25, 25]);
  element._openFreestyle({ ...recipe, components: [coffee, { ...milk, process: "none", portion_ml: 0 }] });
  assert.deepEqual(amounts(element), [40, 0]);
  element._updateComponent("c2", "process", "milk");
  assert.deepEqual(amounts(element), [40, 25]);
  element._resizeCup("10");
  assert.deepEqual(amounts(element), [40, 25]);
  assert.equal(calls.length, 0);
});

test("DirectKey preserves legacy storage until a volume is explicitly changed", async () => {
  const { element, calls } = await panel();
  element.contract.limits = { portion_ml: { c1: { min: 25, max: 250, step: 5 }, c2: { min: 0, max: 250, step: 5 } } };
  element._load = async () => {};
  const legacy = { ...recipe, components: [{ ...coffee, portion_ml: 10 }, { ...milk, portion_ml: 15 }] };
  element._openEditor(legacy, 0);
  element._updateComponent("c1", "temperature", "cold");
  await element._save();
  assert.equal(calls.at(-1)[2].portion1_ml, 10);
  assert.equal(calls.at(-1)[2].portion2_ml, 15);
  element._openEditor(legacy, 0);
  element._updateComponent("c1", "portion_ml", 25);
  element._updateComponent("c2", "process", "none");
  await element._save();
  assert.equal(calls.at(-1)[2].portion1_ml, 25);
  assert.equal(calls.at(-1)[2].portion2_ml, 0);
});

test("clearing active milk cannot brew zero and disabling milk sends zero", async () => {
  const { element, calls } = await panel();
  element.contract.limits = { portion_ml: { c1: { min: 25, max: 250, step: 5 }, c2: { min: 0, max: 250, step: 5 } } };
  element._openFreestyle(recipe);
  const field = [...templates(element._renderComponentBlock("c2", "recipes.component1"))]
    .find(view => view.values.includes("recipes.portion"));
  const target = { value: "" };
  handler(field, "change")({ target });
  assert.equal(element._editing.c2.portion_ml, 25);
  assert.equal(target.value, "25");
  element._updateComponent("c2", "portion_ml", 0);
  assert.equal(element._canBrewFreestyle(), false);
  await element._brewFreestyle();
  assert.equal(calls.length, 0);
  element._updateComponent("c2", "process", "none");
  await element._brewFreestyle();
  assert.equal(calls.at(-1)[2].portion2_ml, 0);
});

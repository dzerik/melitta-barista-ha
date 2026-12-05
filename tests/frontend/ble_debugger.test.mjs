import assert from "node:assert/strict";
import { test } from "node:test";
import { compareSamples, snapshotReport } from "../../custom_components/melitta_barista/www/debug-samples.js";

const sample = (field, value, source="ble", raw=value) => ({
  field, label: field, source, status: source === "ble" ? "read" : "no_response",
  value, raw, unit: null, at: "2026-12-05T18:45:00Z",
});
const snapshot = samples => ({ model: "NICR 778", firmware: "1.2", comparison_id:"fixture", samples });
test("comparison aligns registers by ID and distinguishes missing from zero", () => {
  const before = snapshot([sample("statistic:641", 1), sample("statistic:642", 0)]);
  const after = snapshot([sample("statistic:642", null, "missing"), sample("statistic:641", 0)]);
  const rows = compareSamples(before, after);
  assert.deepEqual(rows.map(row => row.changed), [true, null]);
  assert.equal(rows[0].after.value, 0);
  const report = snapshotReport(before, after);
  assert.match(report, /NICR 778/);
  assert.match(report, /statistic:641/);
  assert.match(report, /18:45/);
});
test("cached or incomparable samples never claim a confirmed change", () => {
  const before = snapshot([sample("statistic:641", 1)]);
  const after = snapshot([sample("statistic:641", "0", "ha", null)]);
  assert.equal(compareSamples(before, after)[0].changed, null);
});

import vm from "node:vm";
import {readFile} from "node:fs/promises";
import * as snapshots from "../../custom_components/melitta_barista/www/debug-samples.js";

import {t} from "../../custom_components/melitta_barista/www/i18n/index.js";
import * as serverStrings from "../../custom_components/melitta_barista/www/i18n/server-strings.js";

async function component(callWS) {
  let componentClass;
  const context = vm.createContext({
    setInterval: () => 1, clearInterval() {}, TextDecoder,
    customElements: { get() {}, define(_name, cls) { componentClass = cls; } },
  });
  const path = new URL("../../custom_components/melitta_barista/www/components/melitta-ble-debugger.js", import.meta.url);
  const module = new vm.SourceTextModule(await readFile(path, "utf8"), {context});
  await module.link(id => {
    const symbols = id.includes("debug-samples") ? snapshots :
      id.includes("i18n") ? {t, ...serverStrings} : {
        LitElement: class {requestUpdate() {} disconnectedCallback() {}},
        css: () => "", nothing: "",
        html: (strings, ...values) => strings.reduce((out, part, index) =>
          out + part + (Array.isArray(values[index]) ? values[index].join("") : values[index] ?? ""), ""),
      };
    return new vm.SyntheticModule(Object.keys(symbols), function() {
      for (const [k,v] of Object.entries(symbols)) this.setExport(k,v);
    }, {context});
  });
  await module.evaluate();
  const element = new componentClass();
  element.entryId = "one";
  element.hass = {callWS};
  element.willUpdate(new Map([["entryId",undefined]]));
  return element;
}

const settled = () => new Promise(resolve => setImmediate(resolve));
test("opening a session after a machine switch closes its original handle", async () => {
  const calls = [];
  let respond;
  const element = await component(msg => {
    calls.push(msg);
    return msg.type.endsWith("/open") ? new Promise(resolve => {respond = resolve;}) : Promise.resolve({});
  });
  element._start();
  element.entryId = "two";
  element.willUpdate(new Map([["entryId","one"]]));
  respond({session_id:"old"});
  await settled();
  assert.equal(element.session, "");
  assert.equal(calls[1].type, "melitta_barista/debug/close");
  assert.equal(calls[1].entry_id,"one");
});
test("confirmed write uses preview token only once and clearing edits drops preview", async () => {
  const calls = [];
  const element = await component(async msg => {
    calls.push(msg);
    return msg.type.endsWith("/preview") ? {confirmation:"one-use", value:2} : {status:"verified"};
  });
  element.session = "s";
  element.op = "write_setting"; element.field = "setting:4"; element.value = "2";
  element._command(false);
  await settled();
  assert.equal(calls.length, 1);
  assert.equal(element.previewPublic().confirmation, undefined);
  element._command(true);
  await settled();
  assert.equal(calls[1].confirmation,"one-use");
  assert.equal(element.preview,null);
  assert.equal(element.result.status, "verified");
});
test("import and decode call only offline operations", async () => {
  const calls = [];
  const element = await component(async msg => { calls.push(msg); return {rows:[],fields:[]}; });
  element.session="s";
  element._import(new Blob(["{}"]));
  await settled();
  element.hex="4852"; element._decode();
  await settled();
  assert.deepEqual(calls.map(x=>x.type.split("/").pop()),["import","decode"]);
});

test("malformed UTF-8 inside ignored JSON metadata is rejected before upload", async () => {
  const calls = [];
  const element = await component(async msg => { calls.push(msg); return {rows:[]}; });
  element._import(new Blob(['{"comment":"', Uint8Array.of(0xff), '"}']));
  await settled();
  assert.deepEqual(calls, []);
  assert.match(element.error, /utf-8/i);
});

test("pasted hex uses the catalog decoder and preserves an inspected offline variant", async () => {
  const queries = [];
  const element = await component(async msg => {
    const action = msg.type.split("/").pop();
    if (action === "open") return {session_id:"s"};
    if (action === "catalog") return {fields:[], profile:"nivona", variant:"778",
      decoder_variants:{nivona:["778","795"],melitta:["barista_ts"]}};
    if (action === "trace") return {rows:[]};
    assert.equal(action, "decode");
    queries.push(msg);
    return {fields:[]};
  });
  element._start(); await settled();
  element.hex = "4852028200000001"; element._decode(); await settled();
  assert.equal(queries[0].profile, "nivona");
  assert.equal(queries[0].variant, "778");
  element._inspect({profile:"nivona",variant:"795",layer:"application",hex:"4858"});
  await settled();
  element._decode(); await settled();
  assert.equal(queries[2].variant, "795");
});
test("two sessions on identical models cannot contribute a combined report", () => {
  const a = {...snapshot([sample("statistic:641",1)]), comparison_id:"A"};
  const b = {...snapshot([sample("statistic:641",0)]), comparison_id:"B"};
  assert.throws(() => compareSamples(a,b),/session/);
});

test("Russian builder and comparison use translated labels and retain diagnostic data", async () => {
  const title = "Предупреждение о фильтре";
  const element = await component(async () => ({resources: {
    "component.melitta_barista.entity.sensor.filter_warning.name": title,
  }}));
  element.lang = "ru";
  element.updated(new Map([["lang", "en"]]));
  await settled();
  const stat = {field:"statistic:641", key:"filter_warning", title:"Filter warning", operations:["read_statistic"]};
  const timer = {field:"setting:13", key:"auto_off_after", title:"Auto Off", operations:["read_setting", "write_setting"],
    options:[{value:4, label:"8 h"}]};
  element.fields = [stat, timer];
  element._chooseField(stat.field);
  assert.match(element._builder(), /Предупреждение о фильтре/);
  assert.match(element._builder(), /Прочитать статистику/);
  element._chooseField(timer.field);
  element.op = "write_setting";
  element.result = {status:"unknown_outcome", read_back:null};
  const builder = element._builder();
  assert.match(builder, /8 ч/);
  assert.match(builder, /Результат записи неизвестен/);
  assert.match(builder, /Прочитать с машины/);
  element.before = snapshot([sample(stat.field, 0)]);
  assert.match(element._snapshots(), /Предупреждение о фильтре · statistic:641/);
  assert.match(element._snapshots(), /До.*0/s);
});

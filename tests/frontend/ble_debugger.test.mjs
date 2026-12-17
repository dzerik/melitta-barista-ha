import assert from "node:assert/strict";
import { test } from "node:test";
import { statusFields } from "../../custom_components/melitta_barista/www/status-fields.js";
import { statusCompletion } from "../../custom_components/melitta_barista/www/status-completion.js";
import { compareSamples, snapshotReport } from "../../custom_components/melitta_barista/www/debug-samples.js";
import * as frames from "../../custom_components/melitta_barista/www/debug-frame.js";
import * as journal from "../../custom_components/melitta_barista/www/debug-journal.js";

test("journal groups only complete verified spans and keeps all four raw chunks", () => {
  const parts = [20, 20, 20, 11].map((len,i) => ({len, ts:i, hex:"ab".repeat(len)}));
  const summary = {cmd:"HC", recipe_id:388, recipe_type:23};
  assert.deepEqual(journal.groupNotifications(parts), parts);
  parts[3] = {...parts[3], wire_size:71, decoded:[summary]};
  const original = structuredClone(parts);
  const grouped = journal.groupNotifications(parts);
  assert.equal(grouped.length,1);
  assert.equal(grouped[0].len,71);
  assert.equal(grouped[0].ts,3);
  assert.deepEqual(grouped[0].parts,parts);
  assert.deepEqual(journal.filterJournal(grouped, new Set(["HC"])).visible,[]);
  assert.deepEqual(journal.filterJournal(grouped, new Set()).counts,[["HC",1]]);
  assert.deepEqual(parts, original);
  assert.deepEqual(journal.groupNotifications(parts.slice(1)),parts.slice(1));
  const mixed = [{...parts[0],decoded:[{cmd:"A"}]},...parts.slice(1)];
  assert.deepEqual(journal.groupNotifications(mixed),mixed);
});

test("hiding a specific Ready reply keeps other statuses and counts repeated samples", () => {
  const ready = {decoded:[{cmd:"HX",codes:[2,0,0,0,0]}],hex:"01"};
  const active = {decoded:[{cmd:"HX",codes:[4,1,1,0,10]}],hex:"02"};
  const mixed = {decoded:[...ready.decoded, {cmd:"A"}],hex:"03",len:17};
  const hidden = new Set(["HX · 2/0/0/0/0"]);
  const view = journal.filterJournal([...Array(28).fill(ready),active,mixed],hidden);
  assert.equal(view.total,31);
  assert.equal(new Map(view.counts).get("HX"),30);
  assert.equal(new Map(view.choices).get("HX · 2/0/0/0/0"),29);
  assert.equal(view.visible.length,2);
  assert.equal(view.visible[0],active);
  assert.deepEqual(view.visible[1].decoded,[{cmd:"A"}]);
  assert.equal(view.visible[1].hex,"");
  assert.equal(mixed.hex,"03");
  assert.deepEqual(journal.filterJournal([active],hidden).counts,[["HX",1],["HX · 2/0/0/0/0",0]]);
  assert.deepEqual(journal.filterJournal([mixed],new Set()).visible,[mixed]);
});

test("monitor filters RX and TX independently without touching export rows", () => {
  const rx = {direction:"rx",operation:"HX",hex:"48580002000000000000"};
  const tx = {direction:"tx",operation:"HX",hex:"4858"};
  const other = {direction:"rx",operation:"HX",hex:"48580003000000000000"};
  const rows = [rx,tx,rx,other];
  const snapshot = structuredClone(rows);
  const specific = journal.filterJournal(rows,new Set(["RX HX · 48580002000000000000"]));
  assert.deepEqual(specific.visible,[tx,other]);
  assert.equal(new Map(specific.counts).get("RX HX · 48580002000000000000"),2);
  assert.deepEqual(journal.filterJournal(rows,new Set(["RX HX"])).visible,[tx]);
  assert.deepEqual(journal.filterJournal(rows,new Set(["TX HX"])).visible,[rx,rx,other]);
  assert.deepEqual(journal.filterJournal(rows,new Set()).visible, snapshot);
  assert.deepEqual(rows,snapshot);
});

const commands = {
  HR: {payload_size: 2, request: ["register"]},
  HW: {payload_size: 6, request: ["register", "value"]},
};
const controls = [
  {field:"setting:22", register:22, key:"brew_temperature", title:"Temperature",
    operations:["read_setting", "write_setting"], options:[{value:0,label:"low"}, {value:2,label:"high"}]},
  {field:"statistic:642", register:642, key:"care_flag_642", operations:["read_statistic"]},
  {field:"setting:112", register:112, key:"auto_on_minutes", operations:["read_setting", "write_setting"],
    min:0, max:59, options:[]},
];

test("builder round trips complete requests and rejects responses and unsupported writes", () => {
  for (const [hex, field, operation, input] of [
    ["48 52 00 16", controls[0], "read_setting", ""],
    ["48 52 02 82", controls[1], "read_statistic", ""],
    ["48 57 00 16 00 00 00 02", controls[0], "write_setting", "2"],
    ["48 57 00 16 00 00 00 00", controls[0], "write_setting", "0"],
    ["48 57 00 70 00 00 00 3B", controls[2], "write_setting", "59"],
  ]) {
    assert.equal(frames.requestFrame(commands, field, operation, input).hex, hex);
    assert.deepEqual(frames.parseRequest(commands, controls, hex.replaceAll(" ", "").toLowerCase()),
      {field:field.field, operation, input});
  }
  for (const bad of ["", "4", "4852001600000002", "4857028200000001", "4857001600000001", "485700700000003c",
    "48570070ffffffff", "48570016", "48520077", "48580016", "48 52 0 016", "48520016zz", "4857001600000002ff"]) {
    assert.equal(frames.parseRequest(commands, controls, bad), null, bad);
  }
  assert.equal(frames.requestFrame(commands, controls[0], "write_setting", "").complete, false);
});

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

const hxSchema = JSON.parse(await readFile(new URL(
  "../../custom_components/melitta_barista/brands/nivona/status.schema.json", import.meta.url), "utf8"));

test("HX fields preserve Melitta byte order and distinguish absent flags from unknown codes", () => {
  const label = key => t(key, "ru");
  const translation = key => ({"status.process.READY": "Готова"})[key];
  const idle = statusFields({process:"READY", progress:0}, [2,0,0,0,0], label, translation);
  assert.deepEqual(idle.map(f => f.name), ["Процесс", "Этап", "Уведомления", "Действие", "Прогресс"]);
  assert.deepEqual(idle.map(f => f.value), ["Готова", "Нет", "Нет", "Нет", "0%"]);
  const other = statusFields({info:["EASY_CLEAN"], progress:50}, [21,71,132,90,50], label, translation);
  assert.deepEqual(other.map(f => f.value),
    ["Код неизвестен", "Код неизвестен", "EASY_CLEAN, Код неизвестен", "Код неизвестен", "50%"]);
  const nivona = statusFields({message:"fill_water", progress:50}, [16,0,4,500], label, translation);
  assert.equal(nivona.length, 4);
  assert.deepEqual(nivona[2], {name:"Сообщение", code:4, value:"fill_water"});
  assert.deepEqual(nivona[3], {name:"Прогресс", code:500, value:"50%"});
});

test("status completion respects the active schema section and preserves other YAML", () => {
  for (const [marked, token, result] of [
    ["processes:\n  -1: |", "READY", "processes:\n  -1: READY"],
    ["phases:\n  1: GRI|NDING  # test", "PREPARE", "phases:\n  1: PREPARE  # test"],
    ["messages:\n  20|", "wait", "messages:\n  20: wait"],
    ["messages:\n  '2': 'tr|'", "trays_missing", "messages:\n  '2': 'trays_missing'"],
    ["phases: {1: GRINDING, 2: co|}", "COFFEE", "phases: {1: GRINDING, 2: COFFEE}"],
  ]) {
    const parts = marked.split("|");
    assert.equal(parts.length, 2, "Expected one cursor marker");
    const text = parts.join(""), pos = parts[0].length;
    const menu = statusCompletion(text, pos, pos, hxSchema);
    assert.ok(menu.values.includes(token), marked);
    assert.equal(text.slice(0,menu.from) + menu.prepend + token + menu.append + text.slice(menu.to), result);
  }
  const text = "processes:\n  3: READY\nphases:\n  1: g";
  assert.deepEqual(statusCompletion(text, text.length, text.length, hxSchema, true).values, ["GRINDING"]);
  for (const source of ["phases:\n  1: WATER # test", "profile: ef1040", "messages:\n  2: wrong\ncustom:\n  2: ", ""]) {
    assert.equal(statusCompletion(source, source.length, source.length, hxSchema), null);
  }
});

async function component(callWS) {
  let componentClass;
  const context = vm.createContext({
    setInterval: () => 1, clearInterval() {}, TextDecoder,
    customElements: { get() {}, define(_name, cls) { componentClass = cls; } },
  });
  const path = new URL("../../custom_components/melitta_barista/www/components/melitta-ble-debugger.js", import.meta.url);
  const module = new vm.SourceTextModule(await readFile(path, "utf8"), {context});
  await module.link(id => {
    const symbols = id.includes("debug-journal") ? journal : id.includes("debug-frame") ? frames : id.includes("debug-samples") ? snapshots :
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
    return msg.type.endsWith("/preview") ? {...msg, confirmation:"one-use", command:"HW",
      encoded_hex:"001600000002"} : {status:"verified"};
  });
  element.session = "s";
  element.commands = commands;
  element.fields = controls;
  element._editHex("48 57 00 16 00 00 00 02");
  element._command(false);
  await settled();
  assert.equal(calls.length, 1);
  assert.equal(element.previewPublic().confirmation, undefined);
  element._command(true);
  await settled();
  assert.equal(calls[1].confirmation,"one-use");
  assert.equal(calls[1].value, 2);
  assert.equal(calls[1].field, "setting:22");
  assert.equal(calls[1].hex, undefined);
  element._command(true);
  assert.equal(calls.length, 2);
  assert.equal(element.preview,null);
  assert.equal(element.result.status, "verified");
});
test("editing bytes invalidates pending previews, malformed requests and mismatched server encodings", async () => {
  const calls = [];
  const element = await component(async msg => {
    calls.push(msg);
    return {...msg, command:"HW", encoded_hex:"001600000002", confirmation:"unused"};
  });
  element.commands = commands;
  element.fields = controls;
  element._editHex("4857001600000002");
  element._command(false);
  element._editHex("4857001600000000");
  await settled();
  assert.equal(element.preview, null);
  element._command(false);
  await settled();
  assert.equal(element.preview, null);
  assert.ok(element.error);
  element._editHex("4857001600000002");
  element._command(false);
  await settled();
  assert.equal(element.preview.confirmation, "unused");
  element._editHex("48570016ff");
  assert.equal(element.preview, null);
  element._command(false);
  element._command(true);
  assert.equal(calls.length, 3);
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

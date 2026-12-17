// Application-layer requests only. BLE framing and approval stay on the server.
function hex(bytes) {
  return Array.from(bytes, b => b.toString(16).padStart(2, "0")).join(" ").toUpperCase();
}

function validValue(field, value) {
  if (!Number.isInteger(value) || value < -2147483648 || value > 2147483647) return false;
  if (field.options?.length) return field.options.some(o => o.value === value);
  return Number.isInteger(field.min) && Number.isInteger(field.max) && value >= field.min && value <= field.max;
}

export function requestFrame(commands, field, operation, input) {
  if (!field?.operations.includes(operation) || !Number.isInteger(field.register) ||
      field.register < 0 || field.register > 32767) return null;
  const write = operation === "write_setting";
  const command = write ? "HW" : "HR";
  const layout = commands?.[command];
  if (layout?.payload_size !== (write ? 6 : 2) ||
      layout.request?.join(",") !== (write ? "register,value" : "register")) return null;
  const value = write && /^-?\d+$/.test(input) ? Number(input) : null;
  const complete = !write || validValue(field, value);
  const bytes = new Uint8Array(2 + layout.payload_size);
  const data = new DataView(bytes.buffer);
  bytes.set([command.charCodeAt(0), command.charCodeAt(1)]);
  data.setInt16(2, field.register);
  if (write && complete) data.setInt32(4, value);
  const parts = [
    {offset: "0–1", type: "ASCII", hex: hex(bytes.slice(0, 2))},
    {offset: "2–3", type: "INT16 BE", hex: hex(bytes.slice(2, 4))},
  ];
  if (write) parts.push({offset: "4–7", type: "INT32 BE", hex: complete ? hex(bytes.slice(4)) : "·· ·· ·· ··"});
  return {
    command, parts, complete, value,
    hex: hex(complete ? bytes : bytes.slice(0, 4)),
    payload: complete ? hex(bytes.slice(2)).replaceAll(" ", "").toLowerCase() : null,
  };
}

export function parseRequest(commands, fields, text) {
  if (typeof text !== "string" || text.length > 64 || !/^(?:\s*[\da-f]{2})+\s*$/i.test(text)) return null;
  const bytes = Uint8Array.from(text.match(/[\da-f]{2}/ig), pair => parseInt(pair, 16));
  if (bytes.length !== 4 && bytes.length !== 8) return null;
  const command = String.fromCharCode(bytes[0], bytes[1]);
  if (command !== "HR" && command !== "HW") return null;
  if (bytes.length !== (command === "HR" ? 4 : 8) || bytes.length !== 2 + commands?.[command]?.payload_size) return null;
  const data = new DataView(bytes.buffer);
  const field = fields.find(f => f.register === data.getInt16(2));
  if (!field) return null;
  const operation = command === "HW" ? "write_setting" :
    field.operations.find(op => op === "read_statistic" || op === "read_setting");
  const input = command === "HW" ? String(data.getInt32(4)) : "";
  const frame = requestFrame(commands, field, operation, input);
  if (!frame?.complete || frame.hex !== hex(bytes)) return null;
  return {field: field.field, operation, input};
}

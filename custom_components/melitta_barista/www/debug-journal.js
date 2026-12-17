// Keep raw notifications intact. Only the parser can mark a completed split frame.
export function groupNotifications(rows) {
  const result = [];
  for (const row of rows) {
    if (!row.wire_size || row.decoded?.length !== 1 || row.len >= row.wire_size) {
      result.push(row);
      continue;
    }
    let start = result.length;
    let size = row.len;
    while (start && size < row.wire_size && !result[start - 1].decoded?.length) {
      size += result[--start].len;
    }
    if (size !== row.wire_size) {
      // The first fragment may have rolled out of the ring or shared a notification.
      result.push(row);
      continue;
    }
    const parts = [...result.splice(start), row];
    result.push({...row, len: size, hex: parts.map(p => p.hex).join(""), parts});
  }
  return result;
}

export function commandLabel(cmd) {
  return ({A:"ACK", N:"NACK", image_transfer:"HI"})[cmd] || cmd || "RAW";
}

function detailFor(reply) {
  if (reply.cmd === "HX") return reply.codes?.join("/");
  if (reply.cmd === "HR") return "#" + reply.register + " = " + reply.value;
  if (reply.cmd === "HC") return "#" + reply.recipe_id + " · " + reply.recipe_type;
  return null;
}

function traceDetail(row) {
  if (row.operation === "HC") return "#" + row.value + " · " + row.recipe_type;
  if (row.operation === "image_transfer") return String(row.value);
  if (row.operation === "A" || row.operation === "N" || !row.hex || row.hex.length <= 4) return null;
  return row.hex.toUpperCase();
}

// Count before search and duplicate folding, including hidden rows. Never count a
// four-notification HC four times. Retain the toggles for temporarily absent types.
export function filterJournal(rows, hidden) {
  const counts = new Map([...hidden].map(key => [key, 0]));
  const choices = new Map();
  const visible = [];
  let total = 0;
  const include = (key, detail) => {
    counts.set(key, (counts.get(key) || 0) + 1);
    total++;
    if (!detail) return !hidden.has(key);
    const specific = key + " · " + detail;
    const count = (choices.get(specific) || 0) + 1;
    choices.set(specific, count);
    if (hidden.has(specific)) counts.set(specific, count);
    return !hidden.has(key) && !hidden.has(specific);
  };
  for (const row of rows) {
    if (row.operation) {
      const key = row.direction.toUpperCase() + " " + commandLabel(row.operation);
      if (include(key, traceDetail(row))) visible.push(row);
    } else if (row.decoded?.length) {
      const decoded = row.decoded.filter(d => include(commandLabel(d.cmd), detailFor(d)));
      if (decoded.length === row.decoded.length) visible.push(row);
      else if (decoded.length) {
        // A notification may contain several commands. Its raw bytes include
        // the hidden ones, so display just the remaining decoded fields.
        visible.push({...row, decoded, hex: "", len: null, parts: undefined});
      }
    } else if (include("RAW")) visible.push(row);
  }
  const byKey = ([a],[b]) => a.localeCompare(b);
  return {visible, counts: [...counts].sort(byKey), choices: [...choices].sort(byKey), total};
}

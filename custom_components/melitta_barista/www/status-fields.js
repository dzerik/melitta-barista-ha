/** Display order follows the wire. The two brands split the third word differently. */
export function statusFields(row, codes, t, serverString) {
  const unknown = t("hx.unknown");
  const none = t("common.no");
  const label = (group, token) => token && token !== "NONE" &&
    (serverString(`status.${group}.${token}`) || token);
  const fields = [
    [t("status.process"), row.care || label("process", row.process) || unknown],
    [t("hx.phase"), label("sub_process", row.phase) || (codes[1] === 0 ? none : unknown)],
  ];
  const action = label("manipulation", row.action);
  if (codes.length === 5) {
    const flags = (row.info || []).map(flag => label("info_message", flag));
    if (codes[2] & ~31) flags.push(unknown);
    fields.push(
      [t("hx.info"), flags.join(", ") || (codes[2] === 0 ? none : unknown)],
      [t("hx.action"), action || (codes[3] === 0 ? none : unknown)],
    );
  } else {
    const meaning = row.message === "unknown" || row.message === "none" ? null : row.message;
    fields.push([t("hx.message"), action || meaning || (codes[2] === 0 ? none : unknown)]);
  }
  const progress = row.progress;
  fields.push([t("hx.progress"), Number.isFinite(progress) && progress >= 0 && progress <= 100
    ? progress + "%" : unknown]);
  return fields.map(([name, value], i) => ({name, value, code: codes[i]}));
}

/** Compare samples by catalog identity even when individual reads failed. */
export function compareSamples(before, after) {
  if (before && after && (!before.comparison_id || before.comparison_id !== after.comparison_id)) {
    throw new Error("Snapshots belong to different machine sessions");
  }
  const first = new Map((before?.samples || []).map(s => [s.field, s]));
  const last = new Map((after?.samples || []).map(s => [s.field, s]));
  return [...new Set([...first.keys(), ...last.keys()])].map(field => {
    const a = first.get(field), b = last.get(field);
    const changed = a?.source === "ble" && b?.source === "ble"
      ? a.raw !== b.raw : null;
    return {field, before: a, after: b, changed};
  });
}

export function sampleText(sample) {
  if (!sample) return "—";
  const value = sample.value ?? "—";
  return `${value}${sample.unit ? " " + sample.unit : ""} [${sample.raw ?? "—"}] · ${sample.source} · ${sample.status} · ${sample.at}${sample.age_seconds == null ? "" : " (" + sample.age_seconds + " s)"}`;
}

/** Build shareable plain text using only the debugger's diagnostic fields. */
export function snapshotReport(before, after) {
  const machine = after ?? before;
  if (!machine) return "";
  return [
    `${machine.model} · ${machine.firmware ?? "—"}`,
    ...compareSamples(before, after).map(row =>
      `${row.field} · ${(row.before ?? row.after).label}\n  A  ${sampleText(row.before)}\n  B  ${sampleText(row.after)}`
    ),
  ].join("\n");
}

/** Omit the private, entry-scoped comparison handle from the downloaded JSON. */
export function publicSnapshot(snapshot) {
  if (!snapshot) return null;
  const {comparison_id, ...report} = snapshot;
  return report;
}

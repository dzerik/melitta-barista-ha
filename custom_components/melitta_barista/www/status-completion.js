/** Locate a numeric HX mapping on the current line without parsing an unfinished draft. */
export function statusCompletion(text, start, end, schema, typing = false) {
  const offset = text.lastIndexOf("\n", start - 1) + 1;
  const line = text.slice(offset).split("\n", 1)[0];
  const comment = line.indexOf("#");
  const content = comment < 0 ? line : line.slice(0, comment);
  if (end > offset + content.length || start < offset) return null;
  const before = text.slice(0, offset);
  const section = /^(processes|phases|messages)\s*:\s*/;
  const header = content.match(section);
  const key = header?.[1] || before.split("\n").reverse()
    .find(s => /^[^\s#]/.test(s))?.match(section)?.[1];
  const options = schema?.properties?.[key]?.additionalProperties?.enum;
  if (!options) return null;

  const pos = start - offset;
  const flow = content.slice(0, pos).includes("{");
  const left = flow ? Math.max(content.lastIndexOf(",", pos - 1), content.lastIndexOf("{", pos - 1)) + 1 : 0;
  if (!flow && !/^\s+/.test(content)) return null;
  const part = content.slice(left).split(/[,}]/, 1)[0];
  const match = part.match(/^(\s*(?:-?\d+|"-?\d+"|'-?\d+')\s*)(:\s*)?(["']?)([a-zA-Z0-9_]*)(["']?)\s*$/);
  if (!match || end > offset + left + part.length) return null;
  const [, code, colon = "", quote, token, closing] = match;
  const from = offset + left + code.length + colon.length + quote.length;
  const to = from + token.length;
  if (typing && (start < from || start > to)) return null;
  const prefix = start === end && (typing || !options.includes(token))
    ? token.slice(0, Math.max(0, start - from)).toLowerCase() : "";
  const matches = options.filter(s => s.toLowerCase().startsWith(prefix));
  if (typing && !matches.length) return null;
  const values = matches.length ? matches : options;
  return {key, from, to, values, active: Math.max(0, values.indexOf(token)),
    prepend: !colon ? ": " : colon === ":" && !quote ? " " : "",
    append: quote && !closing ? quote : ""};
}

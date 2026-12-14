// Test-only module stub loader (design D2).
// Replaces exactly three bare specifiers so index.ts runs under `node --test`
// without installed pi packages; everything else resolves normally.
// ponytail: in-process module hooks (module.register self-registration);
// runtime drift of the real pi API is caught by the S4 smoke, not here.
import { register } from "node:module";

register(import.meta.url);

const SOURCES = {
  "pi-stub:pi-coding-agent": `export const CONFIG_DIR_NAME = ".pi";\n`,
  "pi-stub:typebox": `
const OPTIONAL = Symbol("Optional");
export const Type = {
  Object(properties = {}, opts = {}) {
    const required = Object.entries(properties)
      .filter(([, v]) => !(v && v[OPTIONAL]))
      .map(([k]) => k);
    const out = { type: "object", properties, ...opts };
    if (required.length) out.required = required;
    return out;
  },
  String(opts = {}) { return { type: "string", ...opts }; },
  Number(opts = {}) { return { type: "number", ...opts }; },
  Integer(opts = {}) { return { type: "integer", ...opts }; },
  Boolean(opts = {}) { return { type: "boolean", ...opts }; },
  Array(items, opts = {}) { return { type: "array", items, ...opts }; },
  Optional(schema) { return { ...schema, [OPTIONAL]: true }; },
  Union(schemas, opts = {}) { return { anyOf: schemas, ...opts }; },
  Literal(value) { return { const: value }; },
};
`,
  "pi-stub:pi-ai": `export function StringEnum(values) { return { type: "string", enum: [...values] }; }\n`,
};

const RESOLVE_MAP = new Map([
  ["@earendil-works/pi-coding-agent", "pi-stub:pi-coding-agent"],
  ["typebox", "pi-stub:typebox"],
  ["@earendil-works/pi-ai", "pi-stub:pi-ai"],
]);

export function resolve(specifier, context, nextResolve) {
  const url = RESOLVE_MAP.get(specifier);
  if (url !== undefined) return { url, shortCircuit: true };
  return nextResolve(specifier, context);
}

export function load(url, context, nextLoad) {
  const source = SOURCES[url];
  if (source !== undefined) return { format: "module", source, shortCircuit: true };
  return nextLoad(url, context);
}

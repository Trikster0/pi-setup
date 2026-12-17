// The only executable imports are from the pinned toolchain.
import { readFile, readdir, realpath } from "node:fs/promises";
import { dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { NodeHost, compile, getSourceLocation, listServices } from "@typespec/compiler";
import { isImportStatement, parse } from "@typespec/compiler/ast";
import { getAllHttpServices } from "@typespec/http";
import { getOperationId } from "@typespec/openapi";

const packages = new Set(["@typespec/http", "@typespec/openapi"]);
const root = resolve(process.argv[2] ?? "");
const modules = await realpath(fileURLToPath(new URL("node_modules/", import.meta.url)));
const inDir = (dir, path) => {
  const rel = relative(dir, path);
  return !isAbsolute(rel) && rel !== ".." && !rel.startsWith(".." + sep);
};

// Parse with the same compiler, including decoded paths. Do not let an
// application-controlled config, arbitrary JS import, or network URL load.
async function checkImports(dir) {
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      await checkImports(path);
      continue;
    }
    if (!entry.isFile() || !path.endsWith(".tsp")) throw new Error("unexpected contract file");
    const ast = parse(await readFile(path, "utf8"));
    for (const node of ast.statements) {
      if (!isImportStatement(node)) continue;
      const name = node.path.value;
      if (packages.has(name)) continue;
      const target = resolve(dirname(path), name);
      if (!(name.startsWith("./") || name.startsWith("../")) || !name.endsWith(".tsp") ||
          name.includes("\\") || !inDir(root, target)) {
        throw new Error("неподдерживаемый импорт TypeSpec в " + relative(root, path));
      }
    }
  }
}

try {
  await checkImports(root);
  const host = {
    ...NodeHost,
    readUrl: async () => { throw new Error("сетевые импорты TypeSpec запрещены"); },
    getJsImport: async (path) => {
      const actual = await realpath(path);
      if (!inDir(modules, actual)) throw new Error("разрешены только закреплённые инструменты TypeSpec");
      return NodeHost.getJsImport(actual);
    },
  };
  const program = await compile(host, join(root, "main.tsp"), {
    outputDir: resolve(process.argv[3]),
    emit: ["@typespec/openapi3"],
    options: { "@typespec/openapi3": {
      "openapi-versions": ["3.0.0"], "output-file": "openapi.json", "file-type": "json",
      "omit-unreachable-types": true,
    } },
    warningAsError: true,
  });
  if (program.hasError()) {
    for (const diagnostic of program.diagnostics) {
      const location = getSourceLocation(diagnostic.target);
      const where = location && inDir(root, location.file.path)
        ? relative(root, location.file.path) + ":" + (location.file.getLineAndCharacterOfPosition(location.pos).line + 1)
        : "TypeSpec";
      process.stderr.write(where + ": " + diagnostic.code + " · " + diagnostic.message + "\n");
    }
    process.exitCode = 1;
  } else {
    const [services, diagnostics] = getAllHttpServices(program);
    if (listServices(program).length !== 1 || services.length !== 1 || diagnostics.length) {
      throw new Error("профиль требует один корректный HTTP-сервис с @service");
    }
    const ops = Object.create(null);
    for (const op of services[0].operations) {
      const id = getOperationId(program, op.operation);
      if (!id || !/^[A-Za-z][A-Za-z0-9_]{0,100}$/.test(id) || Object.hasOwn(ops, id)) {
        throw new Error("нужен явный уникальный @operationId: " + op.operation.name);
      }
      ops[id] = { method: op.verb, path: op.path };
    }
    if (!Object.keys(ops).length) throw new Error("нет операций HTTP");
    process.stdout.write(JSON.stringify(ops));
  }
} catch (error) {
  process.stderr.write(String(error.message) + "\n");
  process.exitCode = 1;
}

"""Index local declarations for conservative, file-backed impact analysis."""

import ast
import tomllib
from pathlib import Path

from scenario_spec import digest, fingerprint


def python_symbols(tree):
    functions = {}

    def collect(body, prefix=""):
        for node in body:
            if isinstance(node, ast.ClassDef):
                collect(node.body, prefix + node.name + ".")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                key = prefix + node.name
                if key in functions:
                    return False
                functions[key] = fingerprint([ast.dump(stmt) for stmt in node.body])
                node.body = []
        return True

    if not collect(tree.body):
        return {}
    return {"scope": fingerprint(ast.dump(tree)), "functions": functions}


def walk(node):
    yield node
    for child in node.named_children:
        yield from walk(child)


def rust_index(files, edges, incomplete):
    paths = [p for p in files if p.endswith(".rs")]
    if not paths:
        return {}
    import tree_sitter_rust
    from tree_sitter import Language, Parser

    parser = Parser(Language(tree_sitter_rust.language()))
    crate = None
    if "Cargo.toml" in files:
        cargo = tomllib.loads(Path("Cargo.toml").read_text(encoding="utf-8"))
        crate = cargo.get("lib", {}).get("name") or cargo.get("package", {}).get(
            "name", ""
        ).replace("-", "_")
        if "workspace" in cargo:
            incomplete.append("Cargo.toml")
    symbols = {}
    for path in paths:
        source = Path(path).read_bytes()
        tree = parser.parse(source)
        if tree.root_node.has_error:
            incomplete.append(path)
            continue
        functions = {}
        scope = []
        pos = 0
        for node in walk(tree.root_node):
            if node.type == "function_item" and node.parent.type == "source_file":
                name = node.child_by_field_name("name").text.decode()
                if name in functions:
                    incomplete.append(path)
                body = node.child_by_field_name("body")
                scope.append(source[pos : body.start_byte])
                pos = body.end_byte
                functions[name] = digest(body.text)
            if node.type == "mod_item" and not node.child_by_field_name("body"):
                module = node.child_by_field_name("name").text.decode()
                root = Path(path)
                base = (
                    root.parent
                    if root.stem in ("lib", "main", "mod")
                    else root.with_suffix("")
                )
                candidates = [
                    str(base / (module + ".rs")),
                    str(base / module / "mod.rs"),
                ]
                matches = [p for p in candidates if p in files]
                if len(matches) != 1:
                    incomplete.append(path)
                edges.update((path, p) for p in matches)
            if node.type in ("scoped_identifier", "scoped_use_list", "use_wildcard"):
                parts = node.text.decode().split("::")
                if parts[0] in ("super", "self"):
                    incomplete.append(path)
                if parts[0] in ("crate", crate):
                    if path != "src/lib.rs" and "src/lib.rs" in files:
                        edges.add((path, "src/lib.rs"))
                    for i in range(1, len(parts)):
                        base = "src/" + "/".join(parts[1 : i + 1])
                        for target in (base + ".rs", base + "/mod.rs"):
                            if target in files and target != path:
                                edges.add((path, target))
            if node.type == "macro_invocation" and node.text.startswith(
                (b"include!", b"include_str!", b"include_bytes!")
            ):
                incomplete.append(path)
        scope.append(source[pos:])
        symbols[path] = {"scope": digest(b"".join(scope)), "functions": functions}
    return symbols


def changed_functions(old, new):
    if not old or not new or old["scope"] != new["scope"]:
        return set()
    a, b = old["functions"], new["functions"]
    if a.keys() != b.keys():
        return set()
    return {name for name in a if a[name] != b[name]}

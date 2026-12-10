"""Turn Python source into a connected evidence graph on Relate by Neo4j.

The parser is intentionally small. The interesting part is the shape of the
graph: files, symbols, literals, endpoints, behaviors and evidence connected
so an agent can answer a behavioral question by walking relationships instead
of rereading every file.

Nodes
    File, Symbol, Literal, Endpoint, Behavior, Evidence, Agent, Question
Edges
    DEFINES, IMPORTS, CALLS, USES, TARGETS, DERIVED_FROM, EXHIBITS,
    INVOLVES, FLOWS_TO, CARRIED_BY, WRITES, HAS_EVIDENCE, SUPPORTS,
    ASKED_BY, RESOLVED_BY
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import relate

NODE_LABELS = {
    "Agent", "Behavior", "Endpoint", "Evidence", "File", "Literal",
    "Question", "Symbol",
}
EDGE_TYPES = {
    "ASKED_BY", "CALLS", "CARRIED_BY", "DEFINES", "DERIVED_FROM", "EXHIBITS",
    "FLOWS_TO", "HAS_EVIDENCE", "IMPORTS", "INVOLVES", "RESOLVED_BY",
    "SUPPORTS", "TARGETS", "USES", "WRITES",
}

SECRET_BEHAVIOR = "behavior:secret-read"
USE_BEHAVIOR = "behavior:secret-use"
NETWORK_BEHAVIOR = "behavior:network-egress"
WRITE_BEHAVIOR = "behavior:local-write"

BEHAVIORS = {
    SECRET_BEHAVIOR: ("secret-read", "Reads a secret from the environment"),
    USE_BEHAVIOR: ("secret-use", "Uses a secret obtained from a call"),
    NETWORK_BEHAVIOR: ("network-egress", "Sends an HTTP request"),
    WRITE_BEHAVIOR: ("local-write", "Writes a local file"),
}

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


class ContextGraph:
    """Thin, explicit wrapper around an embedded Relate store."""

    def __init__(self, store: str = ":memory:"):
        self.store = store
        self.db = relate.connect(store)
        self._nodes: dict[str, dict[str, Any]] = {}
        self._edges: list[tuple[str, str, str, dict[str, Any]]] = []

    # -- writes ---------------------------------------------------------
    def node(self, uid: str, *labels: str, **props: Any) -> str:
        labels = tuple(label for label in labels if label in NODE_LABELS)
        if not labels:
            raise ValueError(f"unknown labels for {uid}")
        all_props = {"uid": uid, **props}
        label_text = ":".join(labels)
        self.db.execute(
            f"MERGE (n:{label_text} {{uid: $uid}}) SET n = $props",
            {"uid": uid, "props": all_props},
        )
        self._nodes[uid] = {"uid": uid, "labels": list(labels), "props": all_props}
        return uid

    def edge(self, start: str, rel: str, end: str, **props: Any) -> None:
        if rel not in EDGE_TYPES:
            raise ValueError(f"unknown edge type {rel}")
        uid = f"{rel}:{start}->{end}"
        if "line" in props:
            uid += f":{props['line']}"
        all_props = {"uid": uid, **props}
        self.db.execute(
            "MATCH (a {uid: $start}), (b {uid: $end}) "
            f"MERGE (a)-[r:{rel} {{uid: $uid}}]->(b) SET r = $props",
            {"start": start, "end": end, "uid": uid, "props": all_props},
        )

    # -- reads ----------------------------------------------------------
    def refresh(self) -> None:
        self._nodes = {
            row["uid"]: {
                "uid": row["uid"],
                "labels": row["labels"],
                "props": row["props"],
            }
            for row in self.db.execute(
                "MATCH (n) RETURN n.uid AS uid, labels(n) AS labels, "
                "properties(n) AS props"
            )
        }
        self._edges = [
            (row["a"], row["rel"], row["b"], row["props"] or {})
            for row in self.db.execute(
                "MATCH (a)-[r]->(b) RETURN a.uid AS a, type(r) AS rel, "
                "b.uid AS b, properties(r) AS props"
            )
        ]

    def query(self, cypher: str, **params: Any) -> list[dict[str, Any]]:
        return list(self.db.execute(cypher, params))

    def counts(self) -> dict[str, int]:
        self.refresh()
        out: dict[str, int] = {}
        for node in self._nodes.values():
            for label in node["labels"]:
                out[label] = out.get(label, 0) + 1
        out["relationships"] = len(self._edges)
        return out

    def neighbors(self, uid: str, rel: str | None = None,
                  outgoing: bool = True) -> list[str]:
        self.refresh()
        result = []
        for start, kind, end, _ in self._edges:
            if rel and kind != rel:
                continue
            if outgoing and start == uid:
                result.append(end)
            elif not outgoing and end == uid:
                result.append(start)
        return sorted(set(result))

    def search(self, term: str, limit: int = 12) -> list[dict[str, Any]]:
        return self.query(
            """
            MATCH (n)
            WHERE toLower(coalesce(n.name, '')) CONTAINS toLower($term)
               OR toLower(coalesce(n.path, '')) CONTAINS toLower($term)
               OR toLower(coalesce(n.value, '')) CONTAINS toLower($term)
               OR toLower(coalesce(n.label, '')) CONTAINS toLower($term)
               OR toLower(coalesce(n.url, '')) CONTAINS toLower($term)
               OR toLower(coalesce(n.snippet, '')) CONTAINS toLower($term)
            RETURN n.uid AS uid, labels(n) AS labels, properties(n) AS props
            LIMIT $limit
            """,
            term=term,
            limit=limit,
        )

    def close(self) -> None:
        self.db.close()


# ---------------------------------------------------------------------------
# AST helpers
# ---------------------------------------------------------------------------

def _fold(node: ast.AST, constants: dict[str, str]) -> str | None:
    """Fold string literals, module constants and simple ``+`` concatenation."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _fold(node.left, constants)
        right = _fold(node.right, constants)
        if left is not None and right is not None:
            return left + right
    return None


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _names_in(node: ast.AST) -> set[str]:
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _dict_items(node: ast.AST) -> list[tuple[str, ast.AST]]:
    if not isinstance(node, ast.Dict):
        return []
    return [
        (key.value, value)
        for key, value in zip(node.keys, node.values)
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    ]


def _mentions(node: ast.AST, names: set[str]) -> bool:
    return bool(_names_in(node) & names)


def _literal_kind(value: str) -> str:
    if value.startswith(("http://", "https://")):
        return "url"
    if ("/" in value or "\\" in value) and " " not in value:
        return "path"
    return "constant"


def _module_constants(tree: ast.Module) -> tuple[dict[str, str], dict[str, int]]:
    values: dict[str, str] = {}
    lines: dict[str, int] = {}
    for item in tree.body:
        if (isinstance(item, ast.Assign) and len(item.targets) == 1
                and isinstance(item.targets[0], ast.Name)):
            value = _fold(item.value, values)
            if value is not None:
                name = item.targets[0].id
                values[name] = value
                lines[name] = item.lineno
    return values, lines


def _module_imports(tree: ast.Module) -> list[str]:
    names: list[str] = []
    for item in tree.body:
        if isinstance(item, ast.Import):
            names.extend(alias.name for alias in item.names)
        elif isinstance(item, ast.ImportFrom) and item.module:
            names.append(item.module)
    return names


def _functions(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [
        item for item in tree.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def _snippet(text: str, node: ast.AST, fallback: str) -> str:
    snippet = ast.get_source_segment(text, node) or fallback
    return " ".join(snippet.split())[:180]


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------

def build_graph(source_root: str | Path, store: str = ":memory:") -> ContextGraph:
    """Ingest every ``.py`` file under ``source_root`` into a fresh graph."""
    root = Path(source_root).resolve()
    graph = ContextGraph(store)
    graph.node("agent:re", "Agent", name="re-agent",
               description="Answers source questions with connected evidence")
    for uid, (behavior_id, label) in BEHAVIORS.items():
        graph.node(uid, "Behavior", id=behavior_id, label=label)

    paths = sorted(
        path for path in root.rglob("*.py")
        if "out" not in path.parts and "__pycache__" not in path.parts
    )

    modules: dict[str, dict[str, Any]] = {}
    file_by_module: dict[str, str] = {}

    # Pass 1 - declarations, so call resolution knows every symbol up front.
    for path in paths:
        rel = path.relative_to(root).as_posix()
        module = path.stem
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(path))
        constants, const_lines = _module_constants(tree)
        functions = _functions(tree)
        imports = _module_imports(tree)
        file_uid = graph.node(f"file:{rel}", "File", path=rel, language="python",
                              lines=len(text.splitlines()))
        file_by_module[module] = file_uid
        modules[module] = {
            "path": path, "rel": rel, "text": text, "tree": tree,
            "constants": constants, "const_lines": const_lines,
            "functions": functions, "imports": imports, "file": file_uid,
        }

    global_by_name: dict[str, list[str]] = {}
    for module, info in modules.items():
        for fn in info["functions"]:
            global_by_name.setdefault(fn.name, []).append(f"sym:{module}.{fn.name}")

    # Imported constants are visible for folding even though the module does
    # not define them. Keep this separate from ``constants`` so we do not
    # create duplicate Symbol nodes for imported names.
    for module, info in modules.items():
        visible = dict(info["constants"])
        for item in info["tree"].body:
            if (isinstance(item, ast.ImportFrom) and item.module
                    and item.level == 0):
                source = modules.get(item.module.split(".")[-1])
                if not source:
                    continue
                for alias in item.names:
                    value = source["constants"].get(alias.name)
                    if value is not None:
                        visible[alias.asname or alias.name] = value
        info["visible_constants"] = visible

    def resolve(call: ast.Call, module: str,
                info: dict[str, Any]) -> str | None:
        name = _call_name(call)
        local = [fn for fn in info["functions"] if fn.name == name]
        if local:
            return f"sym:{module}.{name}"
        matches = global_by_name.get(name, [])
        return matches[0] if len(matches) == 1 else None

    for module, info in modules.items():
        rel = info["rel"]
        file_uid = info["file"]
        for name, value in info["constants"].items():
            kind = _literal_kind(value)
            literal_uid = f"lit:{kind}:{value}"
            symbol_uid = f"sym:{module}.{name}"
            graph.node(literal_uid, "Literal", value=value, kind=kind)
            graph.node(symbol_uid, "Symbol", name=f"{module}.{name}",
                       kind="constant", file=rel, line=info["const_lines"][name])
            graph.edge(file_uid, "DEFINES", symbol_uid)
            graph.edge(symbol_uid, "USES", literal_uid)
        for fn in info["functions"]:
            symbol_uid = f"sym:{module}.{fn.name}"
            graph.node(symbol_uid, "Symbol", name=f"{module}.{fn.name}",
                       kind="function", file=rel, line=fn.lineno)
            graph.edge(file_uid, "DEFINES", symbol_uid)
        for imported in info["imports"]:
            target = (file_by_module.get(imported)
                      or file_by_module.get(imported.split(".")[0]))
            if target and target != file_uid:
                graph.edge(file_uid, "IMPORTS", target)

    # Pass 1.5 - which functions read an environment secret, directly.
    secret_functions: dict[str, dict[str, str]] = {}
    for module, info in modules.items():
        for fn in info["functions"]:
            envs: dict[str, str] = {}
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and _call_name(node) == "getenv"
                        and node.args):
                    key = _fold(node.args[0], info["visible_constants"]) or "unknown"
                    envs[f"lit:env:{key}"] = key
            if envs:
                secret_functions[f"sym:{module}.{fn.name}"] = envs

    def tainted_names(fn: ast.AST, module: str,
                      info: dict[str, Any]) -> set[str]:
        tainted: set[str] = set()
        changed = True

        def is_secret(expr: ast.AST) -> bool:
            if isinstance(expr, ast.Name):
                return expr.id in tainted
            if isinstance(expr, ast.Call):
                return (_call_name(expr) == "getenv"
                        or resolve(expr, module, info) in secret_functions)
            return any(is_secret(child) for child in ast.iter_child_nodes(expr))

        while changed:
            changed = False
            for node in ast.walk(fn):
                targets: list[ast.AST] = []
                value: ast.AST | None = None
                if isinstance(node, ast.Assign) and is_secret(node.value):
                    targets = list(node.targets)
                    value = node.value
                elif isinstance(node, ast.AnnAssign) and node.value and is_secret(node.value):
                    targets = [node.target]
                    value = node.value
                if value is None:
                    continue
                for target in targets:
                    if isinstance(target, ast.Name) and target.id not in tainted:
                        tainted.add(target.id)
                        changed = True
        return tainted

    # Pass 2 - calls, data flow, endpoints, writes and evidence.
    for module, info in modules.items():
        rel = info["rel"]
        constants = info["visible_constants"]
        text = info["text"]
        for fn in info["functions"]:
            fn_uid = f"sym:{module}.{fn.name}"
            tainted = tainted_names(fn, module, info)
            direct_env: dict[str, str] = {}
            json_keys: list[tuple[str, int, bool]] = []
            endpoints: list[tuple[str, str, str, int]] = []

            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                name = _call_name(node)
                line = getattr(node, "lineno", 0)
                snippet = _snippet(text, node, name)

                callee = resolve(node, module, info)
                if callee and callee != fn_uid:
                    graph.edge(fn_uid, "CALLS", callee, line=line)

                if name == "getenv" and node.args:
                    key = _fold(node.args[0], constants) or "unknown"
                    literal_uid = f"lit:env:{key}"
                    graph.node(literal_uid, "Literal", value=key, kind="env")
                    graph.edge(fn_uid, "USES", literal_uid, line=line)
                    direct_env[literal_uid] = key
                    _add_evidence(graph, fn_uid, SECRET_BEHAVIOR, rel, line,
                                  snippet, "getenv")

                if name == "Request" and node.args:
                    url = _fold(node.args[0], constants) or "{url}"
                    method = "GET"
                    for keyword in node.keywords:
                        if (keyword.arg == "method"
                                and isinstance(keyword.value, ast.Constant)):
                            method = str(keyword.value.value).upper()
                    endpoints.append(_add_endpoint(
                        graph, fn_uid, rel, line, snippet, method, url,
                        constants))

                elif (name in HTTP_METHODS and node.args
                      and isinstance(node.func, ast.Attribute)
                      and isinstance(node.func.value, ast.Name)
                      and node.func.value.id in {"requests", "session", "client"}):
                    url = _fold(node.args[0], constants) or "{url}"
                    endpoints.append(_add_endpoint(
                        graph, fn_uid, rel, line, snippet, name.upper(), url,
                        constants))

                if name == "dumps" and node.args:
                    for key, value_node in _dict_items(node.args[0]):
                        literal_uid = f"lit:json:{key}"
                        graph.node(literal_uid, "Literal", value=key, kind="json-key")
                        json_keys.append(
                            (literal_uid, line, _mentions(value_node, tainted))
                        )

                if name == "open" and node.args:
                    mode = "r"
                    if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                        mode = str(node.args[1].value)
                    for keyword in node.keywords:
                        if (keyword.arg == "mode"
                                and isinstance(keyword.value, ast.Constant)):
                            mode = str(keyword.value.value)
                    if any(flag in mode for flag in ("w", "a", "x")):
                        path_value = _fold(node.args[0], constants) or "{path}"
                        literal_uid = f"lit:path:{path_value}"
                        graph.node(literal_uid, "Literal", value=path_value, kind="path")
                        graph.edge(fn_uid, "WRITES", literal_uid, line=line)
                        graph.edge(fn_uid, "EXHIBITS", WRITE_BEHAVIOR, line=line)
                        graph.edge(WRITE_BEHAVIOR, "INVOLVES", literal_uid)
                        _add_evidence(graph, fn_uid, WRITE_BEHAVIOR, rel, line,
                                      snippet, "file-write")

            # Secrets can arrive from a called function, not only getenv().
            secrets = dict(direct_env)
            for node in ast.walk(fn):
                if isinstance(node, ast.Call):
                    callee = resolve(node, module, info)
                    if callee in secret_functions:
                        via = callee.split(".")[-1]
                        for literal_uid, key in secret_functions[callee].items():
                            secrets[literal_uid] = key
                            graph.edge(fn_uid, "USES", literal_uid, via=via)
            if secrets:
                behavior_uid = SECRET_BEHAVIOR if direct_env else USE_BEHAVIOR
                graph.edge(fn_uid, "EXHIBITS", behavior_uid)
                for literal_uid in secrets:
                    graph.node(literal_uid, "Literal",
                               value=secrets[literal_uid], kind="env")
                    graph.edge(behavior_uid, "INVOLVES", literal_uid)

            # Field-level flow: secret -> payload field -> endpoint.
            if json_keys:
                if secrets:
                    for secret_uid in secrets:
                        for key_uid, key_line, carries_secret in json_keys:
                            if carries_secret:
                                graph.edge(secret_uid, "FLOWS_TO", key_uid,
                                           line=key_line)
                if len(endpoints) == 1:
                    endpoint_uid, _, _, endpoint_line = endpoints[0]
                    for key_uid, _, _ in json_keys:
                        graph.edge(key_uid, "CARRIED_BY", endpoint_uid,
                                   line=endpoint_line)

    graph.refresh()
    return graph


def _add_endpoint(graph: ContextGraph, fn_uid: str, rel: str, line: int,
                  snippet: str, method: str, url: str,
                  constants: dict[str, str]) -> tuple[str, str, str, int]:
    endpoint_uid = f"endpoint:{method}:{url}"
    graph.node(endpoint_uid, "Endpoint", url=url, method=method)
    graph.edge(fn_uid, "TARGETS", endpoint_uid, line=line)
    graph.edge(fn_uid, "EXHIBITS", NETWORK_BEHAVIOR, line=line)
    graph.edge(NETWORK_BEHAVIOR, "INVOLVES", endpoint_uid)
    _add_evidence(graph, fn_uid, NETWORK_BEHAVIOR, rel, line, snippet, "http-request")
    for name, value in constants.items():
        if name in snippet:
            kind = _literal_kind(value)
            graph.edge(endpoint_uid, "DERIVED_FROM", f"lit:{kind}:{value}", line=line)
    return endpoint_uid, method, url, line


def _add_evidence(graph: ContextGraph, symbol_uid: str, behavior_uid: str,
                  file: str, line: int, snippet: str, kind: str) -> None:
    evidence_uid = f"ev:{file}:{line}:{kind}"
    graph.node(evidence_uid, "Evidence", file=file, line=line,
               snippet=snippet, kind=kind)
    graph.edge(symbol_uid, "HAS_EVIDENCE", evidence_uid)
    graph.edge(evidence_uid, "SUPPORTS", behavior_uid)

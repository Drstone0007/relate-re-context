"""Questions an agent can ask the graph, answered with Cypher traversals."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any

from .graph import (
    ContextGraph, NETWORK_BEHAVIOR, SECRET_BEHAVIOR, WRITE_BEHAVIOR,
)

CITE = {
    "secret-flow": [SECRET_BEHAVIOR, NETWORK_BEHAVIOR],
    "readers": [SECRET_BEHAVIOR, NETWORK_BEHAVIOR],
    "writes": [WRITE_BEHAVIOR],
    "endpoints": [NETWORK_BEHAVIOR],
}


def secret_chains(graph: ContextGraph) -> list[dict[str, Any]]:
    """Literal flow: env secret -> payload field -> endpoint."""
    return graph.query("""
        MATCH p = (secret:Literal {kind: 'env'})-[:FLOWS_TO|CARRIED_BY*1..6]->(e:Endpoint)
        RETURN secret.value AS secret,
               [n IN nodes(p) | coalesce(n.value, n.method + ' ' + n.url,
                                         n.name, n.id)] AS chain,
               e.method AS method, e.url AS url, length(p) AS hops
        ORDER BY hops
    """)


def readers_to_network(graph: ContextGraph) -> list[dict[str, Any]]:
    """Symbols that send HTTP and also reach a function that reads a secret."""
    return graph.query("""
        MATCH (sender:Symbol)-[:TARGETS]->(e:Endpoint)
        MATCH p = (sender)-[:CALLS*0..4]->(reader:Symbol)
        MATCH (reader)-[:EXHIBITS]->(:Behavior {id: 'secret-read'})
        RETURN DISTINCT sender.name AS sender,
               e.method + ' ' + e.url AS endpoint,
               [n IN nodes(p) | n.name] AS call_path,
               length(p) AS hops
        ORDER BY hops, sender
    """)


def endpoint_map(graph: ContextGraph) -> list[dict[str, Any]]:
    """Every endpoint with its senders, payload fields and secrets."""
    return graph.query("""
        MATCH (fn:Symbol)-[:TARGETS]->(e:Endpoint)
        OPTIONAL MATCH (field:Literal)-[:CARRIED_BY]->(e)
        OPTIONAL MATCH (secret:Literal {kind: 'env'})-[:FLOWS_TO*1..3]->(field)
        RETURN e.method AS method, e.url AS url,
               collect(DISTINCT fn.name) AS senders,
               collect(DISTINCT field.value) AS fields,
               collect(DISTINCT secret.value) AS secrets
        ORDER BY url
    """)


def writes(graph: ContextGraph) -> list[dict[str, Any]]:
    """Writes with the config symbol that supplied the path, when known."""
    return graph.query("""
        MATCH (fn:Symbol)-[:WRITES]->(path:Literal)
        OPTIONAL MATCH (path)<-[:USES]-(config:Symbol)
        RETURN fn.name AS writer, path.value AS path, fn.file AS file,
               collect(DISTINCT config.name) AS configured_by
        ORDER BY writer
    """)


def callers(graph: ContextGraph, name: str) -> list[dict[str, Any]]:
    """Who calls a symbol (matched on the short name)."""
    return graph.query("""
        MATCH (caller:Symbol)-[r:CALLS]->(callee:Symbol)
        WHERE callee.name CONTAINS $name
        RETURN caller.name AS caller, callee.name AS callee,
               r.line AS line, caller.file AS file
        ORDER BY caller.name, line
    """, name=name)


def reachable(graph: ContextGraph, name: str) -> list[dict[str, Any]]:
    """Impact set: upstream callers that depend on a symbol, within four hops."""
    return graph.query("""
        MATCH p = (caller:Symbol)-[:CALLS*1..4]->(start:Symbol {name: $name})
        RETURN DISTINCT caller.name AS symbol, length(p) AS hops,
               caller.file AS file
        ORDER BY hops, symbol
    """, name=name)


def evidence_for(graph: ContextGraph, behavior_id: str) -> list[dict[str, Any]]:
    """Evidence lines that support a behavior, with the symbol they belong to."""
    return graph.query("""
        MATCH (fn:Symbol)-[:HAS_EVIDENCE]->(ev:Evidence)
              -[:SUPPORTS]->(:Behavior {id: $behavior})
        RETURN fn.name AS symbol, ev.file AS file, ev.line AS line,
               ev.snippet AS snippet
        ORDER BY file, line
    """, behavior=behavior_id)


def behaviors(graph: ContextGraph) -> list[dict[str, Any]]:
    """Behaviors with their evidence count and involved nodes."""
    return graph.query("""
        MATCH (b:Behavior)
        OPTIONAL MATCH (b)-[:INVOLVES]->(n)
        OPTIONAL MATCH (b)<-[:SUPPORTS]-(ev:Evidence)
        RETURN b.id AS id, b.label AS label,
               collect(DISTINCT coalesce(n.value, n.method + ' ' + n.url, n.id)) AS involves,
               count(DISTINCT ev) AS evidence
        ORDER BY id
    """)


def history(graph: ContextGraph) -> list[dict[str, Any]]:
    """Questions the agent already asked, newest first."""
    return graph.query("""
        MATCH (q:Question)-[:ASKED_BY]->(agent:Agent)
        OPTIONAL MATCH (q)-[:RESOLVED_BY]->(b:Behavior)
        RETURN q.text AS question, q.answer AS answer, q.kind AS kind,
               q.created AS created, agent.name AS agent,
               collect(DISTINCT b.id) AS behaviors
        ORDER BY created DESC
    """)


def find_symbol(graph: ContextGraph, text: str) -> str | None:
    """Pick the longest function name that appears in the question."""
    lower = text.lower()
    best: str | None = None
    for row in graph.query(
        "MATCH (s:Symbol {kind: 'function'}) RETURN s.name AS name ORDER BY name"
    ):
        short = row["name"].split(".")[-1].lower()
        if short in lower and (best is None or len(short) > len(best.split(".")[-1])):
            best = row["name"]
    return best


def _summary(kind: str, rows: list[dict[str, Any]], detail: str) -> str:
    if not rows:
        return "No connected evidence matched that question."
    if kind == "secret-flow":
        parts = []
        for row in rows[:3]:
            chain = " -> ".join(str(item) for item in row["chain"] if item)
            parts.append(chain)
        return " | ".join(parts)
    if kind == "readers":
        parts = []
        for row in rows[:4]:
            chain = " -> ".join(str(node) for node in row["call_path"] if node)
            parts.append(
                f"{row['sender']} sends to {row['endpoint']} "
                f"(secret path: {chain})"
            )
        return "; ".join(parts)
    if kind == "writes":
        parts = []
        for row in rows[:4]:
            config = ", ".join(row["configured_by"])
            suffix = f" (path from {config})" if config else ""
            parts.append(f"{row['writer']} writes {row['path']}{suffix}")
        return "; ".join(parts)
    if kind == "callers":
        return "; ".join(
            f"{row['caller']} calls {row['callee']} at {row['file']}:{row['line']}"
            for row in rows[:4]
        )
    if kind == "impact":
        return f"Changing {detail} affects: " + ", ".join(
            f"{row['symbol']} ({row['hops']} hop{'s' if row['hops'] != 1 else ''})"
            for row in rows[:6]
        )
    if kind == "endpoints":
        parts = []
        for row in rows[:4]:
            fields = ", ".join(row["fields"]) or "no payload"
            secrets = ", ".join(row["secrets"])
            suffix = f"; secrets: {secrets}" if secrets else ""
            parts.append(f"{row['method']} {row['url']} fields: {fields}{suffix}")
        return "; ".join(parts)
    if kind == "evidence":
        return f"{detail}: " + "; ".join(
            f"{row['file']}:{row['line']} {row['snippet']}" for row in rows[:4]
        )
    return f"{len(rows)} nodes matched."


def ask(graph: ContextGraph, text: str) -> dict[str, Any]:
    """Answer a question, store it as a Question node, return the result."""
    lower = text.lower()
    symbol = find_symbol(graph, text)
    behaviors_cited: list[str] = []
    detail = ""

    if symbol and any(word in lower for word in
                      ("change", "changes", "break", "breaks", "impact",
                       "affect", "reach", "blast")):
        kind = "impact"
        rows = reachable(graph, symbol)
        detail = symbol
    elif symbol and "call" in lower:
        kind = "callers"
        rows = callers(graph, symbol.split(".")[-1])
    elif any(word in lower for word in ("write", "writes", "disk", "cache", "save")):
        kind = "writes"
        rows = writes(graph)
    elif any(word in lower for word in
             ("secret", "credential", "token", "api key", "api_key")):
        if "read" in lower and ("send" in lower or "network" in lower):
            kind = "readers"
            rows = readers_to_network(graph)
        else:
            kind = "secret-flow"
            rows = secret_chains(graph)
    elif any(word in lower for word in ("write", "writes", "disk", "cache", "save")):
        kind = "writes"
        rows = writes(graph)
    elif any(word in lower for word in ("endpoint", "http", "network", "url")):
        kind = "endpoints"
        rows = endpoint_map(graph)
    elif "evidence" in lower:
        kind = "evidence"
        rows = evidence_for(graph, SECRET_BEHAVIOR)
        detail = "secret-read"
        behaviors_cited = [SECRET_BEHAVIOR]
    else:
        kind = "search"
        words = re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", text)
        term = max(words, key=len) if words else text
        rows = graph.search(term, limit=12)
        detail = term

    if not behaviors_cited:
        behaviors_cited = CITE.get(kind, [])

    summary = _summary(kind, rows, detail)
    created = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    qid = "q:" + hashlib.sha1(text.strip().lower().encode("utf-8")).hexdigest()[:12]
    graph.node(qid, "Question", id=qid, text=text, kind=kind,
               answer=summary, created=created)
    graph.edge(qid, "ASKED_BY", "agent:re")
    for behavior_uid in behaviors_cited:
        graph.edge(qid, "RESOLVED_BY", behavior_uid)

    return {
        "id": qid,
        "question": text,
        "kind": kind,
        "summary": summary,
        "rows": rows,
        "behaviors": behaviors_cited,
    }

"""CLI: ingest a tree, ask questions, inspect the connected context."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from . import questions
from .graph import ContextGraph, build_graph

DEFAULT_STORE = "out/context.rl"


def _fresh(store: str) -> None:
    if store == ":memory:":
        return
    path = Path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    for candidate in (
        path,
        Path(str(path) + ".wal"),
        Path(str(path) + ".shm"),
        Path(str(path) + "-wal"),
        Path(str(path) + "-shm"),
        Path(str(path) + ".lock"),
    ):
        candidate.unlink(missing_ok=True)


def _open(store: str) -> ContextGraph:
    if store != ":memory:":
        Path(store).parent.mkdir(parents=True, exist_ok=True)
    return ContextGraph(store)


def _print_rows(rows: list[dict[str, Any]]) -> None:
    print(json.dumps(rows, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="recontext",
        description="Build and question a reverse-engineering context graph on Relate.",
    )
    parser.add_argument("--store", default=DEFAULT_STORE,
                        help=f"Relate store file (default: {DEFAULT_STORE})")
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="Index a Python source tree")
    ingest.add_argument("source")
    ingest.add_argument("--store", default=argparse.SUPPRESS)

    ask = sub.add_parser("ask", help="Ask a behavioral question")
    ask.add_argument("question")
    ask.add_argument("--store", default=argparse.SUPPRESS)

    show = sub.add_parser("show", help="Inspect part of the graph")
    show.add_argument("what", choices=[
        "behaviors", "endpoints", "writes", "evidence", "history", "counts",
    ])
    show.add_argument("--behavior", default="secret-read",
                      help="Behavior id for 'show evidence'")
    show.add_argument("--store", default=argparse.SUPPRESS)

    search = sub.add_parser("search", help="Keyword search across node properties")
    search.add_argument("term")
    search.add_argument("--store", default=argparse.SUPPRESS)

    cypher = sub.add_parser("cypher", help="Run a raw Cypher statement")
    cypher.add_argument("statement")
    cypher.add_argument("--store", default=argparse.SUPPRESS)

    export = sub.add_parser("export", help="Write a self-contained graph page")
    export.add_argument("target", nargs="?", default="out/graph.html")
    export.add_argument("--title", default="recontext graph")
    export.add_argument("--store", default=argparse.SUPPRESS)

    args = parser.parse_args(argv)

    if args.command == "ingest":
        _fresh(args.store)
        graph = build_graph(args.source, args.store)
        print(f"Ingested {Path(args.source).resolve()} -> {args.store}")
        for label, count in sorted(graph.counts().items()):
            print(f"  {label:<14} {count}")
        graph.close()
        return 0

    graph = _open(args.store)

    if args.command == "ask":
        result = questions.ask(graph, args.question)
        print(result["summary"])
        print()
        _print_rows(result["rows"])
        print(f"\nstored as {result['id']}")
    elif args.command == "show":
        if args.what == "behaviors":
            _print_rows(questions.behaviors(graph))
        elif args.what == "endpoints":
            _print_rows(questions.endpoint_map(graph))
        elif args.what == "writes":
            _print_rows(questions.writes(graph))
        elif args.what == "evidence":
            _print_rows(questions.evidence_for(graph, args.behavior))
        elif args.what == "history":
            _print_rows(questions.history(graph))
        else:
            for label, count in sorted(graph.counts().items()):
                print(f"{label:<14} {count}")
    elif args.command == "search":
        _print_rows(graph.search(args.term))
    elif args.command == "cypher":
        _print_rows(graph.query(args.statement))
    elif args.command == "export":
        from .export import export_html
        path = export_html(graph, args.target, args.title)
        print(f"Wrote {path} ({path.stat().st_size:,} bytes)")
        print("Open it in any browser. No server or network needed.")

    graph.close()
    return 0

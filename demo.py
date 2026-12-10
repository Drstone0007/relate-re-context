"""Run the whole story: index the sample app, ask questions, inspect evidence."""

from __future__ import annotations

from pathlib import Path

from recontext import questions
from recontext.graph import build_graph

STORE = Path("out/demo.rl")


def fresh(store: Path) -> None:
    store.parent.mkdir(parents=True, exist_ok=True)
    for candidate in (store, Path(str(store) + ".wal"), Path(str(store) + ".shm")):
        candidate.unlink(missing_ok=True)


def section(title: str) -> None:
    print()
    print(title)
    print("-" * len(title))


def main() -> None:
    fresh(STORE)
    graph = build_graph("sample_app", str(STORE))

    section("Indexed context")
    for label, count in sorted(graph.counts().items()):
        print(f"  {label:<14} {count}")

    section("Question 1")
    q1 = questions.ask(
        graph, "Which function reads a secret and sends it over the network?"
    )
    print(f"  {q1['question']}")
    print(f"  -> {q1['summary']}")
    print("  evidence:")
    for row in questions.evidence_for(graph, "secret-read")[:2]:
        print(f"    {row['file']}:{row['line']}  {row['snippet']}")

    section("Question 2")
    q2 = questions.ask(graph, "What happens if I change load_api_key?")
    print(f"  {q2['question']}")
    print(f"  -> {q2['summary']}")

    section("Question 3")
    q3 = questions.ask(graph, "What writes to disk?")
    print(f"  {q3['question']}")
    print(f"  -> {q3['summary']}")

    section("Why the answer is connected")
    for row in graph.query("""
        MATCH (secret:Literal {kind: 'env'})-[:FLOWS_TO]->(field:Literal)
              -[:CARRIED_BY]->(endpoint:Endpoint)
        RETURN secret.value AS secret, field.value AS field,
               endpoint.method + ' ' + endpoint.url AS endpoint
    """):
        print(f"  {row['secret']} -> {row['field']} -> {row['endpoint']}")
    for row in graph.query("""
        MATCH (file:File)-[:IMPORTS]->(dependency:File)
        RETURN file.path AS file, dependency.path AS imports
        ORDER BY file
    """):
        print(f"  {row['file']} imports {row['imports']}")

    section("Questions are part of the graph")
    for row in questions.history(graph):
        print(f"  [{row['kind']}] {row['question']}")
        print(f"          {row['answer']}")

    print()
    print(f"store: {STORE} (open it again with: "
          f"python -m recontext --store {STORE} show history)")
    graph.close()


if __name__ == "__main__":
    main()

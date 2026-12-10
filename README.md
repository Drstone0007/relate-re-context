# recontext

**Connected context for reverse engineering, built on [Relate by Neo4j](https://relatedb.ai/).**

An agent is asked a behavioral question about unfamiliar code: *"Which function
reads a secret and sends it over the network?"* Reading every file gives it a
pile of text. `recontext` gives it a graph of what the code actually does:
which symbols read environment secrets, which payload fields carry those
secrets, which endpoints receive them, what is written to disk, and which
callers depend on a function.

Every answer is a path through evidence. The agent's questions are stored in
the same graph, so the next question starts from accumulated context instead
of a blank page.

> Built for the **Relate by Neo4j Hackathon 2026** — *Context, connected*.

---

## Why a graph?

A file-by-file grep can find `getenv` and `Request` independently. It cannot
tell you that the value from `getenv("APP_API_KEY")` becomes the `token` field
of a JSON payload sent to `POST https://api.example.com/login`, that the same
function caches the response at `cache/session.json`, and that changing the
key loader affects `login` and `run`.

Those are relationships, so they live as relationships:

```
APP_API_KEY ──FLOWS_TO──> token ──CARRIED_BY──> POST /login
     ▲                                             ▲
     └── auth.load_api_key ──CALLS── auth.login ───┘
                                      │
                                      └── WRITES ──> cache/session.json
```

`recontext` is intentionally small: a Python ingester, a question engine, and
a CLI. The point is the shape of the graph and the queries it enables.

---

## How it uses Relate

- **Mode: single file.** The graph lives in one `docs/context.rl` file.
  `relate.connect()` opens it in process, Cypher runs against it directly, and
  the same file reopens on the next run with the questions still in it.
- **Why this mode:** the point is context that travels with an agent. A file can
  be copied, inspected, diffed and deleted like any other artifact, with no
  server, no credentials and no import step.
- **What the graph models:** files, symbols, literals, endpoints, behaviors, and
  the edges that answer behavioral questions (`FLOWS_TO`, `CARRIED_BY`, `CALLS`,
  `WRITES`, `DERIVED_FROM`), plus the agent's own questions with their answers.

The store shipped in this repository is
[`docs/context.rl`](docs/context.rl), generated from `sample_app/`. Rebuild it
with:

```powershell
python -m recontext ingest sample_app --store docs/context.rl
```

---

## Quickstart

```powershell
python -m pip install -r requirements.txt
python demo.py
```

`demo.py` indexes `sample_app/`, asks three questions, prints the evidence,
and leaves a reusable `out/demo.rl` store behind.

Prefer to watch first? [`docs/demo.mp4`](docs/demo.mp4) is a 75-second screen
recording of the CLI: ingest, four questions, the evidence row, and the stored
question history.

Export the whole thing as one interactive page:

```powershell
python -m recontext export out/graph.html
```

Open `out/graph.html` in any browser. Drag to pan, wheel to zoom, hover to
inspect properties, search to filter. The file is self-contained: inline data,
CSS and JavaScript, no server and no network.

Use the CLI on the included sample:

```powershell
python -m recontext ingest sample_app
python -m recontext ask "Where does the API key end up?"
python -m recontext ask "Which function reads a secret and sends it over the network?"
python -m recontext ask "What writes to disk?"
python -m recontext ask "What happens if I change load_api_key?"
python -m recontext show behaviors
python -m recontext show evidence --behavior secret-read
python -m recontext --store out/context.rl show history
```

Point it at another Python repository:

```powershell
python -m recontext ingest C:\path\to\repo --store out/repo.rl
python -m recontext --store out/repo.rl ask "Where does the token go?"
python -m recontext --store out/repo.rl cypher "MATCH (f:File)-[:IMPORTS]->(g:File) RETURN f.path AS file, g.path AS imports"
```

---

## Example session

```text
> python -m recontext ask "Which function reads a secret and sends it over the network?"
auth.login sends to POST https://api.example.com/login
(secret path: auth.login -> auth.load_api_key)

> python -m recontext ask "What writes to disk?"
auth.login writes cache/session.json (path from config.CACHE_PATH)

> python -m recontext ask "What happens if I change load_api_key?"
Changing auth.load_api_key affects: auth.login (1 hop), main.run (2 hops)
```

The same answers are available as rows of a Cypher result, together with the
source line that backs them:

```text
> python -m recontext show evidence --behavior secret-read
[
  {
    "symbol": "auth.load_api_key",
    "file": "auth.py",
    "line": 8,
    "snippet": "os.getenv(\"APP_API_KEY\")"
  }
]
```

---

## Data model

| Node | Meaning | Example |
|---|---|---|
| `File` | A source file | `auth.py` |
| `Symbol` | A function, constant, or import | `auth.login`, `config.CACHE_PATH` |
| `Literal` | A value that matters | `APP_API_KEY`, `token`, `cache/session.json` |
| `Endpoint` | An HTTP target | `POST https://api.example.com/login` |
| `Behavior` | What the code does | `secret-read`, `network-egress`, `local-write` |
| `Evidence` | File, line, snippet backing a claim | `auth.py:8` |
| `Question` | A question the agent asked and its answer | stored across runs |
| `Agent` | Who asked | `re-agent` |

| Edge | From → To | Meaning |
|---|---|---|
| `DEFINES` | `File` → `Symbol` | File declares a symbol |
| `IMPORTS` | `File` → `File` | One file imports another |
| `CALLS` | `Symbol` → `Symbol` | Function call, with line |
| `USES` | `Symbol` → `Literal` | Symbol reads a value |
| `TARGETS` | `Symbol` → `Endpoint` | Function sends a request |
| `DERIVED_FROM` | `Endpoint` → `Literal` | Endpoint URL built from a config value |
| `EXHIBITS` | `Symbol` → `Behavior` | Function performs a behavior |
| `INVOLVES` | `Behavior` → `Literal`/`Endpoint` | What the behavior touches |
| `FLOWS_TO` | `Literal` → `Literal` | Secret flows into a payload field |
| `CARRIED_BY` | `Literal` → `Endpoint` | Payload field travels to an endpoint |
| `WRITES` | `Symbol` → `Literal` | Function writes a path |
| `HAS_EVIDENCE` | `Symbol` → `Evidence` | Source line backing a symbol |
| `SUPPORTS` | `Evidence` → `Behavior` | Line backing a behavior |
| `ASKED_BY` | `Question` → `Agent` | Who asked |
| `RESOLVED_BY` | `Question` → `Behavior` | Which behaviors answered it |

---

## The three queries that do the work

**1. Where does a secret go?**

```cypher
MATCH p = (secret:Literal {kind: 'env'})-[:FLOWS_TO|CARRIED_BY*1..6]->(e:Endpoint)
RETURN secret.value AS secret,
       [n IN nodes(p) | coalesce(n.value, n.method + ' ' + n.url)] AS chain,
       e.method AS method, e.url AS url, length(p) AS hops
ORDER BY hops
```

**2. Which sender also reaches a secret reader?**

```cypher
MATCH (sender:Symbol)-[:TARGETS]->(e:Endpoint)
MATCH p = (sender)-[:CALLS*0..4]->(reader:Symbol)
MATCH (reader)-[:EXHIBITS]->(:Behavior {id: 'secret-read'})
RETURN DISTINCT sender.name AS sender,
       e.method + ' ' + e.url AS endpoint,
       [n IN nodes(p) | n.name] AS call_path, length(p) AS hops
ORDER BY hops, sender
```

**3. What depends on this function?**

```cypher
MATCH p = (caller:Symbol)-[:CALLS*1..4]->(start:Symbol {name: $name})
RETURN DISTINCT caller.name AS symbol, length(p) AS hops, caller.file AS file
ORDER BY hops, symbol
```

Relate runs these directly against the embedded store; no database server,
no import step, no credentials.

---

## What the ingester looks for

- `os.getenv("...")` / `getenv("...")` → `secret-read`
- assignment from a function that reads a secret → `secret-use` (for example
  `api_key = load_api_key()`)
- `json.dumps({...})` fields whose value mentions a tainted variable →
  `FLOWS_TO` + `CARRIED_BY`
- `urllib.request.Request(...)` and `requests`-style `get/post/put/patch/delete`
  calls → `Endpoint` + `network-egress`
- `open(path, "w" | "a" | "x")` → `WRITES` + `local-write`
- local imports → `File -IMPORTS-> File`
- module constants → folded into URLs and paths, so `BASE_URL + "/login"`
  becomes a real endpoint and `CACHE_PATH` stays connected to `config.py`
- direct calls → `CALLS`, which powers call-path and impact queries

All claims that touch source code carry an `Evidence` node with file, line and
snippet.

---

## Explore the graph in a browser

```powershell
python -m recontext export out/graph.html
```

The exporter reads the store with Cypher and writes a single HTML file. Node
colors follow the labels in the data model; hover a node to see its properties,
click to pin it, and use the search box to isolate a term such as `token`.

No external libraries, fonts or network calls. It works from `file://`.

The sample graph is already exported at [`docs/demo-graph.html`](docs/demo-graph.html),
and published at
<https://drstone0007.github.io/relate-re-context/demo-graph.html>.

---

## Checks

```powershell
python -m unittest discover -s tests -v
```

The tests rebuild the sample graph in memory and check the secret chain, the
sender-to-reader path, the configured write path, the impact set, question
storage and the self-contained export.

---

## Project layout

```text
relate-re-context/
├── demo.py                 # end-to-end story on the sample app
├── sample_app/             # intentionally naive demo target
│   ├── config.py
│   ├── auth.py
│   ├── sync.py
│   └── main.py
├── recontext/
│   ├── graph.py            # ingester + Relate wrapper
│   ├── questions.py        # Cypher queries and question storage
│   ├── export.py           # one-file interactive HTML graph
│   ├── cli.py              # ingest / ask / show / search / cypher / export
│   └── __main__.py
├── tests/
│   └── test_recontext.py   # sample findings and export checks
├── pyproject.toml          # installable package, `recontext` command
├── SUBMISSION.md           # Devpost copy and demo script
├── LICENSE                 # MIT
├── requirements.txt
└── out/                    # generated .rl stores and HTML (git-ignored)
```

---

## Design notes and honest limits

- **Python only, top-level functions.** Nested functions, lambdas, decorators,
  dynamic imports and aliasing are not modeled.
- **Taint is deliberately small.** It tracks direct `getenv`, assignments from
  secret-reading functions, and payload fields whose value mentions a tainted
  name. It does not taint across function parameters (`upload(session_body)`
  is not flagged as receiving the session), so the graph shows the call edge
  and leaves that step for the agent to inspect.
- **Flow-insensitive within a function.** If a variable is tainted anywhere,
  its use in a payload is flagged.
- **One endpoint per function** is required before fields are linked to an
  endpoint; functions that send to several endpoints are left unlinked rather
  than over-claimed.
- **Ambiguous call names** (same function name in several modules) are skipped
  instead of guessed.
- This is **not a SAST replacement**. It is an evidence graph that makes an
  agent's next question cheaper and its answer inspectable.

---

## Why Relate

- One `.rl` file, embedded in the process — the whole context travels with the
  agent and works offline.
- Real Cypher, including variable-length paths and `shortestPath`, so the
  questions above are queries rather than hand-written traversal code.
- Durable across runs: `out/context.rl` reopens with the questions and answers
  already in it.
- No server, no signup, no connection string — a good fit for a local coding
  agent that needs to remember what it learned about a repository.

## Next steps

- Expose `questions.ask`, `search` and `evidence_for` as MCP tools so any
  agent can query the graph directly.
- Add tree-sitter ingestion for JavaScript/TypeScript, Go and Rust.
- Interprocedural taint through parameters and return values.
- Ingest two revisions and diff their graphs to review a change by behavior,
  not by diff lines.

## License

MIT. See [LICENSE](LICENSE).

Submission notes and a 90-second demo script live in
[SUBMISSION.md](SUBMISSION.md).

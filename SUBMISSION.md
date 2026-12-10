# Devpost submission copy

> Published at <https://github.com/Drstone0007/relate-re-context>, with the
> walkthrough recorded at `docs/demo.mp4`. Remaining: paste these fields into
> Devpost. Deadline: Dec 12, 2026, 3:00am GMT+1.

## Project name

recontext

## Tagline

Connected context for reverse engineering: an agent asks what the code does, and Relate answers with a path of evidence.

## Inspiration

Reverse engineering starts with a behavioral question, not a file. "Which function reads a secret and sends it over the network?" A coding agent can grep for `getenv` and `Request`, but it still has to reconstruct how the value moves between them, which config supplied the URL, what gets written to disk, and which callers depend on the change.

Those are relationships. A graph is the natural place to put them, and Relate makes that graph small enough to live beside the agent as one embedded file.

## What it does

`recontext` indexes a Python source tree into a property graph:

- files, functions, constants and literals
- HTTP endpoints and the payload fields they receive
- behaviors such as `secret-read`, `network-egress` and `local-write`
- source evidence for every behavioral claim
- the agent's questions and answers, stored in the same graph

Then it answers questions by traversing relationships:

```text
> recontext ask "Where does the API key end up?"
APP_API_KEY -> token -> POST https://api.example.com/login

> recontext ask "Which function reads a secret and sends it over the network?"
auth.login sends to POST https://api.example.com/login
(secret path: auth.login -> auth.load_api_key)

> recontext ask "What writes to disk?"
auth.login writes cache/session.json (path from config.CACHE_PATH)

> recontext ask "What happens if I change load_api_key?"
Changing auth.load_api_key affects: auth.login (1 hop), main.run (2 hops)
```

Every answer can be drilled down to a file, line and snippet. The graph is a single `.rl` file that reopens with the question history intact.

It also exports the whole graph to one self-contained HTML page: drag, zoom, hover, search, inspect properties. No server and no network.

## How I built it

- Python 3.12 and the `relate-db` package. Relate is embedded in the process; there is no database server to start.
- A small AST ingester walks module declarations, folds constants (including imported ones such as `BASE_URL` and `CACHE_PATH`), resolves local calls, and records endpoints, payload fields, writes and evidence.
- Secrets are tracked from `getenv` and from calls to functions that read secrets. A payload field is connected to an endpoint only when the function has one endpoint, which avoids over-claiming.
- Cypher queries do the interesting work: variable-length `FLOWS_TO|CARRIED_BY` paths for the secret journey, a directed `CALLS` path from a sender to a secret reader, and reverse `CALLS` paths for impact.
- Questions are written back as `Question` nodes with `ASKED_BY` and `RESOLVED_BY` edges, so the next session starts with context instead of a blank page.
- The exporter reads the store with Cypher and writes one HTML file with inline data, CSS and a small canvas force layout.

## Challenges

- **Keeping claims honest.** A graph makes it easy to imply more than the parser knows. The project separates `secret-read` from `secret-use`, attaches evidence to behavior, requires a single endpoint before linking payload fields, and lists its limits in the README.
- **Resolving values across files.** `BASE_URL + "/login"` only becomes a real endpoint after imported constants are folded into the module that uses them.
- **Making the graph legible.** A list of triples is not an explanation. The CLI returns both a one-line answer and the rows behind it, and the HTML export makes the same structure explorable.

## Accomplishments

- A working end-to-end path from source tree to stored graph to behavioral answer to evidence.
- Real Cypher traversals, not hand-written graph walks: variable-length paths, optional matches, aggregation, reverse call paths.
- Persistence that matters to an agent: questions and answers survive in the `.rl` file.
- A reusable shape: point the ingester at another Python repository, or expose the question engine through MCP next.
- Tests that lock the sample findings and the export.

## What I learned

- The useful unit for an agent is not a document chunk; it is an answer with a path and a source line.
- Embedded graph databases fit local agents well. There is no connection string to manage, and the context file can be copied, inspected or deleted like any other artifact.
- Small, explicit graph schemas beat clever inference when the output is a security claim.

## What's next

- Expose `ask`, `search` and `evidence_for` as MCP tools so any agent can query the graph directly.
- Add tree-sitter ingestion for JavaScript/TypeScript, Go and Rust.
- Track taint through parameters and return values, so `upload(session)` is connected to the login response.
- Ingest two revisions and diff their graphs: review a change by behavior, not by diff lines.

## Built with

Python, Relate by Neo4j (`relate-db`), Cypher, HTML canvas, JavaScript, `unittest`.

## Try it

```powershell
cd relate-re-context
python -m pip install -r requirements.txt
python demo.py
python -m recontext export out/graph.html
```

Open `out/graph.html` in a browser.

Repository contents: `README.md` for the data model and query examples, `tests/` for the checks, `docs/context.rl` for the committed Relate store, `docs/demo.mp4` for the walkthrough, `LICENSE` (MIT).

Repository URL: `<add the public GitHub URL before submitting>`

---

## Judging map

| Challenge ask | Where it shows up |
|---|---|
| Connected data helps find relationships that matter | `FLOWS_TO`, `CARRIED_BY`, `CALLS`, `WRITES`, `DERIVED_FROM` |
| Agent-ready | answers, evidence, stored questions, Python API and CLI |
| Relate as an embedded library | one `.rl` file, no server, offline |
| Share code and documentation | README, tests, MIT license, one-file HTML export |
| New project or extension | new project built for this hackathon |

## Demo script

The recording is at `docs/demo.mp4` (75 seconds, no narration, real CLI output).

1. **0:00** Show the graph export. "This is a small Python app, seen as connected context: files, functions, secrets, endpoints, bytes written to disk."
2. **0:10** Run `python -m recontext ask "Where does the API key end up?"` Show `APP_API_KEY -> token -> POST /login`.
3. **0:25** Run the secret-reader question. Point out `auth.login` sends, `auth.load_api_key` reads, and the call path connects them.
4. **0:40** Ask what writes to disk. Show `cache/session.json` and `config.CACHE_PATH`.
5. **0:50** Ask what changes if `load_api_key` changes. Show `auth.login` and `main.run`.
6. **1:00** Show `show evidence` with `auth.py:8`.
7. **1:10** Show `show history`: the questions are nodes in the same file.
8. **1:20** Close on the README: one embedded `.rl` file, no server, Cypher traversals, MIT license.

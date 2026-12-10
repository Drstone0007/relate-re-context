"""Export the graph to one self-contained, interactive HTML page."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .graph import ContextGraph

PALETTE = {
    "Agent": "#22d3ee",
    "Behavior": "#a78bfa",
    "Endpoint": "#f472b6",
    "Evidence": "#94a3b8",
    "File": "#60a5fa",
    "Literal": "#fbbf24",
    "Question": "#fb7185",
    "Symbol": "#34d399",
}

EDGE_COLORS = {
    "CALLS": "#64748b",
    "FLOWS_TO": "#fbbf24",
    "CARRIED_BY": "#f472b6",
    "WRITES": "#34d399",
    "TARGETS": "#f472b6",
    "IMPORTS": "#475569",
    "HAS_EVIDENCE": "#94a3b8",
    "SUPPORTS": "#94a3b8",
    "DEFINES": "#334155",
    "USES": "#475569",
    "INVOLVES": "#6d28d9",
    "DERIVED_FROM": "#475569",
    "ASKED_BY": "#fb7185",
    "RESOLVED_BY": "#fb7185",
}


def _title(props: dict[str, Any], uid: str) -> str:
    for key in ("name", "value", "url", "text", "snippet", "path", "id"):
        if props.get(key):
            return str(props[key])
    return uid


def graph_payload(graph: ContextGraph) -> dict[str, Any]:
    nodes = graph.query(
        "MATCH (n) RETURN n.uid AS id, labels(n) AS labels, properties(n) AS props"
    )
    edges = graph.query(
        "MATCH (a)-[r]->(b) RETURN a.uid AS source, b.uid AS target, "
        "type(r) AS type"
    )
    out_nodes = []
    for row in nodes:
        props = row["props"] or {}
        label = row["labels"][0] if row["labels"] else "Node"
        out_nodes.append({
            "id": row["id"],
            "label": label,
            "title": _title(props, row["id"]),
            "props": props,
        })
    seen: set[tuple[str, str, str]] = set()
    out_links = []
    for row in edges:
        key = (row["source"], row["target"], row["type"])
        if key in seen:
            continue
        seen.add(key)
        out_links.append({
            "source": row["source"],
            "target": row["target"],
            "type": row["type"],
        })
    return {"nodes": out_nodes, "links": out_links}


def export_html(graph: ContextGraph, target: str | Path,
                title: str = "recontext graph") -> Path:
    payload = graph_payload(graph)
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    labels = {node["label"] for node in payload["nodes"]}
    legend = [
        {"label": label, "color": PALETTE.get(label, "#cbd5e1")}
        for label in sorted(labels)
    ]
    page = (TEMPLATE
            .replace("__TITLE__", html.escape(title))
            .replace("__LEGEND__", json.dumps(legend).replace("</", "<\\/"))
            .replace("__PALETTE__", json.dumps(PALETTE))
            .replace("__EDGE_COLORS__", json.dumps(EDGE_COLORS))
            .replace("__DATA__", data))
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    return path


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #0b1020;
    --panel: #111a2e;
    --line: #22304a;
    --text: #e5edf8;
    --muted: #8fa3bf;
    --accent: #fbbf24;
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; }
  body {
    background: radial-gradient(circle at 20% 10%, #16223c 0%, var(--bg) 45%);
    color: var(--text);
    font: 14px/1.45 ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
    overflow: hidden;
  }
  header {
    position: fixed; inset: 0 0 auto 0; z-index: 3;
    display: flex; align-items: center; gap: 16px; flex-wrap: wrap;
    padding: 14px 18px;
    background: linear-gradient(180deg, rgba(11,16,32,.96), rgba(11,16,32,.72));
    border-bottom: 1px solid var(--line);
    backdrop-filter: blur(8px);
  }
  h1 { font-size: 16px; margin: 0; letter-spacing: .2px; }
  .tag {
    font-size: 11px; color: var(--accent); border: 1px solid #4a3a12;
    background: #1d1709; padding: 2px 7px; border-radius: 999px;
    text-transform: uppercase; letter-spacing: .8px;
  }
  .stats { color: var(--muted); font-size: 12px; }
  .spacer { flex: 1 1 auto; }
  input[type="search"] {
    width: min(260px, 42vw); padding: 7px 10px;
    color: var(--text); background: #0d1526;
    border: 1px solid var(--line); border-radius: 8px; outline: none;
  }
  input[type="search"]:focus { border-color: #3b82f6; }
  #legend {
    position: fixed; left: 14px; bottom: 14px; z-index: 3;
    display: flex; gap: 6px; flex-wrap: wrap; max-width: min(540px, 70vw);
    padding: 8px 10px; border: 1px solid var(--line); border-radius: 10px;
    background: rgba(17,26,46,.9);
  }
  .chip { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; color: var(--muted); }
  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  #graph { display: block; width: 100vw; height: 100vh; cursor: grab; }
  #graph.dragging { cursor: grabbing; }
  #tooltip {
    position: fixed; z-index: 4; display: none; max-width: min(420px, 86vw);
    padding: 10px 12px; border: 1px solid #2b3b58; border-radius: 10px;
    background: rgba(9,14,27,.97); box-shadow: 0 18px 40px rgba(0,0,0,.45);
    pointer-events: none;
  }
  .tt-title { font-weight: 650; overflow-wrap: anywhere; }
  .tt-meta { color: var(--muted); font-size: 11px; margin: 2px 0 6px; text-transform: uppercase; letter-spacing: .7px; }
  #tooltip pre {
    margin: 0; max-height: 170px; overflow: auto; white-space: pre-wrap;
    color: #c7d4e8; font: 11px/1.45 ui-monospace, "Cascadia Code", Consolas, monospace;
  }
  footer {
    position: fixed; right: 14px; bottom: 14px; z-index: 3;
    color: #687b98; font-size: 11px; text-align: right;
  }
  @media (max-width: 700px) {
    header { gap: 8px; padding: 10px 12px; }
    .stats { width: 100%; order: 3; }
    footer { display: none; }
  }
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <span class="tag">Relate</span>
  <span class="stats" id="stats"></span>
  <span class="spacer"></span>
  <label for="search" style="position:absolute;left:-9999px">Search nodes</label>
  <input id="search" type="search" placeholder="Search nodes..." autocomplete="off">
</header>
<canvas id="graph" aria-label="Interactive graph of code context"></canvas>
<div id="legend" aria-label="Node types"></div>
<div id="tooltip" role="status"></div>
<footer>drag to pan · wheel to zoom · hover to inspect · double-click to reset</footer>
<script>
const DATA = __DATA__;
const LEGEND = __LEGEND__;
const PALETTE = __PALETTE__;
const EDGE_COLORS = __EDGE_COLORS__;

const canvas = document.getElementById('graph');
const ctx = canvas.getContext('2d');
const tooltip = document.getElementById('tooltip');
const stats = document.getElementById('stats');
const search = document.getElementById('search');
const legend = document.getElementById('legend');

const nodes = DATA.nodes.map((node) => ({
  ...node,
  x: (Math.random() - 0.5) * 520,
  y: (Math.random() - 0.5) * 360,
  vx: 0, vy: 0, r: 6
}));
const byId = new Map(nodes.map((node) => [node.id, node]));
const links = DATA.links.filter((link) => byId.has(link.source) && byId.has(link.target));
const degree = new Map(nodes.map((node) => [node.id, 0]));
for (const link of links) {
  degree.set(link.source, (degree.get(link.source) || 0) + 1);
  degree.set(link.target, (degree.get(link.target) || 0) + 1);
}
for (const node of nodes) {
  node.r = 5 + Math.min(9, Math.sqrt(degree.get(node.id) || 0) * 2.2);
  node.hay = `${node.title} ${node.label} ${node.id} ${JSON.stringify(node.props)}`.toLowerCase();
}

stats.textContent = `${nodes.length} nodes · ${links.length} relationships`;
legend.innerHTML = '';
for (const item of LEGEND) {
  const chip = document.createElement('span');
  chip.className = 'chip';
  const dot = document.createElement('span');
  dot.className = 'dot';
  dot.style.background = item.color;
  chip.append(dot, document.createTextNode(item.label));
  legend.append(chip);
}

let view = { x: 0, y: 0, k: 1 };
let hovered = null;
let pinned = null;
let dragging = null;
let panning = null;
let query = '';
let w = 0, h = 0, dpr = 1;
const CORE = new Set(['File', 'Symbol', 'Endpoint', 'Behavior', 'Question', 'Agent']);

function resize() {
  dpr = window.devicePixelRatio || 1;
  w = canvas.clientWidth;
  h = canvas.clientHeight;
  canvas.width = Math.floor(w * dpr);
  canvas.height = Math.floor(h * dpr);
  if (!view.x && !view.y) {
    view.x = w / 2;
    view.y = h / 2;
  }
}
window.addEventListener('resize', resize);
resize();

function world(px, py) {
  return { x: (px - view.x) / view.k, y: (py - view.y) / view.k };
}

function step() {
  for (const link of links) {
    const a = byId.get(link.source);
    const b = byId.get(link.target);
    let dx = b.x - a.x;
    let dy = b.y - a.y;
    let dist = Math.hypot(dx, dy) || 0.01;
    const force = (dist - 105) * 0.0022;
    dx = dx / dist * force;
    dy = dy / dist * force;
    a.vx += dx; a.vy += dy;
    b.vx -= dx; b.vy -= dy;
  }
  for (let i = 0; i < nodes.length; i += 1) {
    const a = nodes[i];
    for (let j = i + 1; j < nodes.length; j += 1) {
      const b = nodes[j];
      let dx = b.x - a.x;
      let dy = b.y - a.y;
      const dist2 = dx * dx + dy * dy || 0.01;
      const dist = Math.sqrt(dist2);
      if (dist > 420) continue;
      const force = Math.min(38, 1650 / dist2) / dist;
      dx *= force; dy *= force;
      a.vx -= dx; a.vy -= dy;
      b.vx += dx; b.vy += dy;
    }
  }
  for (const node of nodes) {
    node.vx -= node.x * 0.00055;
    node.vy -= node.y * 0.00055;
    node.vx *= 0.86;
    node.vy *= 0.86;
    if (node !== dragging) {
      node.x += Math.max(-14, Math.min(14, node.vx));
      node.y += Math.max(-14, Math.min(14, node.vy));
    }
  }
}

function neighborsOf(node) {
  const out = new Set([node.id]);
  for (const link of links) {
    if (link.source === node.id) out.add(link.target);
    if (link.target === node.id) out.add(link.source);
  }
  return out;
}

function matches(node) {
  if (!query) return true;
  return node.hay.includes(query);
}

function draw() {
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.save();
  ctx.translate(view.x, view.y);
  ctx.scale(view.k, view.k);

  const focus = hovered || pinned;
  const near = focus ? neighborsOf(focus) : null;

  for (const link of links) {
    const a = byId.get(link.source);
    const b = byId.get(link.target);
    const active = query && (matches(a) || matches(b));
    const lit = focus && (a.id === focus.id || b.id === focus.id);
    ctx.globalAlpha = lit ? 0.95 : (focus || query) ? (active ? 0.4 : 0.07) : 0.34;
    ctx.strokeStyle = EDGE_COLORS[link.type] || '#475569';
    ctx.lineWidth = (lit ? 2.2 : 1.1) / view.k;
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
  }

  for (const node of nodes) {
    const active = matches(node);
    const lit = !focus || near.has(node.id);
    ctx.globalAlpha = (focus || query) ? (lit ? (active ? 1 : 0.16) : 0.08) : 1;
    ctx.beginPath();
    ctx.arc(node.x, node.y, node.r, 0, Math.PI * 2);
    ctx.fillStyle = PALETTE[node.label] || '#cbd5e1';
    ctx.fill();
    ctx.lineWidth = (node === focus || node === pinned ? 2.4 : 1) / view.k;
    ctx.strokeStyle = node === focus ? '#ffffff' : 'rgba(255,255,255,.42)';
    ctx.stroke();

    if (CORE.has(node.label) || node === focus || (focus && near.has(node.id)) || (query && active && node.label !== 'Evidence')) {
      const text = node.title.length > 30 ? `${node.title.slice(0, 29)}…` : node.title;
      ctx.font = '11px ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.lineWidth = 3 / view.k;
      ctx.strokeStyle = 'rgba(11,16,32,.92)';
      ctx.strokeText(text, node.x, node.y + node.r + 3);
      ctx.fillStyle = '#c9d6e8';
      ctx.fillText(text, node.x, node.y + node.r + 3);
    }
  }
  ctx.restore();
  ctx.globalAlpha = 1;
}

function frame() {
  step();
  draw();
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

function findNode(px, py) {
  const point = world(px, py);
  for (let i = nodes.length - 1; i >= 0; i -= 1) {
    const node = nodes[i];
    if (Math.hypot(node.x - point.x, node.y - point.y) <= node.r + 5) return node;
  }
  return null;
}

function showTooltip(node, px, py) {
  tooltip.replaceChildren();
  const title = document.createElement('div');
  title.className = 'tt-title';
  title.textContent = node.title;
  const meta = document.createElement('div');
  meta.className = 'tt-meta';
  meta.textContent = `${node.label} · ${node.id}`;
  const pre = document.createElement('pre');
  pre.textContent = JSON.stringify(node.props, null, 2).slice(0, 900);
  tooltip.append(title, meta, pre);
  tooltip.style.display = 'block';
  const width = Math.min(420, window.innerWidth * 0.86);
  const left = Math.min(px + 16, window.innerWidth - width - 12);
  const top = Math.min(py + 16, window.innerHeight - 220);
  tooltip.style.left = `${Math.max(12, left)}px`;
  tooltip.style.top = `${Math.max(64, top)}px`;
}

canvas.addEventListener('mousemove', (event) => {
  const rect = canvas.getBoundingClientRect();
  const px = event.clientX - rect.left;
  const py = event.clientY - rect.top;
  if (dragging) {
    const point = world(px, py);
    dragging.x = point.x;
    dragging.y = point.y;
    dragging.vx = 0;
    dragging.vy = 0;
    showTooltip(dragging, px, py);
    return;
  }
  if (panning) {
    view.x += px - panning.x;
    view.y += py - panning.y;
    panning = { x: px, y: py };
    return;
  }
  hovered = findNode(px, py);
  if (hovered) {
    showTooltip(hovered, px, py);
  } else if (pinned) {
    showTooltip(pinned, px, py);
  } else {
    tooltip.style.display = 'none';
  }
});

canvas.addEventListener('mousedown', (event) => {
  const rect = canvas.getBoundingClientRect();
  const px = event.clientX - rect.left;
  const py = event.clientY - rect.top;
  const node = findNode(px, py);
  if (node) {
    dragging = node;
    pinned = node;
    canvas.classList.add('dragging');
  } else {
    panning = { x: px, y: py };
    pinned = null;
  }
});

window.addEventListener('mouseup', () => {
  dragging = null;
  panning = null;
  canvas.classList.remove('dragging');
});

canvas.addEventListener('wheel', (event) => {
  event.preventDefault();
  const rect = canvas.getBoundingClientRect();
  const px = event.clientX - rect.left;
  const py = event.clientY - rect.top;
  const before = world(px, py);
  const factor = event.deltaY < 0 ? 1.12 : 1 / 1.12;
  view.k = Math.max(0.28, Math.min(3.2, view.k * factor));
  view.x = px - before.x * view.k;
  view.y = py - before.y * view.k;
}, { passive: false });

canvas.addEventListener('dblclick', () => {
  view = { x: w / 2, y: h / 2, k: 1 };
  pinned = null;
  hovered = null;
  tooltip.style.display = 'none';
});

search.addEventListener('input', () => {
  query = search.value.trim().toLowerCase();
});

canvas.addEventListener('mouseleave', () => {
  hovered = null;
  if (!pinned) tooltip.style.display = 'none';
});
</script>
</body>
</html>
"""

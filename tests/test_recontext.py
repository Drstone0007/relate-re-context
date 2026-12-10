"""End-to-end checks for the sample graph. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from recontext import questions
from recontext.export import export_html, graph_payload
from recontext.graph import build_graph

ROOT = Path(__file__).resolve().parents[1]


class RecontextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = build_graph(ROOT / "sample_app", ":memory:")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.graph.close()

    def test_indexes_the_expected_shape(self) -> None:
        counts = self.graph.counts()
        self.assertEqual(counts["File"], 4)
        self.assertEqual(counts["Endpoint"], 2)
        self.assertEqual(counts["Behavior"], 4)
        self.assertGreaterEqual(counts["relationships"], 40)

    def test_secret_reaches_exactly_one_payload_field(self) -> None:
        rows = questions.secret_chains(self.graph)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["secret"], "APP_API_KEY")
        self.assertEqual(row["chain"], [
            "APP_API_KEY", "token", "POST https://api.example.com/login",
        ])

    def test_sender_reaches_the_secret_reader(self) -> None:
        rows = questions.readers_to_network(self.graph)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sender"], "auth.login")
        self.assertIn("auth.load_api_key", rows[0]["call_path"])

    def test_write_keeps_its_config_source(self) -> None:
        rows = questions.writes(self.graph)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["path"], "cache/session.json")
        self.assertEqual(rows[0]["configured_by"], ["config.CACHE_PATH"])

    def test_impact_walks_upstream_callers(self) -> None:
        rows = questions.reachable(self.graph, "auth.load_api_key")
        symbols = {row["symbol"] for row in rows}
        self.assertEqual(symbols, {"auth.login", "main.run"})

    def test_question_is_stored_in_the_graph(self) -> None:
        result = questions.ask(self.graph, "What writes to disk?")
        self.assertEqual(result["kind"], "writes")
        history = questions.history(self.graph)
        self.assertEqual(history[0]["question"], "What writes to disk?")
        self.assertEqual(history[0]["behaviors"], ["local-write"])

    def test_export_is_self_contained(self) -> None:
        payload = graph_payload(self.graph)
        self.assertGreater(len(payload["nodes"]), 20)
        self.assertGreater(len(payload["links"]), 30)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "graph.html"
            path = export_html(self.graph, target, "test graph")
            text = path.read_text(encoding="utf-8")
        self.assertIn("const DATA =", text)
        self.assertIn("test graph", text)
        self.assertNotIn("__DATA__", text)
        self.assertNotIn("__PALETTE__", text)
        self.assertNotIn("__EDGE_COLORS__", text)


if __name__ == "__main__":
    unittest.main()

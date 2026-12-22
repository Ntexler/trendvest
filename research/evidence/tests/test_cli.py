import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from research.evidence.__main__ import main
from research.evidence.examples.synthetic import example


def run(*args):
    stdout = io.StringIO()
    with redirect_stdout(stdout), patch("sys.argv", ["evidence", *args]):
        main()
    return json.loads(stdout.getvalue())


class CommandTest(unittest.TestCase):
    def test_snapshot_audit(self):
        result = run("audit")
        self.assertGreater(result["monthly"]["matched"], 0)
        self.assertGreater(result["twin"]["asia_us_pairs_all_memberships"], 0)
        self.assertIn("supply_chain/data/chips/earnings.json", result["inputs_sha256"])
        self.assertEqual(result["mode"], "retrospective_diagnostics_only")

    def test_json_documents_and_outcomes(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "data.json"
            data = example()
            path.write_text(json.dumps(data))
            before = path.read_bytes()
            self.assertEqual(run("study", str(path))["result"]["positions"][0]["status"], "closed")
            self.assertEqual(path.read_bytes(), before)
            path.write_text(json.dumps(data["events"][0]))
            self.assertEqual(run("inspect", str(path))["result"]["status"], "measured")
            path.write_text(json.dumps(dict(source="A", decision_at=data["locked_at"], snapshots=[])))
            self.assertEqual(run("links", str(path))["result"], [])

    def test_twin_cli_synthetic_quotes(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "data.json"
            sessions = example()["sessions"][:11]
            for s in sessions:
                s["quotes"] = {"GFS": dict(s["quotes"]["XYZ"], open=100)}
            signal = dict(
                leader="2330.TW",
                twin="GFS",
                z=3,
                closed_at="2026-07-06T05:30Z",
                observed_at="2026-07-06T05:31Z",
            )
            path.write_text(
                json.dumps(
                    dict(
                        signals=[signal],
                        sessions=sessions,
                        round_trip_bps=15,
                        universe_at="2026-07-01T15:00Z",
                    )
                )
            )
            result = run("twin", str(path))["result"]
            self.assertEqual(result["unsettled"], 0)
            self.assertEqual(result["trades"][0]["status"], "closed")

    def test_malformed_inputs_fail(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "invalid.json"
            for bad in ('{"a":0,"a":1}', '{"value":NaN}', "{}"):
                path.write_text(bad)
                with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                    run("study", str(path))

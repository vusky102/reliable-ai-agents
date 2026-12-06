import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent import Agent, Conflict, TicketTool

SCRIPT = Path(__file__).resolve().parents[1] / "agent.py"


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name)
        self.agent = Agent(self.store)

    def invoke(self, *flags, run_id="run-1", incident="Synthetic service latency"):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--store", str(self.store), "--run-id",
             run_id, "--incident", incident, *flags],
            capture_output=True, text=True, timeout=20,
        )

    def test_approval_gate(self):
        self.assertEqual(self.agent.run("a", "demo")["state"], "awaiting_approval")
        self.assertEqual(Agent(self.store).run("a", "demo")["state"], "awaiting_approval")
        self.assertEqual(self.agent.tool.count(), 0)
        self.assertEqual(self.agent.run("a", "demo", True)["state"], "completed")
        self.assertEqual(self.agent.tool.count(), 1)

    def assert_recovery(self, point, expected_state, before):
        first = self.invoke("--approve", "--crash-at", point)
        self.assertEqual(first.returncode, 86, first.stderr)
        self.assertEqual(self.agent.status("run-1")["state"], expected_state)
        self.assertEqual(self.agent.tool.count(), before)
        resumed = self.invoke()
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        result = json.loads(resumed.stdout)
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["provider_ticket_count"], 1)
        repeated = self.invoke()
        self.assertEqual(json.loads(repeated.stdout), result)

    def test_crash_after_intent(self):
        self.assert_recovery("after_intent", "approved", 0)

    def test_crash_after_tool_before_checkpoint(self):
        self.assert_recovery("after_tool", "approved", 1)

    def test_crash_after_checkpoint(self):
        self.assert_recovery("after_checkpoint", "completed", 1)

    def test_changed_input_rejected(self):
        self.agent.run("a", "original")
        with self.assertRaises(Conflict):
            self.agent.run("a", "changed", True)
        self.assertEqual(self.agent.tool.count(), 0)

    def test_idempotency_payload_conflict(self):
        self.agent.tool.create("key", {"summary": "first"})
        with self.assertRaises(Conflict):
            self.agent.tool.create("key", {"summary": "second"})
        self.assertEqual(self.agent.tool.count(), 1)

    def test_distinct_runs_are_distinct_operations(self):
        one = self.agent.run("one", "same", True)
        two = self.agent.run("two", "same", True)
        self.assertNotEqual(one, two)
        self.assertEqual(self.agent.tool.count(), 2)

    def test_concurrent_duplicate_provider_calls(self):
        def call(_):
            return TicketTool(self.store / "provider.sqlite3").create("key", {"summary": "demo"})
        with ThreadPoolExecutor(max_workers=8) as pool:
            receipts = list(pool.map(call, range(12)))
        self.assertEqual(len({r["ticket_id"] for r in receipts}), 1)
        self.assertEqual(sum(not r["replayed"] for r in receipts), 1)
        self.assertEqual(self.agent.tool.count(), 1)

    def test_completed_run_rejects_changed_input(self):
        self.agent.run("a", "original", True)
        with self.assertRaises(Conflict):
            self.agent.run("a", "changed")
        self.assertEqual(self.agent.tool.count(), 1)

    def test_concurrent_resume(self):
        self.agent.run("a", "demo")
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: Agent(self.store).run("a", "demo", True), range(8)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(self.agent.tool.count(), 1)


if __name__ == "__main__":
    unittest.main()

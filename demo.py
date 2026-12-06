"""Run an actual crash/recovery evaluation in isolated temporary storage."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from agent import Agent

SCRIPT = Path(__file__).with_name("agent.py")


def main():
    for point in ("after_intent", "after_tool", "after_checkpoint"):
        with tempfile.TemporaryDirectory() as store:
            cmd = [sys.executable, str(SCRIPT), "--store", store,
                   "--run-id", "demo", "--incident", "Synthetic service latency"]
            first = subprocess.run(cmd + ["--approve", "--crash-at", point], capture_output=True, text=True, timeout=20)
            assert first.returncode == 86, first.stderr
            agent = Agent(store)
            before = agent.tool.count()
            state = agent.status("demo")["state"]
            resumed = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=20)
            output = json.loads(resumed.stdout)
            assert output["state"] == "completed" and output["provider_ticket_count"] == 1
            repeat = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=20)
            assert json.loads(repeat.stdout) == output
            print(f"{point:18} checkpoint={state:9} effects_before={before} effects_after=1 replay=stable PASS")


if __name__ == "__main__":
    main()

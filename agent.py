"""A deterministic agent-tool workflow with persistent recovery checkpoints."""
import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


class Conflict(ValueError):
    """A stable identifier was reused with different input."""


@contextmanager
def transaction(path):
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        with db:
            yield db


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def plan(incident):
    # Deterministic planner stub; replace with a validated LLM tool proposal.
    if not incident.strip():
        raise ValueError("incident must not be blank")
    return {"tool": "create_ticket", "summary": incident.strip()}


def crash_if(point, requested):
    if point == requested:
        print(f"Injected process exit: {point}", flush=True)
        os._exit(86)


class TicketTool:
    """Simulated external service with an atomic idempotency ledger."""

    def __init__(self, path):
        self.path = path
        with transaction(path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY, operation_key TEXT UNIQUE NOT NULL,
                payload TEXT NOT NULL)""")

    def create(self, key, payload):
        serialized = canonical(payload)
        with transaction(self.path) as db:
            row = db.execute(
                "SELECT id, payload FROM tickets WHERE operation_key=?", (key,)
            ).fetchone()
            if row is not None:
                if row[1] != serialized:
                    raise Conflict("tool idempotency key reused with different payload")
                return {"ticket_id": row[0], "replayed": True}
            cursor = db.execute(
                "INSERT INTO tickets(operation_key,payload) VALUES (?,?)",
                (key, serialized),
            )
            return {"ticket_id": cursor.lastrowid, "replayed": False}

    def count(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]


class Agent:
    def __init__(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "agent.sqlite3"
        self.tool = TicketTool(directory / "provider.sqlite3")
        with transaction(self.path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY, incident TEXT NOT NULL,
                proposal TEXT NOT NULL, operation_key TEXT NOT NULL UNIQUE,
                state TEXT NOT NULL CHECK(state IN
                ('awaiting_approval','approved','completed')),
                result TEXT)""")

    def run(self, run_id, incident, approve=False, crash_at=None):
        if not run_id.strip():
            raise ValueError("run id must not be blank")
        with transaction(self.path) as db:
            row = db.execute(
                "SELECT incident,proposal,operation_key,state,result FROM runs WHERE run_id=?",
                (run_id,),
            ).fetchone()
            if row is None:
                proposal = canonical(plan(incident))
                key = hashlib.sha256(
                    canonical(["ticket-demo-v1", run_id, "create_ticket"]).encode()
                ).hexdigest()
                state, result = "awaiting_approval", None
                db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",
                           (run_id, incident, proposal, key, state, result))
            else:
                saved_incident, proposal, key, state, result = row
                if saved_incident != incident:
                    raise Conflict("run id reused with different input")
            if state == "completed":
                return {"state": state, "result": json.loads(result)}
            if state == "awaiting_approval" and approve:
                db.execute("UPDATE runs SET state='approved' WHERE run_id=?", (run_id,))
                state = "approved"
        if state == "awaiting_approval":
            return {"state": state, "proposal": json.loads(proposal)}

        # Approval, immutable proposal and stable operation key are durable.
        crash_if("after_intent", crash_at)
        receipt = self.tool.create(key, json.loads(proposal))
        crash_if("after_tool", crash_at)
        # Save a stable receipt, not per-attempt metadata such as replayed.
        result = {"ticket_id": receipt["ticket_id"]}
        with transaction(self.path) as db:
            db.execute(
                "UPDATE runs SET state='completed', result=? WHERE run_id=?",
                (canonical(result), run_id),
            )
        crash_if("after_checkpoint", crash_at)
        return {"state": "completed", "result": result}

    def status(self, run_id):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT state,result FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return {"state": row[0], "result": json.loads(row[1]) if row[1] else None} if row else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--incident", required=True)
    parser.add_argument("--approve", action="store_true", help="Approve this exact persisted proposal")
    parser.add_argument("--crash-at", choices=["after_intent", "after_tool", "after_checkpoint"])
    args = parser.parse_args()
    agent = Agent(args.store)
    try:
        output = agent.run(args.run_id, args.incident, args.approve, args.crash_at)
    except (Conflict, ValueError) as exc:
        parser.exit(2, f"Rejected: {exc}\n")
    print(json.dumps({**output, "provider_ticket_count": agent.tool.count()}, sort_keys=True))


if __name__ == "__main__":
    main()

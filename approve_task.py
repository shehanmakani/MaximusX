from __future__ import annotations

import json
import shlex
import subprocess
import sys
from pathlib import Path


OUTPUT_DIR = Path(__file__).resolve().parent / "autonomous_outputs"
# Approved file writes may only land inside this folder, as Markdown or text.
WRITE_ROOT = OUTPUT_DIR.resolve()
WRITE_SUFFIXES = {".md", ".txt"}


def _command_allowed(command: list[str]) -> bool:
    """Only the exact read-only git shapes the planner stages.

    Matching on a prefix is not safe: "git log" alone would also allow
    "git log --output=/any/path", which writes a file.
    """
    if len(command) >= 3 and command[:2] == ["git", "-C"] and Path(command[2]).is_dir():
        rest = command[3:]
        if rest in (["status"], ["status", "--short"], ["status", "--porcelain"]):
            return True
        if len(rest) == 4 and rest[:3] == ["log", "--oneline", "-n"] and rest[3].isdigit() and 1 <= int(rest[3]) <= 50:
            return True
    return command in (["git", "status"], ["git", "status", "--short"])


def _task_path(task_id: str) -> Path:
    if not task_id.replace("-", "").replace("_", "").isalnum():
        raise ValueError(f"Invalid task id: {task_id!r}")
    return OUTPUT_DIR / f"task_{task_id}.json"


def execute_staged_task(task_id: str) -> dict:
    path = _task_path(task_id)
    if not path.exists():
        raise FileNotFoundError(f"Task not found: {task_id}")

    task = json.loads(path.read_text(encoding="utf-8"))
    execution = task.get("execution") or {}
    result = {"task_id": task_id, "status": "approved_noop", "details": "No executable action attached."}

    if execution.get("type") == "command":
        command = [str(c) for c in (execution.get("command") or [])]
        if not _command_allowed(command):
            raise ValueError(f"Command is not allowlisted: {shlex.join(command)}")
        completed = subprocess.run(command, capture_output=True, text=True, check=False, timeout=60)
        result = {
            "task_id": task_id,
            "status": "approved_executed",
            "returncode": completed.returncode,
            "stdout": completed.stdout.strip(),
            "stderr": completed.stderr.strip(),
        }
    elif execution.get("type") == "write_file":
        raw = Path(execution["path"])
        target = (raw if raw.is_absolute() else WRITE_ROOT / raw).resolve()
        if not target.is_relative_to(WRITE_ROOT) or target.suffix not in WRITE_SUFFIXES:
            raise ValueError(f"Write refused (must be .md/.txt inside {WRITE_ROOT}): {execution['path']}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(execution.get("content", ""), encoding="utf-8")
        result = {
            "task_id": task_id,
            "status": "approved_executed",
            "written_to": str(target),
        }

    task["status"] = result["status"]
    task["approval_result"] = result
    path.write_text(json.dumps(task, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python approve_task.py <task_id>")
    print(json.dumps(execute_staged_task(sys.argv[1]), indent=2))

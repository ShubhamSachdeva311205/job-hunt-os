#!/usr/bin/env python3
"""Google Drive <-> Colab Pro GPU bridge using the `gdrive` CLI.

Commands:
  python3 colab_bridge.py setup    # Create MyDrive/job-hunt-os/ & upload colab_worker.ipynb as a native Colab notebook
  python3 colab_bridge.py push     # Export pending deep_tasks -> upload deep_tasks_queue.json to MyDrive/job-hunt-os/
  python3 colab_bridge.py pull     # Download deep_tasks_results.json from MyDrive/job-hunt-os/ & apply to job_hunt.db
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Optional

from config import PROJECT_DIR
from database import apply_deep_task_results, list_deep_tasks

STATE_FILE = PROJECT_DIR / ".colab_drive_ids.json"
QUEUE_LOCAL = PROJECT_DIR / "deep_tasks_queue.json"
RESULTS_LOCAL = PROJECT_DIR / "deep_tasks_results.json"
NOTEBOOK_LOCAL = PROJECT_DIR / "colab_worker.ipynb"


def _run_gdrive(args: list[str]) -> str:
    proc = subprocess.run(["gdrive", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip())
    return proc.stdout.strip()


def _extract_id(output: str) -> Optional[str]:
    # Matches Drive file/folder IDs (typically 25-44 URL-safe chars)
    for line in output.splitlines():
        m = re.search(r"\b([a-zA-Z0-9_-]{25,44})\b", line)
        if m:
            return m.group(1)
    return None


def _load_ids() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_ids(ids: dict) -> None:
    STATE_FILE.write_text(json.dumps(ids, indent=2), encoding="utf-8")


def setup_drive_folder() -> dict:
    ids = _load_ids()
    if not ids.get("folder_id"):
        out = _run_gdrive(["mutate", "mkdir", "job-hunt-os"])
        fid = _extract_id(out)
        if not fid:
            raise RuntimeError(f"Could not parse folder ID from gdrive output: {out}")
        ids["folder_id"] = fid
        _save_ids(ids)

    if not ids.get("notebook_id") and NOTEBOOK_LOCAL.exists():
        out = _run_gdrive(
            [
                "mutate",
                "upload",
                str(NOTEBOOK_LOCAL),
                "--mime-type",
                "application/vnd.google.colaboratory",
                "--parent",
                ids["folder_id"],
            ]
        )
        nid = _extract_id(out)
        if nid:
            ids["notebook_id"] = nid
            _save_ids(ids)

    return ids


def push_queue() -> dict:
    ids = setup_drive_folder()
    pending = list_deep_tasks(status="pending")
    QUEUE_LOCAL.write_text(json.dumps({"tasks": pending}, indent=2, ensure_ascii=False), encoding="utf-8")

    if ids.get("queue_file_id"):
        _run_gdrive(["mutate", "update", ids["queue_file_id"], str(QUEUE_LOCAL)])
    else:
        out = _run_gdrive(["mutate", "upload", str(QUEUE_LOCAL), "--parent", ids["folder_id"]])
        qid = _extract_id(out)
        if qid:
            ids["queue_file_id"] = qid
            _save_ids(ids)

    return {"pushed": len(pending), "folder_id": ids.get("folder_id"), "notebook_id": ids.get("notebook_id")}


def pull_results() -> dict:
    ids = _load_ids()
    folder_id = ids.get("folder_id")
    if not folder_id:
        raise RuntimeError("Drive folder not initialized yet. Run `setup` or `push` first.")

    search_out = _run_gdrive(["readonly", "search", "--parent-id", folder_id, "--name-contains", "deep_tasks_results.json"])
    res_id = _extract_id(search_out)
    if not res_id:
        return {"ok": False, "message": "deep_tasks_results.json not found in MyDrive/job-hunt-os/ yet — run Cell 2 in Colab first."}

    _run_gdrive(["readonly", "download", res_id, "--out", str(RESULTS_LOCAL)])
    payload = json.loads(RESULTS_LOCAL.read_text(encoding="utf-8"))
    results = payload.get("results", [])
    applied = apply_deep_task_results(results)
    return {"ok": True, "downloaded": len(results), **applied}


def main() -> None:
    ap = argparse.ArgumentParser(description="Google Drive <-> Colab Pro GPU bridge")
    ap.add_argument("cmd", choices=["setup", "push", "pull"])
    args = ap.parse_args()
    if args.cmd == "setup":
        print(setup_drive_folder())
    elif args.cmd == "push":
        print(push_queue())
    elif args.cmd == "pull":
        print(pull_results())


if __name__ == "__main__":
    main()

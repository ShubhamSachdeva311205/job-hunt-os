#!/usr/bin/env python3
"""Local REST API + Static Minimal Dashboard Server for job-hunt-os (http://127.0.0.1:8787)."""
from __future__ import annotations

import argparse
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from urllib.parse import parse_qs, unquote, urlparse

from config import DASHBOARD_DIR, DB_PATH, SERVER_HOST, SERVER_PORT
from database import (
    apply_deep_task_results,
    enqueue_deep_task,
    export_new_jobs_to_excel_and_json,
    get_analytics,
    get_conn,
    init_db,
    list_deep_tasks,
    query_jobs,
    sync_from_legacy_feed,
    update_job_status,
    utc_now,
)
from llm_router import DualTierLLMRouter


class JobHuntHandler(BaseHTTPRequestHandler):
    llm_router = DualTierLLMRouter()

    def _send_json(self, code: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (DASHBOARD_DIR / clean).resolve()
        if not str(target).startswith(str(DASHBOARD_DIR.resolve())) or not target.is_file():
            self.send_error(404, "Not Found")
            return
        mime, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}

        if path == "/api/health":
            return self._send_json(200, {"ok": True, "llm": self.llm_router.status(), "db": str(DB_PATH)})

        if path == "/api/analytics":
            return self._send_json(200, get_analytics())

        if path == "/api/jobs":
            return self._send_json(200, query_jobs(qs))

        if path.startswith("/api/jobs/"):
            uid = unquote(path.split("/api/jobs/", 1)[1]).strip("/")
            conn = get_conn()
            job = conn.execute("SELECT * FROM jobs WHERE job_uid = ?", (uid,)).fetchone()
            if not job:
                conn.close()
                return self._send_json(404, {"error": "Job not found"})
            subs = [dict(r) for r in conn.execute("SELECT * FROM submissions WHERE job_uid = ? ORDER BY id DESC", (uid,)).fetchall()]
            for s in subs:
                s["filled_fields"] = json.loads(s.get("filled_fields_json") or "[]")
                s["creative_fields"] = json.loads(s.get("creative_fields_json") or "[]")
            dls = [dict(r) for r in conn.execute("SELECT * FROM deadlines WHERE job_uid = ?", (uid,)).fetchall()]
            emails = [dict(r) for r in conn.execute("SELECT * FROM email_events WHERE job_uid = ? ORDER BY received_at DESC", (uid,)).fetchall()]
            hist = [dict(r) for r in conn.execute("SELECT * FROM status_history WHERE job_uid = ? ORDER BY id DESC", (uid,)).fetchall()]
            conn.close()
            return self._send_json(200, {"job": dict(job), "submissions": subs, "deadlines": dls, "emails": emails, "history": hist})

        if path == "/api/deadlines":
            conn = get_conn()
            rows = [dict(r) for r in conn.execute("SELECT * FROM deadlines ORDER BY CASE status WHEN 'Pending' THEN 0 ELSE 1 END, due_date ASC").fetchall()]
            conn.close()
            return self._send_json(200, {"items": rows})

        if path == "/api/referrals":
            conn = get_conn()
            rows = [dict(r) for r in conn.execute("SELECT * FROM referrals ORDER BY company ASC").fetchall()]
            conn.close()
            return self._send_json(200, {"items": rows})

        if path == "/api/emails":
            conn = get_conn()
            rows = [dict(r) for r in conn.execute("SELECT * FROM email_events ORDER BY received_at DESC LIMIT 50").fetchall()]
            conn.close()
            return self._send_json(200, {"items": rows})

        if path == "/api/deep-tasks":
            return self._send_json(200, {"items": list_deep_tasks(status=qs.get("status"))})

        if path == "/api/deep-tasks/export":
            pending = list_deep_tasks(status="pending")
            export_path = Path(__file__).resolve().parent / "deep_tasks_queue.json"
            export_path.write_text(json.dumps({"tasks": pending}, indent=2, ensure_ascii=False), encoding="utf-8")
            return self._send_json(200, {"ok": True, "count": len(pending), "path": str(export_path), "tasks": pending})

        if path == "/" or not path.startswith("/api/"):
            return self._serve_static(path)

        self._send_json(404, {"error": f"Unknown endpoint: {path}"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()
        except Exception as exc:
            return self._send_json(400, {"error": f"Invalid JSON: {exc}"})

        if path.startswith("/api/jobs/") and path.endswith("/status"):
            uid = unquote(path[len("/api/jobs/") : -len("/status")]).strip("/")
            try:
                updated = update_job_status(
                    uid,
                    status=body.get("status", ""),
                    notes=body.get("notes"),
                    salary_min_lpa=body.get("salary_min_lpa"),
                    salary_max_lpa=body.get("salary_max_lpa"),
                )
                return self._send_json(200, {"ok": True, "job": updated})
            except Exception as exc:
                return self._send_json(400, {"error": str(exc)})

        if path == "/api/deadlines":
            conn = get_conn()
            now = utc_now()
            conn.execute(
                """
                INSERT INTO deadlines (job_uid, company, title, stage, due_date, action_url, next_steps, notes, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body.get("job_uid"),
                    body.get("company", ""),
                    body.get("title", ""),
                    body.get("stage", "Assessment"),
                    body.get("due_date", ""),
                    body.get("action_url", ""),
                    body.get("next_steps", ""),
                    body.get("notes", ""),
                    body.get("status", "Pending"),
                    now,
                    now,
                ),
            )
            conn.commit()
            conn.close()
            return self._send_json(201, {"ok": True})

        if path.startswith("/api/deadlines/") and path.endswith("/status"):
            dl_id = path[len("/api/deadlines/") : -len("/status")].strip("/")
            conn = get_conn()
            conn.execute(
                "UPDATE deadlines SET status = ?, updated_at = ? WHERE id = ?",
                (body.get("status", "Completed"), utc_now(), int(dl_id)),
            )
            conn.commit()
            conn.close()
            return self._send_json(200, {"ok": True})

        if path == "/api/referrals":
            company = (body.get("company") or "").strip()
            if not company:
                return self._send_json(400, {"error": "company is required"})
            conn = get_conn()
            now = utc_now()
            conn.execute(
                """
                INSERT INTO referrals (company, referrer_name, referrer_contact, status, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company) DO UPDATE SET
                    referrer_name=excluded.referrer_name,
                    referrer_contact=excluded.referrer_contact,
                    status=excluded.status,
                    notes=excluded.notes,
                    updated_at=excluded.updated_at
                """,
                (
                    company,
                    body.get("referrer_name", ""),
                    body.get("referrer_contact", ""),
                    body.get("status", "Active"),
                    body.get("notes", ""),
                    now,
                    now,
                ),
            )
            conn.execute("UPDATE jobs SET has_referral = 1 WHERE LOWER(company) LIKE ?", (f"%{company.lower()}%",))
            conn.commit()
            conn.close()
            return self._send_json(200, {"ok": True})

        if path == "/api/sync/feed":
            res = sync_from_legacy_feed()
            return self._send_json(200, {"ok": True, **res})

        if path == "/api/sync/excel":
            res = export_new_jobs_to_excel_and_json()
            return self._send_json(200, {"ok": True, **res})

        if path == "/api/sync/gmail":
            from gmail_sync import sync_gmail_updates
            res = sync_gmail_updates(use_llm=bool(body.get("use_llm", True)))
            return self._send_json(200, {"ok": True, **res})

        if path == "/api/discover":
            from discovery import run_discovery
            res = run_discovery(
                target_new=int(body.get("target_new", 150)),
                use_llm=bool(body.get("use_llm", False)),
            )
            return self._send_json(200, {"ok": True, **res})

        if path == "/api/deep-tasks/enqueue":
            tid = enqueue_deep_task(
                task_type=body.get("task_type", "jd_score"),
                prompt=body.get("prompt", ""),
                job_uid=body.get("job_uid"),
                payload=body.get("payload") or {},
            )
            return self._send_json(201, {"ok": True, "id": tid})

        if path == "/api/deep-tasks/complete":
            results = body.get("results") or []
            res = apply_deep_task_results(results)
            return self._send_json(200, {"ok": True, **res})

        self._send_json(404, {"error": f"Unknown endpoint: {path}"})

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep terminal output clean


def main() -> None:
    ap = argparse.ArgumentParser(description="job-hunt-os Local REST API & Dashboard Server")
    ap.add_argument("--host", default=SERVER_HOST)
    ap.add_argument("--port", type=int, default=SERVER_PORT)
    args = ap.parse_args()

    init_db()
    sync_from_legacy_feed()
    srv = ThreadingHTTPServer((args.host, args.port), JobHuntHandler)
    print(f"job-hunt-os dashboard & API running at http://{args.host}:{args.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()

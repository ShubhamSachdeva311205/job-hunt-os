#!/usr/bin/env python3
"""Daily 6:30 AM IST Orchestrator for job-hunt-os.

1. Syncs existing feed & per-application submission receipts into job_hunt.db
2. Runs multi-source discovery (target: 100-150 new Pan-India + India-eligible Global Remote jobs)
3. Runs Gmail IMAP auto-sync (detects Rejections, Assessments, Interviews, Offers & Deadlines)
4. Syncs newly discovered jobs & status updates back to Excel + JSON feed
5. Logs a daily_runs snapshot and prints a crisp morning briefing
"""
from __future__ import annotations

import argparse
from typing import Any, Dict

from config import DB_PATH
from database import (
    export_new_jobs_to_excel_and_json,
    get_analytics,
    get_conn,
    init_db,
    sync_from_legacy_feed,
    utc_now,
)
from discovery import run_discovery
from gmail_sync import sync_gmail_updates
from llm_router import DualTierLLMRouter


def run_daily_pipeline(target_new: int = 150, use_llm: bool = False, sync_excel: bool = True) -> Dict[str, Any]:
    init_db(DB_PATH)
    router = DualTierLLMRouter()

    feed_res = sync_from_legacy_feed(DB_PATH)
    disc_res = run_discovery(target_new=target_new, use_llm=use_llm)
    gmail_res = sync_gmail_updates(use_llm=use_llm)
    excel_res = export_new_jobs_to_excel_and_json(DB_PATH) if sync_excel else {"added_to_excel": 0}

    analytics = get_analytics(DB_PATH)
    k = analytics["kpis"]
    summary = (
        f"NewJobs={disc_res.get('added', 0)} (fetched={disc_res.get('raw_fetched', 0)}), "
        f"GmailEvents={gmail_res.get('synced', 0)}, "
        f"Applied={k['applied']}, FurtherRounds={k['further_rounds']}, Rejected={k['rejected']}, "
        f"PendingDeadlines={k['pending_deadlines']}"
    )

    conn = get_conn(DB_PATH)
    conn.execute(
        """
        INSERT INTO daily_runs (
            run_at, new_jobs_found, emails_synced, total_jobs,
            applied_count, rejected_count, interview_count, summary
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            utc_now(),
            int(disc_res.get("added", 0)),
            int(gmail_res.get("synced", 0)),
            int(k["total"]),
            int(k["applied"]),
            int(k["rejected"]),
            int(k["further_rounds"]),
            summary,
        ),
    )
    conn.commit()
    conn.close()

    print("=== JOB-HUNT-OS DAILY MORNING BRIEFING ===")
    print(f"LLM Router: {router.status()}")
    print(f"Feed Sync:  {feed_res}")
    print(f"Discovery:  +{disc_res.get('added', 0)} brand-new jobs | sources={disc_res.get('source_counts', {})}")
    print(f"Gmail Sync: {gmail_res}")
    print(f"Excel Sync: {excel_res}")
    print(
        f"Pipeline:   Total={k['total']} | Applied={k['applied']} | Further Rounds={k['further_rounds']} | "
        f"Rejected={k['rejected']} | Offers={k['offers']} | Pending Deadlines={k['pending_deadlines']}"
    )
    return {
        "feed": feed_res,
        "discovery": disc_res,
        "gmail": gmail_res,
        "excel": excel_res,
        "kpis": k,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Run job-hunt-os daily 6:30 AM pipeline")
    ap.add_argument("--target", type=int, default=150)
    ap.add_argument("--llm", action="store_true", help="Enable deep local LLM enrichment on top jobs/emails")
    ap.add_argument("--no-excel", action="store_true", help="Skip writing back to Excel/JSON (safe while another runner is active)")
    args = ap.parse_args()
    run_daily_pipeline(target_new=args.target, use_llm=args.llm, sync_excel=not args.no_excel)

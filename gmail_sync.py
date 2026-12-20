#!/usr/bin/env python3
"""Gmail IMAP Auto-Sync for Rejections, Assessments, Interview Invites & Deadlines.

Reads credentials strictly from job_automator/.env (never prints or logs secrets).
"""
from __future__ import annotations

import email
import imaplib
import os
import re
from datetime import datetime, timedelta
from email.header import decode_header
from typing import Any, Dict, List, Optional

import yaml

from config import DB_PATH, LEGACY_DOTENV_PATH, LEGACY_PROFILE_PATH
from database import get_conn, init_db, update_job_status, utc_now
from llm_router import DualTierLLMRouter

REJECTION_RE = re.compile(
    r"(unfortunately|not\s+moving\s+forward|other\s+candidates|decided\s+not\s+to\s+proceed|"
    r"position\s+has\s+been\s+filled|will\s+not\s+be\s+advancing|regret\s+to\s+inform|"
    r"unable\s+to\s+offer\s+you|not\s+selected|application\s+was\s+not\s+successful)",
    re.IGNORECASE,
)

INTERVIEW_RE = re.compile(
    r"(written\s+interview|interview\s+invitation|schedule\s+(an?|your)\s+interview|"
    r"next\s+round|coding\s+assessment|online\s+assessment|hackerrank|codility|codesignal|"
    r"technical\s+screen|phone\s+screen|take-home|take\s+home\s+test|move\s+forward\s+with\s+your\s+application)",
    re.IGNORECASE,
)

OFFER_RE = re.compile(
    r"(pleased\s+to\s+offer|offer\s+of\s+employment|offer\s+letter|congratulations.*offer)",
    re.IGNORECASE,
)

URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)


def _load_dotenv_and_email() -> tuple[str, str]:
    if LEGACY_DOTENV_PATH.exists():
        for line in LEGACY_DOTENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v

    email_addr = ""
    if LEGACY_PROFILE_PATH.exists():
        try:
            prof = yaml.safe_load(LEGACY_PROFILE_PATH.read_text(encoding="utf-8")) or {}
            email_addr = (
                (prof.get("gmail_otp") or {}).get("email")
                or (prof.get("automation") or {}).get("otp_gmail_address")
                or (prof.get("personal") or {}).get("email")
                or ""
            )
        except Exception:
            pass
    return email_addr, os.environ.get("GMAIL_APP_PASSWORD", "")


def _decode_hdr(val: str) -> str:
    parts = decode_header(val or "")
    return "".join(
        p.decode(enc or "utf-8", "ignore") if isinstance(p, bytes) else p for p, enc in parts
    )


def _extract_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and not part.get("Content-Disposition"):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", "ignore")
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", "ignore")
    return ""


def _rule_classify(subject: str, body: str) -> str:
    txt = f"{subject}\n{body[:2000]}"
    if OFFER_RE.search(txt):
        return "Offer"
    if INTERVIEW_RE.search(txt):
        return "Assessment" if any(k in txt.lower() for k in ("written interview", "assessment", "hackerrank", "codility", "codesignal", "test")) else "Interview"
    if REJECTION_RE.search(txt):
        return "Rejection"
    return "Other"


def sync_gmail_updates(days_back: int = 21, use_llm: bool = True) -> Dict[str, Any]:
    """Scan Gmail for application replies, update DB statuses, and record deadlines."""
    init_db(DB_PATH)
    email_addr, app_pw = _load_dotenv_and_email()
    if not email_addr or not app_pw:
        return {"ok": False, "error": "Gmail IMAP credentials not configured", "synced": 0}

    conn = get_conn(DB_PATH)
    # Index tracked companies (preferring Applied / Assessment / Interview jobs)
    tracked_jobs = [
        dict(r)
        for r in conn.execute(
            "SELECT job_uid, company, job_title, application_status FROM jobs ORDER BY CASE application_status WHEN 'Applied' THEN 0 ELSE 1 END"
        ).fetchall()
    ]
    companies = sorted({j["company"] for j in tracked_jobs if j["company"] and len(j["company"]) >= 3})
    seen_mids = {r[0] for r in conn.execute("SELECT message_id FROM email_events").fetchall()}
    router = DualTierLLMRouter() if use_llm else None

    synced = 0
    status_updates = 0
    deadlines_added = 0

    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com")
        mail.login(email_addr, app_pw)
        mail.select('"[Gmail]/All Mail"', readonly=True)

        since_str = (datetime.now() - timedelta(days=days_back)).strftime("%d-%b-%Y")
        _, data = mail.search(None, f'(SINCE "{since_str}")')
        ids = data[0].split()[-120:]  # Inspect latest 120 messages in window

        for mid in reversed(ids):
            _, msg_data = mail.fetch(mid, "(RFC822)")
            if not msg_data or not msg_data[0]:
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            msg_id = (msg.get("Message-ID") or f"imap-{mid.decode()}").strip()
            if msg_id in seen_mids:
                continue

            sender = _decode_hdr(msg.get("From", ""))
            subject = _decode_hdr(msg.get("Subject", ""))
            recv_date = msg.get("Date", "")
            body = _extract_body(msg)

            # Match by company AND best job-title keyword overlap (prevents matching wrong role at same company!)
            hay = f"{sender} {subject}".lower()
            hay_body = f"{subject} {body[:800]}".lower()
            company_matches: List[Dict[str, Any]] = [
                j for j in tracked_jobs if len(j["company"]) >= 4 and j["company"].lower() in hay
            ]
            matched_job: Optional[Dict[str, Any]] = None
            if company_matches:
                def _title_score(j: Dict[str, Any]) -> tuple[int, int]:
                    tokens = [t for t in re.findall(r"[a-z]{3,}", (j.get("job_title") or "").lower()) if t not in ("and", "the", "for", "with")]
                    overlap = sum(1 for t in set(tokens) if t in hay_body)
                    applied_bonus = 1 if j.get("application_status") in ("Applied", "Assessment", "Interview", "Offer") else 0
                    return (overlap, applied_bonus)
                company_matches.sort(key=_title_score, reverse=True)
                matched_job = company_matches[0]

            if not matched_job and not any(
                k in hay for k in ("application", "interview", "assessment", "career", "recruiting", "talent", "greenhouse", "lever", "ashby", "workday")
            ):
                continue

            cls = _rule_classify(subject, body)
            if cls == "Other":
                continue

            action_url = ""
            for u in URL_RE.findall(body):
                if any(k in u.lower() for k in ("tests/", "interview", "assessment", "hackerrank", "codility", "codesignal", "calendly", "greenhouse.io")):
                    action_url = u
                    break

            deadline_date = ""
            summary = subject[:160]
            company_name = matched_job["company"] if matched_job else sender.split("<")[0].strip().strip('"')

            # Enrich with local deep LLM if available
            if router and router.deep_model and cls in ("Interview", "Assessment", "Offer"):
                llm_out = router.classify_email(sender, subject, body)
                if llm_out:
                    if llm_out.get("deadline_date"):
                        deadline_date = str(llm_out["deadline_date"])[:10]
                    if llm_out.get("action_url") and not action_url:
                        action_url = str(llm_out["action_url"])
                    if llm_out.get("next_steps"):
                        summary = str(llm_out["next_steps"])[:240]

            now = utc_now()
            conn.execute(
                """
                INSERT OR IGNORE INTO email_events (
                    message_id, job_uid, company, sender, subject, received_at,
                    classification, action_url, deadline_date, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    matched_job["job_uid"] if matched_job else None,
                    company_name,
                    sender[:160],
                    subject[:220],
                    recv_date[:60],
                    cls,
                    action_url,
                    deadline_date,
                    summary,
                    now,
                ),
            )
            seen_mids.add(msg_id)
            synced += 1

            # Auto-advance job status in DB
            if matched_job:
                target_status = "Rejected" if cls == "Rejection" else cls
                if target_status in ("Assessment", "Interview", "Offer", "Rejected"):
                    if matched_job["application_status"] != target_status:
                        conn.commit()
                        update_job_status(
                            matched_job["job_uid"],
                            target_status,
                            notes=f"Gmail auto-sync ({cls}): {subject[:120]}",
                            db_path=DB_PATH,
                        )
                        status_updates += 1

            # Create or enrich existing Pending deadline (deduplicated by job_uid + stage so follow-up emails enrich instead of duplicate)
            if cls in ("Assessment", "Interview", "Offer"):
                exists_dl = conn.execute(
                    "SELECT id, action_url, due_date, notes FROM deadlines WHERE (job_uid = ? OR LOWER(company) = LOWER(?)) AND stage = ?",
                    (matched_job["job_uid"] if matched_job else "", company_name, cls),
                ).fetchone()
                if exists_dl:
                    # Enrich existing deadline if new email has a due date or extra link
                    new_due = exists_dl["due_date"] or deadline_date
                    new_url = exists_dl["action_url"] or action_url
                    extra_note = f"{exists_dl['notes']} | Follow-up: {subject[:80]}".strip(" |")
                    conn.execute(
                        "UPDATE deadlines SET due_date = ?, action_url = ?, notes = ?, updated_at = ? WHERE id = ?",
                        (new_due, new_url, extra_note[:400], now, exists_dl["id"]),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO deadlines (
                            job_uid, company, title, stage, due_date,
                            action_url, next_steps, notes, status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?)
                        """,
                        (
                            matched_job["job_uid"] if matched_job else None,
                            company_name,
                            subject[:140],
                            cls,
                            deadline_date,
                            action_url,
                            summary,
                            f"Detected from email: {sender[:80]}",
                            now,
                            now,
                        ),
                    )
                    deadlines_added += 1

        conn.commit()
        mail.logout()
    except Exception as exc:
        conn.close()
        return {"ok": False, "error": str(exc), "synced": synced}

    conn.close()
    return {
        "ok": True,
        "synced": synced,
        "status_updates": status_updates,
        "deadlines_added": deadlines_added,
    }


if __name__ == "__main__":
    print(sync_gmail_updates(use_llm=False))

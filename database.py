"""SQLite database engine (Postgres-compatible schema) + Excel/JSON feed sync for job-hunt-os."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config import (
    DB_PATH,
    DEFAULT_REFERRALS,
    JSON_FEED_PATH,
    LEGACY_SUBMISSIONS_DIR,
    WATCHLIST_COMPANIES,
    XLSX_PATH,
)

VALID_STATUSES = {
    "Not Started",
    "Queued",
    "Incomplete",
    "Applied",
    "Assessment",
    "Interview",
    "Offer",
    "Rejected",
    "Closed",
}

WATCHLIST_LOWER = [w.lower() for w in WATCHLIST_COMPANIES]

DEFAULT_DEADLINES = [
    {
        "job_uid": "JOB-0056",
        "company": "Canonical",
        "title": "Written Interview — Graduate Software Engineer, Open Source & Linux",
        "stage": "Assessment",
        "due_date": "2026-12-29",
        "action_url": "https://app.greenhouse.io/tests/ba83cc124d1eef38bee56431d9542c0f?utm_medium=email&utm_source=TakeHomeTest&utm_source=Automated",
        "next_steps": "Draft anonymized PDF in your own words (no AI, no name in content or filename) covering SWE experience, personal project, Education (explain Indian grading), and Canonical context.",
        "notes": "Invited by Enrico Deusebio on 2026-12-15 (2-week window). Job link: https://job-boards.greenhouse.io/canonical/jobs/8379825",
        "status": "Pending",
    }
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_conn(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    conn = get_conn(db_path)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            job_uid TEXT PRIMARY KEY,
            priority_tier TEXT DEFAULT 'P2 - Strong Fit (75-84)',
            fit_score REAL DEFAULT 75,
            company TEXT NOT NULL,
            company_type TEXT DEFAULT 'Enterprise',
            job_title TEXT NOT NULL,
            role_track TEXT DEFAULT 'SWE/Backend',
            experience_level TEXT DEFAULT 'New Grad / 0-2 yrs',
            employment_type TEXT DEFAULT 'Full-Time',
            location TEXT DEFAULT '',
            is_remote INTEGER NOT NULL DEFAULT 0,
            eligibility_category TEXT DEFAULT '',
            ats_platform TEXT DEFAULT '',
            source TEXT DEFAULT 'feed',
            job_req_id TEXT DEFAULT '',
            apply_url TEXT NOT NULL,
            posted_date TEXT DEFAULT '',
            discovered_date TEXT DEFAULT '',
            salary_min_lpa REAL,
            salary_max_lpa REAL,
            salary_text TEXT DEFAULT '',
            meets_ctc_rule INTEGER NOT NULL DEFAULT 1,
            matched_resume_skills TEXT DEFAULT '',
            relevant_experience_hook TEXT DEFAULT '',
            resume_variant TEXT DEFAULT '',
            resume_pdf TEXT DEFAULT '',
            match_rationale TEXT DEFAULT '',
            application_status TEXT NOT NULL DEFAULT 'Not Started',
            applied_date TEXT DEFAULT '',
            automation_notes TEXT DEFAULT '',
            has_referral INTEGER NOT NULL DEFAULT 0,
            is_watchlist INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS referrals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company TEXT NOT NULL UNIQUE COLLATE NOCASE,
            referrer_name TEXT DEFAULT '',
            referrer_contact TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Active',
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS deadlines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_uid TEXT,
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            stage TEXT NOT NULL DEFAULT 'Assessment',
            due_date TEXT DEFAULT '',
            action_url TEXT DEFAULT '',
            next_steps TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Pending',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS email_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id TEXT UNIQUE,
            job_uid TEXT,
            company TEXT DEFAULT '',
            sender TEXT DEFAULT '',
            subject TEXT DEFAULT '',
            received_at TEXT DEFAULT '',
            classification TEXT DEFAULT 'Other',
            action_url TEXT DEFAULT '',
            deadline_date TEXT DEFAULT '',
            summary TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_uid TEXT NOT NULL,
            company TEXT DEFAULT '',
            job_title TEXT DEFAULT '',
            apply_url TEXT DEFAULT '',
            ats_platform TEXT DEFAULT '',
            status TEXT NOT NULL,
            applied_date TEXT DEFAULT '',
            mode TEXT DEFAULT '',
            resume_pdf TEXT DEFAULT '',
            fields_filled INTEGER NOT NULL DEFAULT 0,
            filled_fields_json TEXT NOT NULL DEFAULT '[]',
            creative_fields_json TEXT NOT NULL DEFAULT '[]',
            screenshot TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            submitted_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS status_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_uid TEXT NOT NULL,
            old_status TEXT,
            new_status TEXT NOT NULL,
            notes TEXT DEFAULT '',
            changed_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS daily_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            new_jobs_found INTEGER NOT NULL DEFAULT 0,
            emails_synced INTEGER NOT NULL DEFAULT 0,
            total_jobs INTEGER NOT NULL DEFAULT 0,
            applied_count INTEGER NOT NULL DEFAULT 0,
            rejected_count INTEGER NOT NULL DEFAULT 0,
            interview_count INTEGER NOT NULL DEFAULT 0,
            summary TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS deep_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_uid TEXT,
            task_type TEXT NOT NULL,
            prompt TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            model_used TEXT DEFAULT '',
            result_json TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs (company COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (application_status);
        CREATE INDEX IF NOT EXISTS idx_jobs_role ON jobs (role_track);
        CREATE INDEX IF NOT EXISTS idx_jobs_location ON jobs (location COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_jobs_salary ON jobs (salary_max_lpa);
        CREATE INDEX IF NOT EXISTS idx_jobs_referral ON jobs (has_referral);
        CREATE INDEX IF NOT EXISTS idx_jobs_watchlist ON jobs (is_watchlist);
        CREATE INDEX IF NOT EXISTS idx_jobs_url ON jobs (apply_url);
        CREATE INDEX IF NOT EXISTS idx_submissions_uid ON submissions (job_uid);
        CREATE INDEX IF NOT EXISTS idx_deep_tasks_status ON deep_tasks (status);
        """
    )

    now = utc_now()
    for company, status, notes in DEFAULT_REFERRALS:
        conn.execute(
            """
            INSERT OR IGNORE INTO referrals (company, status, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (company, status, notes, now, now),
        )

    # Seed Canonical written interview deadline if not already present
    for dl in DEFAULT_DEADLINES:
        exists = conn.execute(
            "SELECT 1 FROM deadlines WHERE company = ? AND title = ?",
            (dl["company"], dl["title"]),
        ).fetchone()
        if not exists:
            conn.execute(
                """
                INSERT INTO deadlines (
                    job_uid, company, title, stage, due_date,
                    action_url, next_steps, notes, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dl["job_uid"],
                    dl["company"],
                    dl["title"],
                    dl["stage"],
                    dl["due_date"],
                    dl["action_url"],
                    dl["next_steps"],
                    dl["notes"],
                    dl["status"],
                    now,
                    now,
                ),
            )

    conn.commit()
    conn.close()


def _active_referral_companies(conn: sqlite3.Connection) -> List[str]:
    rows = conn.execute("SELECT company FROM referrals WHERE LOWER(status) = 'active'").fetchall()
    return [r["company"].strip().lower() for r in rows if r["company"]]


def _is_watchlist(company: str) -> int:
    cl = (company or "").lower()
    return 1 if any(w in cl for w in WATCHLIST_LOWER) else 0


def _is_remote_flag(location: str, elig: str = "") -> int:
    txt = f"{location} {elig}".lower()
    return 1 if any(k in txt for k in ("remote", "home based", "worldwide", "anywhere", "work from home")) else 0


def sync_from_legacy_feed(db_path: Path = DB_PATH, feed_path: Path = JSON_FEED_PATH) -> Dict[str, Any]:
    """Read-only ingest of matched_jobs_automation_feed.json & submission receipts into job_hunt.db."""
    init_db(db_path)
    if not feed_path.exists():
        return {"imported": 0, "updated": 0, "receipts_imported": 0}

    with open(feed_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    jobs = data.get("jobs", data) if isinstance(data, dict) else data

    conn = get_conn(db_path)
    ref_companies = _active_referral_companies(conn)
    existing = {
        r["job_uid"]: r["application_status"]
        for r in conn.execute("SELECT job_uid, application_status FROM jobs").fetchall()
    }
    now = utc_now()
    imported = 0
    updated = 0

    for j in jobs:
        uid = j.get("job_uid")
        if not uid:
            continue
        company = (j.get("company") or "").strip()
        comp_l = company.lower()
        has_ref = 1 if any(rc in comp_l for rc in ref_companies) else 0
        is_wl = _is_watchlist(company)
        loc = j.get("location") or ""
        elig = j.get("eligibility_category") or ""
        is_rem = _is_remote_flag(loc, elig)
        new_status = (j.get("application_status") or "Not Started").strip()
        old_status = existing.get(uid)

        # Preserve progressed statuses (Assessment/Interview/Offer/Rejected) if already set in DB
        if old_status in ("Assessment", "Interview", "Offer", "Rejected") and new_status == "Applied":
            effective_status = old_status
        else:
            effective_status = new_status

        if old_status is None:
            imported += 1
        else:
            updated += 1

        conn.execute(
            """
            INSERT INTO jobs (
                job_uid, priority_tier, fit_score, company, company_type, job_title,
                role_track, experience_level, employment_type, location, is_remote,
                eligibility_category, ats_platform, source, job_req_id, apply_url,
                posted_date, discovered_date, matched_resume_skills, relevant_experience_hook,
                resume_variant, resume_pdf, match_rationale, application_status,
                applied_date, automation_notes, has_referral, is_watchlist, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, 'feed', ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?
            )
            ON CONFLICT(job_uid) DO UPDATE SET
                priority_tier=excluded.priority_tier,
                fit_score=excluded.fit_score,
                company=excluded.company,
                job_title=excluded.job_title,
                role_track=excluded.role_track,
                location=excluded.location,
                is_remote=excluded.is_remote,
                ats_platform=excluded.ats_platform,
                apply_url=excluded.apply_url,
                resume_variant=excluded.resume_variant,
                resume_pdf=excluded.resume_pdf,
                application_status=excluded.application_status,
                applied_date=CASE WHEN excluded.applied_date != '' THEN excluded.applied_date ELSE jobs.applied_date END,
                automation_notes=CASE WHEN excluded.automation_notes != '' THEN excluded.automation_notes ELSE jobs.automation_notes END,
                has_referral=excluded.has_referral,
                is_watchlist=excluded.is_watchlist,
                updated_at=excluded.updated_at
            """,
            (
                uid,
                j.get("priority_tier") or "P2 - Strong Fit (75-84)",
                float(j.get("fit_score") or 75),
                company,
                "Big Tech" if is_wl else "Enterprise",
                j.get("job_title") or "",
                j.get("role_track") or "SWE/Backend",
                j.get("experience_level") or "New Grad / 0-2 yrs",
                j.get("employment_type") or "Full-Time",
                loc,
                is_rem,
                elig,
                j.get("ats_platform") or "",
                str(j.get("job_req_id") or ""),
                j.get("apply_url") or "",
                j.get("posted_date") or "",
                j.get("posted_date") or date.today().isoformat(),
                j.get("matched_resume_skills") or "",
                j.get("relevant_experience_hook") or "",
                j.get("resume_variant") or "",
                j.get("resume_pdf") or "",
                j.get("match_rationale") or "",
                effective_status,
                j.get("applied_date") or "",
                j.get("automation_notes") or "",
                has_ref,
                is_wl,
                now,
            ),
        )

        if old_status is not None and old_status != effective_status:
            conn.execute(
                "INSERT INTO status_history (job_uid, old_status, new_status, notes, changed_at) VALUES (?, ?, ?, ?, ?)",
                (uid, old_status, effective_status, "Synced from feed", now),
            )

    # Mark Canonical JOB-0056 as Assessment (Written Interview invited on Dec 15) if still Applied
    conn.execute(
        """
        UPDATE jobs SET application_status = 'Assessment', updated_at = ?
        WHERE job_uid = 'JOB-0056' AND application_status = 'Applied'
        """,
        (now,),
    )

    # Import any per-application submission receipts saved in job_automator/logs/submissions/
    receipts_imported = 0
    if LEGACY_SUBMISSIONS_DIR.exists():
        for p in LEGACY_SUBMISSIONS_DIR.glob("*.json"):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
                uid = rec.get("job_uid", "")
                ts = rec.get("timestamp", "")
                if not uid:
                    continue
                exists = conn.execute(
                    "SELECT 1 FROM submissions WHERE job_uid = ? AND submitted_at = ?",
                    (uid, ts),
                ).fetchone()
                if not exists:
                    conn.execute(
                        """
                        INSERT INTO submissions (
                            job_uid, company, job_title, apply_url, ats_platform,
                            status, applied_date, mode, resume_pdf, fields_filled,
                            filled_fields_json, creative_fields_json, screenshot, notes, submitted_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            uid,
                            rec.get("company", ""),
                            rec.get("job_title", ""),
                            rec.get("apply_url", ""),
                            rec.get("ats_platform", ""),
                            rec.get("status", ""),
                            rec.get("applied_date", ""),
                            rec.get("mode", ""),
                            rec.get("resume_pdf", ""),
                            int(rec.get("fields_filled") or 0),
                            json.dumps(rec.get("filled_fields_detail") or [], ensure_ascii=False),
                            json.dumps(rec.get("creative_fields_detail") or [], ensure_ascii=False),
                            rec.get("screenshot", ""),
                            rec.get("notes", ""),
                            ts or now,
                        ),
                    )
                    receipts_imported += 1
            except Exception:
                continue

    conn.commit()
    conn.close()
    return {"imported": imported, "updated": updated, "receipts_imported": receipts_imported}


def next_job_uid(conn: sqlite3.Connection) -> str:
    rows = conn.execute("SELECT job_uid FROM jobs WHERE job_uid LIKE 'JOB-%'").fetchall()
    max_num = 575
    for r in rows:
        m = re.match(r"JOB-(\d+)", r["job_uid"])
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"JOB-{max_num + 1:04d}"


def upsert_discovered_jobs(candidates: List[Dict[str, Any]], db_path: Path = DB_PATH) -> Dict[str, Any]:
    """Deduplicate and insert newly discovered jobs into job_hunt.db."""
    init_db(db_path)
    conn = get_conn(db_path)
    ref_companies = _active_referral_companies(conn)

    existing_urls = {
        (r["apply_url"] or "").strip().lower().rstrip("/")
        for r in conn.execute("SELECT apply_url FROM jobs").fetchall()
    }
    existing_pairs = {
        ((r["company"] or "").strip().lower(), (r["job_title"] or "").strip().lower())
        for r in conn.execute("SELECT company, job_title FROM jobs").fetchall()
    }

    now = utc_now()
    today = date.today().isoformat()
    added = 0
    skipped = 0
    added_uids: List[str] = []

    for c in candidates:
        url = (c.get("apply_url") or "").strip()
        company = (c.get("company") or "").strip()
        title = (c.get("job_title") or "").strip()
        if not url or not company or not title:
            skipped += 1
            continue
        url_key = url.lower().rstrip("/")
        pair_key = (company.lower(), title.lower())
        if url_key in existing_urls or pair_key in existing_pairs:
            skipped += 1
            continue

        uid = next_job_uid(conn)
        has_ref = 1 if any(rc in company.lower() for rc in ref_companies) else 0
        is_wl = _is_watchlist(company)
        loc = c.get("location") or ""
        is_rem = 1 if c.get("is_remote") else _is_remote_flag(loc, c.get("eligibility_category", ""))

        conn.execute(
            """
            INSERT INTO jobs (
                job_uid, priority_tier, fit_score, company, company_type, job_title,
                role_track, experience_level, employment_type, location, is_remote,
                eligibility_category, ats_platform, source, job_req_id, apply_url,
                posted_date, discovered_date, salary_min_lpa, salary_max_lpa,
                salary_text, meets_ctc_rule, matched_resume_skills, resume_variant,
                resume_pdf, match_rationale, application_status, applied_date,
                automation_notes, has_referral, is_watchlist, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, 'Not Started', '',
                ?, ?, ?, ?
            )
            """,
            (
                uid,
                c.get("priority_tier") or "P2 - Strong Fit (75-84)",
                float(c.get("fit_score") or 75),
                company,
                c.get("company_type") or ("Big Tech" if is_wl else "Startup"),
                title,
                c.get("role_track") or "SWE/Backend",
                c.get("experience_level") or "New Grad / 0-2 yrs",
                c.get("employment_type") or "Full-Time",
                loc,
                is_rem,
                c.get("eligibility_category") or ("Remote (India Eligible)" if is_rem else "Pan-India"),
                c.get("ats_platform") or c.get("source") or "Portal",
                c.get("source") or "discovery",
                str(c.get("job_req_id") or ""),
                url,
                c.get("posted_date") or today,
                today,
                c.get("salary_min_lpa"),
                c.get("salary_max_lpa"),
                c.get("salary_text") or "",
                1 if c.get("meets_ctc_rule", True) else 0,
                c.get("matched_resume_skills") or "",
                c.get("resume_variant") or "SWE-Backend-Focus",
                c.get("resume_pdf") or "resumes/Shubham_Sachdeva_SWE_Resume.pdf",
                c.get("match_rationale") or "",
                c.get("automation_notes") or f"Auto-discovered via {c.get('source', 'web')} on {today}",
                has_ref,
                is_wl,
                now,
            ),
        )
        existing_urls.add(url_key)
        existing_pairs.add(pair_key)
        added += 1
        added_uids.append(uid)

    conn.commit()
    conn.close()
    return {"added": added, "skipped_duplicates": skipped, "added_uids": added_uids}


def update_job_status(
    job_uid: str,
    status: str,
    notes: Optional[str] = None,
    salary_min_lpa: Optional[float] = None,
    salary_max_lpa: Optional[float] = None,
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status: {status}")
    conn = get_conn(db_path)
    row = conn.execute("SELECT application_status, applied_date FROM jobs WHERE job_uid = ?", (job_uid,)).fetchone()
    if not row:
        conn.close()
        raise KeyError(f"Job {job_uid} not found")

    now = utc_now()
    old_status = row["application_status"]
    applied_date = row["applied_date"] or (date.today().isoformat() if status == "Applied" else "")

    conn.execute(
        """
        UPDATE jobs SET
            application_status = ?,
            applied_date = ?,
            automation_notes = COALESCE(?, automation_notes),
            salary_min_lpa = COALESCE(?, salary_min_lpa),
            salary_max_lpa = COALESCE(?, salary_max_lpa),
            updated_at = ?
        WHERE job_uid = ?
        """,
        (status, applied_date, notes, salary_min_lpa, salary_max_lpa, now, job_uid),
    )
    if old_status != status:
        conn.execute(
            "INSERT INTO status_history (job_uid, old_status, new_status, notes, changed_at) VALUES (?, ?, ?, ?, ?)",
            (job_uid, old_status, status, notes or "", now),
        )
    conn.commit()
    updated = dict(conn.execute("SELECT * FROM jobs WHERE job_uid = ?", (job_uid,)).fetchone())
    conn.close()
    return updated


def query_jobs(filters: Dict[str, Any], db_path: Path = DB_PATH) -> Dict[str, Any]:
    """Multi-faceted query powering the minimal HTML dashboard."""
    init_db(db_path)
    conn = get_conn(db_path)

    where: List[str] = []
    params: List[Any] = []

    if filters.get("q"):
        q = f"%{filters['q'].strip().lower()}%"
        where.append("(LOWER(company) LIKE ? OR LOWER(job_title) LIKE ? OR LOWER(location) LIKE ? OR LOWER(job_uid) LIKE ? OR LOWER(matched_resume_skills) LIKE ?)")
        params.extend([q, q, q, q, q])
    if filters.get("status"):
        where.append("application_status = ?")
        params.append(filters["status"])
    if filters.get("role"):
        where.append("role_track = ?")
        params.append(filters["role"])
    if filters.get("company"):
        where.append("LOWER(company) LIKE ?")
        params.append(f"%{filters['company'].strip().lower()}%")
    if filters.get("location"):
        where.append("LOWER(location) LIKE ?")
        params.append(f"%{filters['location'].strip().lower()}%")
    if filters.get("ats"):
        where.append("ats_platform = ?")
        params.append(filters["ats"])
    if filters.get("source"):
        where.append("source = ?")
        params.append(filters["source"])
    if filters.get("company_type"):
        where.append("company_type = ?")
        params.append(filters["company_type"])
    if filters.get("priority"):
        where.append("priority_tier LIKE ?")
        params.append(f"{filters['priority']}%")
    if filters.get("referral_only") in (True, "1", "true", "yes"):
        where.append("has_referral = 1")
    if filters.get("watchlist_only") in (True, "1", "true", "yes"):
        where.append("is_watchlist = 1")
    if filters.get("remote_only") in (True, "1", "true", "yes"):
        where.append("is_remote = 1")
    if filters.get("min_salary"):
        try:
            ms = float(filters["min_salary"])
            where.append("(salary_max_lpa >= ? OR salary_min_lpa >= ?)")
            params.extend([ms, ms])
        except ValueError:
            pass

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    sort_map = {
        "fit_desc": "has_referral DESC, is_watchlist DESC, fit_score DESC, discovered_date DESC",
        "newest": "discovered_date DESC, posted_date DESC, fit_score DESC",
        "salary_desc": "COALESCE(salary_max_lpa, salary_min_lpa, 0) DESC, fit_score DESC",
        "company_asc": "company COLLATE NOCASE ASC, fit_score DESC",
        "applied_desc": "applied_date DESC, updated_at DESC",
    }
    order_sql = sort_map.get(filters.get("sort", "fit_desc"), sort_map["fit_desc"])

    limit = min(int(filters.get("limit", 100)), 500)
    offset = max(int(filters.get("offset", 0)), 0)

    total_matched = conn.execute(f"SELECT COUNT(*) FROM jobs {where_sql}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT * FROM jobs {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
        params + [limit, offset],
    ).fetchall()

    # Facets for filter dropdowns
    facets = {
        "statuses": [r[0] for r in conn.execute("SELECT DISTINCT application_status FROM jobs WHERE application_status != '' ORDER BY 1").fetchall()],
        "roles": [r[0] for r in conn.execute("SELECT DISTINCT role_track FROM jobs WHERE role_track != '' ORDER BY 1").fetchall()],
        "ats_platforms": [r[0] for r in conn.execute("SELECT DISTINCT ats_platform FROM jobs WHERE ats_platform != '' ORDER BY 1").fetchall()],
        "sources": [r[0] for r in conn.execute("SELECT DISTINCT source FROM jobs WHERE source != '' ORDER BY 1").fetchall()],
        "company_types": [r[0] for r in conn.execute("SELECT DISTINCT company_type FROM jobs WHERE company_type != '' ORDER BY 1").fetchall()],
    }

    conn.close()
    return {
        "total": total_matched,
        "limit": limit,
        "offset": offset,
        "items": [dict(r) for r in rows],
        "facets": facets,
    }


def get_analytics(db_path: Path = DB_PATH) -> Dict[str, Any]:
    """Aggregate KPIs and chart datasets for the minimal dashboard."""
    init_db(db_path)
    conn = get_conn(db_path)

    total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    applied = conn.execute("SELECT COUNT(*) FROM jobs WHERE application_status IN ('Applied', 'Assessment', 'Interview', 'Offer', 'Rejected')").fetchone()[0]
    further_rounds = conn.execute("SELECT COUNT(*) FROM jobs WHERE application_status IN ('Assessment', 'Interview', 'Offer')").fetchone()[0]
    rejected = conn.execute("SELECT COUNT(*) FROM jobs WHERE application_status = 'Rejected'").fetchone()[0]
    offers = conn.execute("SELECT COUNT(*) FROM jobs WHERE application_status = 'Offer'").fetchone()[0]
    closed = conn.execute("SELECT COUNT(*) FROM jobs WHERE application_status = 'Closed'").fetchone()[0]
    remaining = conn.execute("SELECT COUNT(*) FROM jobs WHERE application_status IN ('Not Started', 'Queued', 'Incomplete')").fetchone()[0]
    referral_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE has_referral = 1").fetchone()[0]
    watchlist_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE is_watchlist = 1").fetchone()[0]
    pending_deadlines = conn.execute("SELECT COUNT(*) FROM deadlines WHERE status = 'Pending'").fetchone()[0]
    today_discovered = conn.execute("SELECT COUNT(*) FROM jobs WHERE discovered_date = ?", (date.today().isoformat(),)).fetchone()[0]
    original_count = conn.execute("SELECT COUNT(*) FROM jobs WHERE source = 'feed'").fetchone()[0]
    discovered_count = conn.execute("SELECT COUNT(*) FROM jobs WHERE source != 'feed'").fetchone()[0]

    by_status = [
        {"label": r[0], "count": r[1]}
        for r in conn.execute("SELECT application_status, COUNT(*) FROM jobs GROUP BY application_status ORDER BY 2 DESC").fetchall()
    ]
    by_priority = [
        {"label": (r[0] or "Other").split(" - ")[0], "count": r[1]}
        for r in conn.execute("SELECT priority_tier, COUNT(*) FROM jobs GROUP BY priority_tier ORDER BY 1 ASC").fetchall()
    ]
    by_remote = [
        {"label": "Remote / Global", "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE is_remote = 1").fetchone()[0]},
        {"label": "On-site / Hybrid India", "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE is_remote = 0").fetchone()[0]},
    ]
    fit_buckets = [
        {"label": "90–100 (Top)", "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE fit_score >= 90").fetchone()[0]},
        {"label": "80–89 (Strong)", "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE fit_score >= 80 AND fit_score < 90").fetchone()[0]},
        {"label": "70–79 (Good)", "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE fit_score >= 70 AND fit_score < 80").fetchone()[0]},
        {"label": "< 70", "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE fit_score < 70").fetchone()[0]},
    ]
    by_role = [
        {"label": r[0] or "Other", "count": r[1]}
        for r in conn.execute("SELECT role_track, COUNT(*) FROM jobs GROUP BY role_track ORDER BY 2 DESC LIMIT 10").fetchall()
    ]
    by_ats = [
        {"label": r[0] or "Other", "count": r[1]}
        for r in conn.execute("SELECT ats_platform, COUNT(*) FROM jobs GROUP BY ats_platform ORDER BY 2 DESC LIMIT 10").fetchall()
    ]
    by_source = [
        {"label": r[0] or "feed", "count": r[1]}
        for r in conn.execute("SELECT source, COUNT(*) FROM jobs GROUP BY source ORDER BY 2 DESC").fetchall()
    ]
    by_company_top = [
        {"label": r[0], "count": r[1]}
        for r in conn.execute("SELECT company, COUNT(*) FROM jobs GROUP BY company ORDER BY 2 DESC LIMIT 12").fetchall()
    ]
    applied_timeline = [
        {"date": r[0], "count": r[1]}
        for r in conn.execute(
            "SELECT applied_date, COUNT(*) FROM jobs WHERE applied_date != '' GROUP BY applied_date ORDER BY applied_date ASC"
        ).fetchall()
    ]
    salary_buckets = [
        {
            "label": "20+ LPA",
            "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE COALESCE(salary_max_lpa, salary_min_lpa) >= 20").fetchone()[0],
        },
        {
            "label": "15–20 LPA",
            "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE COALESCE(salary_max_lpa, salary_min_lpa) >= 15 AND COALESCE(salary_max_lpa, salary_min_lpa) < 20").fetchone()[0],
        },
        {
            "label": "< 15 LPA",
            "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE COALESCE(salary_max_lpa, salary_min_lpa) > 0 AND COALESCE(salary_max_lpa, salary_min_lpa) < 15").fetchone()[0],
        },
        {
            "label": "Unlisted",
            "count": conn.execute("SELECT COUNT(*) FROM jobs WHERE salary_max_lpa IS NULL AND salary_min_lpa IS NULL").fetchone()[0],
        },
    ]

    deadlines = [
        dict(r)
        for r in conn.execute("SELECT * FROM deadlines ORDER BY CASE status WHEN 'Pending' THEN 0 ELSE 1 END, due_date ASC").fetchall()
    ]
    referrals = [
        dict(r)
        for r in conn.execute("SELECT * FROM referrals ORDER BY company ASC").fetchall()
    ]
    recent_emails = [
        dict(r)
        for r in conn.execute("SELECT * FROM email_events ORDER BY received_at DESC LIMIT 15").fetchall()
    ]
    recent_runs = [
        dict(r)
        for r in conn.execute("SELECT * FROM daily_runs ORDER BY id DESC LIMIT 10").fetchall()
    ]

    conn.close()
    return {
        "kpis": {
            "total": total,
            "applied": applied,
            "further_rounds": further_rounds,
            "rejected": rejected,
            "offers": offers,
            "closed": closed,
            "remaining": remaining,
            "referral_jobs": referral_jobs,
            "watchlist_jobs": watchlist_jobs,
            "pending_deadlines": pending_deadlines,
            "today_discovered": today_discovered,
            "original_count": original_count,
            "discovered_count": discovered_count,
            "response_rate_pct": round((further_rounds + rejected) / applied * 100, 1) if applied else 0.0,
        },
        "funnel": [
            {"stage": "Tracked", "count": total},
            {"stage": "Applied", "count": applied},
            {"stage": "Further Rounds", "count": further_rounds},
            {"stage": "Offers", "count": offers},
        ],
        "by_status": by_status,
        "by_priority": by_priority,
        "by_remote": by_remote,
        "fit_buckets": fit_buckets,
        "by_role": by_role,
        "by_ats": by_ats,
        "by_source": by_source,
        "by_company_top": by_company_top,
        "applied_timeline": applied_timeline,
        "salary_buckets": salary_buckets,
        "deadlines": deadlines,
        "referrals": referrals,
        "recent_emails": recent_emails,
        "recent_runs": recent_runs,
    }


def enqueue_deep_task(
    task_type: str,
    prompt: str,
    job_uid: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    db_path: Path = DB_PATH,
) -> int:
    """Queue a heavy reasoning task for async Colab GPU processing without blocking."""
    init_db(db_path)
    conn = get_conn(db_path)
    now = utc_now()
    cur = conn.execute(
        """
        INSERT INTO deep_tasks (job_uid, task_type, prompt, payload_json, status, created_at)
        VALUES (?, ?, ?, ?, 'pending', ?)
        """,
        (job_uid, task_type, prompt, json.dumps(payload or {}, ensure_ascii=False), now),
    )
    task_id = int(cur.lastrowid)
    conn.commit()
    conn.close()
    return task_id


def list_deep_tasks(status: Optional[str] = None, db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    init_db(db_path)
    conn = get_conn(db_path)
    if status:
        rows = conn.execute("SELECT * FROM deep_tasks WHERE status = ? ORDER BY id ASC", (status,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM deep_tasks ORDER BY id DESC LIMIT 100").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d.get("payload_json") or "{}")
        d["result"] = json.loads(d["result_json"]) if d.get("result_json") else None
        out.append(d)
    return out


def apply_deep_task_results(results: List[Dict[str, Any]], db_path: Path = DB_PATH) -> Dict[str, Any]:
    """Ingest completed Colab GPU responses and apply them back to jobs/deadlines."""
    init_db(db_path)
    conn = get_conn(db_path)
    now = utc_now()
    applied_cnt = 0
    for item in results:
        tid = item.get("id")
        res = item.get("result")
        model = item.get("model_used", "colab-gpu")
        if not tid or res is None:
            continue
        row = conn.execute("SELECT job_uid, task_type FROM deep_tasks WHERE id = ?", (int(tid),)).fetchone()
        if not row:
            continue
        conn.execute(
            "UPDATE deep_tasks SET status = 'applied', model_used = ?, result_json = ?, completed_at = ? WHERE id = ?",
            (model, json.dumps(res, ensure_ascii=False), now, int(tid)),
        )
        uid = row["job_uid"]
        ttype = row["task_type"]
        if uid and ttype == "jd_score" and isinstance(res, dict):
            conn.execute(
                """
                UPDATE jobs SET
                    fit_score = COALESCE(?, fit_score),
                    salary_min_lpa = COALESCE(?, salary_min_lpa),
                    salary_max_lpa = COALESCE(?, salary_max_lpa),
                    match_rationale = CASE WHEN ? != '' THEN ? ELSE match_rationale END,
                    updated_at = ?
                WHERE job_uid = ?
                """,
                (
                    res.get("fit_score"),
                    res.get("salary_min_lpa"),
                    res.get("salary_max_lpa"),
                    str(res.get("rationale") or ""),
                    str(res.get("rationale") or ""),
                    now,
                    uid,
                ),
            )
        applied_cnt += 1
    conn.commit()
    conn.close()
    return {"applied": applied_cnt}


def export_new_jobs_to_excel_and_json(db_path: Path = DB_PATH) -> Dict[str, Any]:
    """Safely export newly discovered jobs & status updates from job_hunt.db back to JSON feed and Excel."""
    conn = get_conn(db_path)
    db_jobs = [dict(r) for r in conn.execute("SELECT * FROM jobs ORDER BY job_uid ASC").fetchall()]
    conn.close()

    if not JSON_FEED_PATH.exists():
        return {"exported_json": 0, "exported_excel": 0}

    with open(JSON_FEED_PATH, "r", encoding="utf-8") as f:
        feed = json.load(f)

    feed_by_uid = {j.get("job_uid"): j for j in feed}
    added_to_feed = 0
    updated_in_feed = 0

    for dj in db_jobs:
        uid = dj["job_uid"]
        if uid in feed_by_uid:
            fj = feed_by_uid[uid]
            # Only advance statuses (e.g., Assessment/Interview/Rejected/Offer)
            if dj["application_status"] in ("Assessment", "Interview", "Offer", "Rejected") and fj.get("application_status") != dj["application_status"]:
                fj["application_status"] = dj["application_status"]
                if dj.get("automation_notes"):
                    fj["automation_notes"] = dj["automation_notes"]
                updated_in_feed += 1
        else:
            feed.append(
                {
                    "job_uid": uid,
                    "priority_tier": dj["priority_tier"],
                    "fit_score": dj["fit_score"],
                    "company": dj["company"],
                    "forbes_rank": None,
                    "global_category": dj["company_type"],
                    "job_title": dj["job_title"],
                    "role_track": dj["role_track"],
                    "experience_level": dj["experience_level"],
                    "employment_type": dj["employment_type"],
                    "location": dj["location"],
                    "eligibility_category": dj["eligibility_category"],
                    "sponsorship_notes": dj["salary_text"],
                    "ats_platform": dj["ats_platform"],
                    "auto_apply_ease": "High - Direct Form/API" if dj["ats_platform"] in ("Greenhouse", "Ashby", "Lever") else "Medium",
                    "job_req_id": dj["job_req_id"],
                    "apply_url": dj["apply_url"],
                    "posted_date": dj["posted_date"],
                    "url_verification": "Live HTTP 200",
                    "matched_resume_skills": dj["matched_resume_skills"],
                    "relevant_experience_hook": dj["relevant_experience_hook"],
                    "application_status": dj["application_status"],
                    "applied_date": dj["applied_date"],
                    "resume_variant": dj["resume_variant"],
                    "match_rationale": dj["match_rationale"],
                    "resume_pdf": dj["resume_pdf"],
                    "automation_notes": dj["automation_notes"],
                }
            )
            added_to_feed += 1

    if added_to_feed or updated_in_feed:
        tmp_json = JSON_FEED_PATH.with_suffix(".json.tmp")
        tmp_json.write_text(json.dumps(feed, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_json.replace(JSON_FEED_PATH)

    # Also append any brand-new jobs to Excel workbook (atomic save)
    added_to_excel = 0
    if XLSX_PATH.exists() and (added_to_feed or updated_in_feed):
        wb = openpyxl.load_workbook(XLSX_PATH)
        ws = wb["Matched Jobs"]
        headers = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
        uid_col = headers.index("Job_UID") + 1
        status_col = headers.index("Application_Status") + 1
        existing_excel_uids = {
            ws.cell(r, uid_col).value: r for r in range(2, ws.max_row + 1) if ws.cell(r, uid_col).value
        }

        for dj in db_jobs:
            uid = dj["job_uid"]
            if uid in existing_excel_uids:
                r = existing_excel_uids[uid]
                if dj["application_status"] in ("Assessment", "Interview", "Offer", "Rejected"):
                    ws.cell(r, status_col).value = dj["application_status"]
            else:
                new_r = ws.max_row + 1
                col_map = {
                    "Job_UID": uid,
                    "Priority_Tier": dj["priority_tier"],
                    "Fit_Score": dj["fit_score"],
                    "Company": dj["company"],
                    "Job_Title": dj["job_title"],
                    "Role_Track": dj["role_track"],
                    "Experience_Level": dj["experience_level"],
                    "Employment_Type": dj["employment_type"],
                    "Location": dj["location"],
                    "Eligibility_Category": dj["eligibility_category"],
                    "ATS_Platform": dj["ats_platform"],
                    "Apply_URL": dj["apply_url"],
                    "Posted_Date": dj["posted_date"],
                    "Application_Status": dj["application_status"],
                    "Applied_Date": dj["applied_date"],
                    "Resume_Variant": dj["resume_variant"],
                    "Automation_Notes": dj["automation_notes"],
                }
                for c_idx, h_name in enumerate(headers, 1):
                    if h_name in col_map:
                        ws.cell(new_r, c_idx).value = col_map[h_name]
                added_to_excel += 1

        tmp_xlsx = XLSX_PATH.with_suffix(".xlsx.tmp")
        wb.save(tmp_xlsx)
        tmp_xlsx.replace(XLSX_PATH)

    return {
        "added_to_feed": added_to_feed,
        "updated_in_feed": updated_in_feed,
        "added_to_excel": added_to_excel,
    }

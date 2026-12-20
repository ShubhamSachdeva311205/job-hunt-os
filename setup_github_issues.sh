#!/usr/bin/env bash
set -euo pipefail

REPO="ShubhamSachdeva311205/job-hunt-os"

echo "Creating private repo: $REPO ..."
gh repo create "$REPO" --private \
  --description "Daily 6:30 AM job discovery engine, SQLite/Postgres REST API, Gmail status tracker, dual-tier local LLM router, and minimal monochrome analytics dashboard" \
  --clone=false || echo "Repo may already exist — continuing to open issues..."

echo "Creating feature request issues..."

gh issue create --repo "$REPO" \
  --title "[Feature] Daily 6:30 AM Multi-Source Job Discovery Engine (100-150 new jobs/day)" \
  --body "## Goal
Run automatically every day at **6:30 AM IST** to discover **100–150 new verified openings** matching SWE/Backend, AI/ML, Data Engineering, Cloud/DevOps, QA/SDET, and Security roles.

## Sources & Watchlist
- Public ATS APIs: Greenhouse, Ashby, Lever, SmartRecruiters, Workday
- LinkedIn public/guest job listings
- Startup & emerging boards: YC/Wellfound, Tal, and other new hiring portals
- Priority company watchlist: **Anthropic, Qualcomm, BlackRock, Visa, Intel, Walmart** (plus active referral tagging)

## Location Scope
- Pan-India (all Indian cities + Remote India)
- Global Remote (India-eligible, e.g. Canonical)

## Acceptance Criteria
- Deduplicates against SQLite/Postgres DB by URL and (company, title)
- Tags active referral companies automatically
- Runs unattended at 6:30 AM IST via scheduled automation"

gh issue create --repo "$REPO" \
  --title "[Feature] Compensation & Role-Fit Scoring with Startup CTC Rules" \
  --body "## Goal
Score and filter every newly discovered opening before adding it to the active queue.

## Compensation Rules
- **Startups:** Expect **~20+ LPA**; **15–16 LPA** acceptable if the company and role quality are strong
- **MNCs / Big Tech:** Match 2027 New Grad / 0–2 yr roles across SWE, AI/ML, Data, Cloud, QA, Security

## Acceptance Criteria
- Extracts or estimates CTC/compensation band when listed
- Assigns fit score, priority tier (P1/P2/P3), role track, and tailored resume variant
- Persists rationale and salary metadata in the database"

gh issue create --repo "$REPO" \
  --title "[Feature] SQLite/Postgres Database, Local REST API & Bidirectional Excel Sync" \
  --body "## Goal
Back both the HTML dashboard and Excel tracker with a proper database and local REST API so daily updates stay atomic and consistent.

## Scope
- SQLite database (`jobs.db`) working out-of-the-box + 1-to-1 PostgreSQL schema (`schema_postgres.sql`)
- Tables: `jobs`, `referrals`, `submissions` (exact filled form answers), `status_history`, `deadlines`, `daily_runs`
- Local REST API serving jobs, analytics aggregates, referrals, deadlines, and status updates
- Daily bidirectional sync with `Shubham_Sachdeva_Summer2027_500Plus_Matched_Jobs.xlsx` and `matched_jobs_automation_feed.json`"

gh issue create --repo "$REPO" \
  --title "[Feature] Gmail Auto-Sync for Rejections, Assessments & Interview Invites" \
  --body "## Goal
Automatically scan Gmail via IMAP to track replies, rejections, assessments, and interview invites.

## Scope
- Detect `Rejected`, `Assessment`, `Interview`, and `Offer` emails and match them to `jobs` in the DB
- Extract action links, next steps, and deadlines (e.g., Canonical Written Interview due ~Dec 29, 2026)
- Surface active deadlines and reply history directly in the dashboard"

gh issue create --repo "$REPO" \
  --title "[Feature] Minimal Monochrome HTML Tracker & Analytics Dashboard" \
  --body "## Goal
Build an ultra-clean, minimal HTML dashboard connected to the local REST API.

## Design Requirements
- Strictly minimal, high-contrast monochrome layout (no loud colors; subtle muted accents only in visualizations)
- KPI strip: Total Jobs, Applied, Rejections, Further Rounds / Interviews, Active Deadlines, Referral Matches
- Rich visualizations: application funnel, daily applications & discoveries over time, breakdown by company, role track, ATS, location, and salary band
- Deep multi-faceted filtering: **role, location, salary/CTC, company, status, referral-only, ATS, priority tier, and free-text search**
- Dedicated **Next Steps, Deadlines & Useful Links** panel (including Canonical Written Interview link & deadline, job posting links, and per-application filled-answer receipts)"

gh issue create --repo "$REPO" \
  --title "[Feature] Dual-Tier Local LLM Router (Fast vs. Deep Model on Apple M2 Pro 16 GB)" \
  --body "## Goal
Use local Ollama models as much as possible with smart model routing for efficiency on Apple M2 Pro (16 GB unified memory).

## Scope
- **Fast tier:** Lightweight local model (`qwen3.5:9b` or faster 4B–7B model) for bulk classification, deduplication, and simple field resolution
- **Deep tier:** Newer/stronger open-source model (Dec 2026) for complex JD fit scoring, startup compensation evaluation, and Gmail reply/deadline extraction
- Automatic graceful fallback if only one model is loaded"

echo "Done! All 6 issues opened on https://github.com/$REPO/issues"

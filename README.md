# job-hunt-os

Personal daily job-discovery engine, SQLite/PostgreSQL-ready REST API, Gmail status & deadline tracker, dual-tier local Ollama LLM router, and minimal monochrome HTML analytics dashboard.

## Features
- **Daily 6:30 AM IST Multi-Source Job Discovery (`discovery.py`)**: Scans Greenhouse (40+ boards), Ashby (20+ AI/startup boards), Lever (15+ boards), LinkedIn public guest search, Remotive, and Himalayas for **Pan-India + India-eligible Global Remote** roles.
- **Priority Watchlist & Startup CTC Rules (`config.py`)**: Highlights Anthropic, Qualcomm, BlackRock, Visa, Intel, Walmart, and other top companies; enforces startup CTC rules (≥20 LPA target, 15–16 LPA for strong company/role).
- **Database + Local REST API + Excel Sync (`database.py`, `server.py`, `schema_postgres.sql`)**: Runs immediately on SQLite (`job_hunt.db`) with a 1-to-1 PostgreSQL schema (`schema_postgres.sql`) and bidirectional Excel/JSON feed sync.
- **Gmail Auto-Sync (`gmail_sync.py`)**: Parses recruiter emails via IMAP to track Rejections, Assessments, Interviews, Offers, and extract deadlines & action links.
- **Minimal Monochrome Dashboard (`dashboard/`)**: Ultra-clean monochrome UI with subtle muted chart accents, multi-faceted filtering (role, location, salary, company, status, ATS, company type, referral, watchlist, remote), active deadlines, useful links, and per-application filled-answer receipts.
- **Dual-Tier Local LLM Router (`llm_router.py`)**: Uses local Ollama (`fast` tier for bulk triage, `deep` tier for complex JD/email analysis on Apple M2 Pro 16 GB).

## Quick Start

```bash
# 1. Start the minimal HTML dashboard & local REST API (http://127.0.0.1:8787)
python3 /Users/shubhamsachdeva/Documents/LEETCODE/job-hunt-os/server.py

# 2. Run the daily 6:30 AM discovery + Gmail + Excel sync manually
python3 /Users/shubhamsachdeva/Documents/LEETCODE/job-hunt-os/run_daily.py --target 150
```

## Optional Local LLM Upgrade (Apple M2 Pro 16 GB)
Your Mac currently has `qwen3.5:9b` (6.6 GB) and `gemma4:e4b` (9.6 GB) installed. Once Ollama's proxy is cleared, you can pull a stronger deep-tier model while keeping `qwen3.5:9b` for fast bulk triage:
```bash
ollama pull qwen3:14b          # or qwen2.5-coder:14b
```
`llm_router.py` will automatically route heavy JD/email tasks to the 14B model and lightweight tasks to `qwen3.5:9b`.

-- PostgreSQL-compatible schema for job-hunt-os
-- Load into PostgreSQL via: psql -d job_hunt -f schema_postgres.sql

CREATE TABLE IF NOT EXISTS jobs (
    job_uid TEXT PRIMARY KEY,
    priority_tier TEXT DEFAULT 'P2 - Strong Fit (75-84)',
    fit_score REAL DEFAULT 75,
    company TEXT NOT NULL,
    company_type TEXT DEFAULT 'Enterprise', -- Startup | Big Tech | Enterprise | MNC
    job_title TEXT NOT NULL,
    role_track TEXT DEFAULT 'SWE/Backend',
    experience_level TEXT DEFAULT 'New Grad / 0-2 yrs',
    employment_type TEXT DEFAULT 'Full-Time',
    location TEXT DEFAULT '',
    is_remote BOOLEAN NOT NULL DEFAULT FALSE,
    eligibility_category TEXT DEFAULT '',
    ats_platform TEXT DEFAULT '',
    source TEXT DEFAULT 'feed', -- feed | greenhouse | ashby | lever | linkedin | tal | remotive | arbeitnow
    job_req_id TEXT DEFAULT '',
    apply_url TEXT NOT NULL,
    posted_date TEXT DEFAULT '',
    discovered_date TEXT DEFAULT '',
    salary_min_lpa REAL,
    salary_max_lpa REAL,
    salary_text TEXT DEFAULT '',
    meets_ctc_rule BOOLEAN NOT NULL DEFAULT TRUE,
    matched_resume_skills TEXT DEFAULT '',
    relevant_experience_hook TEXT DEFAULT '',
    resume_variant TEXT DEFAULT '',
    resume_pdf TEXT DEFAULT '',
    match_rationale TEXT DEFAULT '',
    application_status TEXT NOT NULL DEFAULT 'Not Started',
    applied_date TEXT DEFAULT '',
    automation_notes TEXT DEFAULT '',
    has_referral BOOLEAN NOT NULL DEFAULT FALSE,
    is_watchlist BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS referrals (
    id SERIAL PRIMARY KEY,
    company TEXT NOT NULL UNIQUE,
    referrer_name TEXT DEFAULT '',
    referrer_contact TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active',
    notes TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS deadlines (
    id SERIAL PRIMARY KEY,
    job_uid TEXT REFERENCES jobs(job_uid) ON DELETE SET NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'Assessment',
    due_date TEXT DEFAULT '',
    action_url TEXT DEFAULT '',
    next_steps TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending', -- Pending | Completed | Missed
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS email_events (
    id SERIAL PRIMARY KEY,
    message_id TEXT UNIQUE,
    job_uid TEXT REFERENCES jobs(job_uid) ON DELETE SET NULL,
    company TEXT DEFAULT '',
    sender TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    received_at TEXT DEFAULT '',
    classification TEXT DEFAULT 'Other', -- Interview | Assessment | Rejection | Offer | Confirmation | Other
    action_url TEXT DEFAULT '',
    deadline_date TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS submissions (
    id SERIAL PRIMARY KEY,
    job_uid TEXT NOT NULL REFERENCES jobs(job_uid) ON DELETE CASCADE,
    company TEXT DEFAULT '',
    job_title TEXT DEFAULT '',
    apply_url TEXT DEFAULT '',
    ats_platform TEXT DEFAULT '',
    status TEXT NOT NULL,
    applied_date TEXT DEFAULT '',
    mode TEXT DEFAULT '',
    resume_pdf TEXT DEFAULT '',
    fields_filled INTEGER NOT NULL DEFAULT 0,
    filled_fields_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    creative_fields_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    screenshot TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS status_history (
    id SERIAL PRIMARY KEY,
    job_uid TEXT NOT NULL REFERENCES jobs(job_uid) ON DELETE CASCADE,
    old_status TEXT,
    new_status TEXT NOT NULL,
    notes TEXT DEFAULT '',
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS daily_runs (
    id SERIAL PRIMARY KEY,
    run_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    new_jobs_found INTEGER NOT NULL DEFAULT 0,
    emails_synced INTEGER NOT NULL DEFAULT 0,
    total_jobs INTEGER NOT NULL DEFAULT 0,
    applied_count INTEGER NOT NULL DEFAULT 0,
    rejected_count INTEGER NOT NULL DEFAULT 0,
    interview_count INTEGER NOT NULL DEFAULT 0,
    summary TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS deep_tasks (
    id SERIAL PRIMARY KEY,
    job_uid TEXT REFERENCES jobs(job_uid) ON DELETE SET NULL,
    task_type TEXT NOT NULL, -- jd_score | email_parse | form_answer | creative_draft
    prompt TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | completed | applied | failed
    model_used TEXT DEFAULT '',
    result_json JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_deep_tasks_status ON deep_tasks (status);

CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs (LOWER(company));
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (application_status);
CREATE INDEX IF NOT EXISTS idx_jobs_role ON jobs (role_track);
CREATE INDEX IF NOT EXISTS idx_jobs_location ON jobs (LOWER(location));
CREATE INDEX IF NOT EXISTS idx_jobs_salary ON jobs (salary_max_lpa);
CREATE INDEX IF NOT EXISTS idx_jobs_referral ON jobs (has_referral);
CREATE INDEX IF NOT EXISTS idx_jobs_watchlist ON jobs (is_watchlist);

"""Central configuration for job-hunt-os."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
LEETCODE_ROOT = PROJECT_DIR.parent
LEGACY_AUTOMATOR_DIR = LEETCODE_ROOT / "job_automator"

# Existing Excel & JSON feed (bidirectional sync targets)
XLSX_PATH = LEETCODE_ROOT / "Shubham_Sachdeva_Summer2027_500Plus_Matched_Jobs.xlsx"
JSON_FEED_PATH = LEETCODE_ROOT / "matched_jobs_automation_feed.json"
LEGACY_SUBMISSIONS_DIR = LEGACY_AUTOMATOR_DIR / "logs" / "submissions"
LEGACY_DOTENV_PATH = LEGACY_AUTOMATOR_DIR / ".env"
LEGACY_PROFILE_PATH = LEGACY_AUTOMATOR_DIR / "candidate_profile.yaml"

# Primary local database
DB_PATH = PROJECT_DIR / "job_hunt.db"
DASHBOARD_DIR = PROJECT_DIR / "dashboard"

# Local server settings
SERVER_HOST = "127.0.0.1"
SERVER_PORT = int(os.environ.get("JOB_HUNT_PORT", "8787"))

# Dual-tier local Ollama configuration (Apple M2 Pro 16 GB unified memory)
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
# Fast tier: bulk triage, title/location/role classification (gold standard for 16GB M2 Pro)
FAST_MODEL_CANDIDATES = [
    os.environ.get("JOB_HUNT_FAST_MODEL", ""),
    "qwen3.5:9b",
    "qwen3:8b",
    "qwen2.5-coder:7b",
]
# Deep tier: complex JD scoring, startup CTC evaluation, Gmail interview/deadline extraction
DEEP_MODEL_CANDIDATES = [
    os.environ.get("JOB_HUNT_DEEP_MODEL", ""),
    "gemma4:12b",
    "deepseek-r1:14b",
    "gemma4:e4b",
    "qwen3.5:9b",
]

# Compensation rules (in INR LPA)
STARTUP_TARGET_MIN_LPA = 20.0
STARTUP_STRONG_ROLE_MIN_LPA = 15.0
MNC_MIN_LPA = 12.0

# Active referrals to highlight & track
DEFAULT_REFERRALS = [
    ("Intel", "Active", "Internal referral available — prioritize before direct apply"),
    ("Walmart", "Active", "Internal referral available — prioritize before direct apply"),
    ("Visa", "Active", "Internal referral available — prioritize before direct apply"),
]

# Priority watchlist companies (never miss openings)
WATCHLIST_COMPANIES = [
    "Anthropic",
    "Qualcomm",
    "BlackRock",
    "Visa",
    "Intel",
    "Walmart",
    "Canonical",
    "Google",
    "Microsoft",
    "Amazon",
    "NVIDIA",
    "Databricks",
    "Stripe",
    "Cloudflare",
    "Confluent",
    "Snowflake",
    "Atlassian",
    "Uber",
    "Airbnb",
    "Razorpay",
    "Zerodha",
    "Postman",
    "BrowserStack",
    "Rubrik",
    "Cohesity",
    "Nutanix",
    "Palo Alto Networks",
    "CrowdStrike",
    "Goldman Sachs",
    "JPMorgan",
    "Morgan Stanley",
    "DE Shaw",
    "Tower Research",
    "Sprinklr",
    "Meesho",
    "Swiggy",
    "Zomato",
    "PhonePe",
    "CRED",
    "Groww",
]

# Public Greenhouse / Ashby / Lever board slugs for daily high-signal discovery
GREENHOUSE_BOARDS = [
    "anthropic",
    "canonical",
    "databricks",
    "stripe",
    "cloudflare",
    "rubrik",
    "twilio",
    "datadog",
    "mongodb",
    "gitlab",
    "figma",
    "airtable",
    "scaleai",
    "postman",
    "browserstack",
    "razorpay",
    "groww",
    "phonepe",
    "zscaler",
    "elastic",
    "hashicorp",
    "samsara",
    "brex",
    "vercel",
    "pinterest",
    "dropbox",
    "reddit",
    "coinbase",
    "robinhood",
    "doordash",
    "lyft",
    "chime",
    "plaid",
    "gusto",
    "checkr",
    "flexport",
    "airwallex",
    "gocardless",
    "wise",
    "monzo",
]

ASHBY_BOARDS = [
    "openai",
    "perplexity",
    "linear",
    "ramp",
    "vanta",
    "retool",
    "supabase",
    "modal",
    "cohere",
    "elevenlabs",
    "cursor",
    "harvey",
    "crusoe",
    "abridge",
    "deel",
    "langchain",
    "weights-and-biases",
    "mercor",
    "writer",
    "posthog",
]

LEVER_BOARDS = [
    "palantir",
    "netflix",
    "atlassian",
    "spotify",
    "plaid",
    "coupa",
    "veeva",
    "zoox",
    "rigetti",
    "wealthfront",
    "ro",
    "outreach",
    "clari",
    "highspot",
    "benchling",
]

# Target role tracks & keywords
TARGET_ROLE_KEYWORDS = (
    "software engineer",
    "sde",
    "swe",
    "backend",
    "full stack",
    "fullstack",
    "frontend",
    "ai engineer",
    "ml engineer",
    "machine learning",
    "artificial intelligence",
    "llm",
    "genai",
    "data engineer",
    "data scientist",
    "analytics engineer",
    "devops",
    "cloud engineer",
    "site reliability",
    "sre",
    "platform engineer",
    "infrastructure",
    "security engineer",
    "appsec",
    "cybersecurity",
    "qa engineer",
    "sdet",
    "test automation",
    "quality engineer",
    "graduate",
    "new grad",
    "university grad",
    "entry level",
    "junior",
    "intern",
    "associate",
)

SENIOR_EXCLUDE_KEYWORDS = (
    "staff ",
    "principal ",
    "director",
    "vp ",
    "vice president",
    "head of ",
    "distinguished",
    "architect",
    "manager",
    "lead ",
    "sr. ",
    "senior ",
    "iii",
    "iv",
    " 5+",
    " 6+",
    " 7+",
    " 8+",
    " 10+",
)

INDIA_LOCATION_KEYWORDS = (
    "india",
    "bengaluru",
    "bangalore",
    "hyderabad",
    "pune",
    "mumbai",
    "chennai",
    "gurgaon",
    "gurugram",
    "noida",
    "delhi",
    "ncr",
    "kolkata",
    "ahmedabad",
    "kochi",
    "thiruvananthapuram",
    "chandigarh",
    "jaipur",
    "indore",
    "coimbatore",
    "nagpur",
    "apac",
    "asia pacific",
)

GLOBAL_REMOTE_KEYWORDS = (
    "worldwide",
    "global",
    "anywhere",
    "work from anywhere",
    "remote - apac",
    "home based - worldwide",
    "home based - apac",
    "distributed",
)

US_ONLY_EXCLUDE_KEYWORDS = (
    "us only",
    "usa only",
    "united states only",
    "remote - us",
    "remote (us)",
    "remote, us",
    "us remote",
    "north america only",
    "uk only",
    "eu only",
    "emea only",
    "canada only",
)

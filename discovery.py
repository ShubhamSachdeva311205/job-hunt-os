#!/usr/bin/env python3
"""Multi-source daily job discovery engine (target: 100-150 new verified jobs/day).

Sources:
  - Greenhouse public JSON API (40+ boards incl. Anthropic, Canonical, Databricks, Stripe, Razorpay, Groww, PhonePe)
  - Ashby public JSON API (20+ AI/startup boards incl. OpenAI, Perplexity, Linear, Cursor, Supabase, Cohere)
  - Lever public JSON API (15+ boards incl. Palantir, Atlassian, Spotify, Plaid)
  - LinkedIn public guest search (Pan-India + priority watchlist: Anthropic, Qualcomm, BlackRock, Visa, Intel, Walmart)
  - Global/Remote startup boards (Remotive, Himalayas, Arbeitnow, Tal)
"""
from __future__ import annotations

import argparse
import html
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

import httpx

from config import (
    ASHBY_BOARDS,
    GLOBAL_REMOTE_KEYWORDS,
    GREENHOUSE_BOARDS,
    INDIA_LOCATION_KEYWORDS,
    LEVER_BOARDS,
    SENIOR_EXCLUDE_KEYWORDS,
    STARTUP_STRONG_ROLE_MIN_LPA,
    STARTUP_TARGET_MIN_LPA,
    TARGET_ROLE_KEYWORDS,
    US_ONLY_EXCLUDE_KEYWORDS,
    WATCHLIST_COMPANIES,
)
from database import upsert_discovered_jobs
from llm_router import DualTierLLMRouter

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html;q=0.9,*/*;q=0.8",
}

WATCHLIST_LOWER = [w.lower() for w in WATCHLIST_COMPANIES]


def _clean_html(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(txt)).strip()


def _is_relevant_title(title: str) -> bool:
    tl = (title or "").lower()
    if not tl:
        return False
    if any(ex in tl for ex in SENIOR_EXCLUDE_KEYWORDS):
        return False
    return any(kw in tl for kw in TARGET_ROLE_KEYWORDS)


def _is_eligible_location(location: str, title: str = "", snippet: str = "") -> Tuple[bool, bool, str]:
    """Return (eligible, is_remote, eligibility_category) for Pan-India + India-eligible Global Remote."""
    loc_l = (location or "").lower()
    full_l = f"{location} {title}".lower()

    if any(ex in loc_l for ex in US_ONLY_EXCLUDE_KEYWORDS):
        return False, False, ""

    is_india = any(k in loc_l for k in INDIA_LOCATION_KEYWORDS)
    is_global_remote = any(k in loc_l for k in GLOBAL_REMOTE_KEYWORDS)
    is_remote_word = "remote" in loc_l or "home based" in loc_l or "work from home" in loc_l

    if is_india:
        cat = "Remote (India Eligible)" if is_remote_word else "Pan-India"
        return True, is_remote_word, cat

    if is_global_remote and not any(ex in full_l for ex in US_ONLY_EXCLUDE_KEYWORDS):
        return True, True, "Remote (India Eligible)"

    # Plain "Remote" without country restriction
    if loc_l.strip() in ("remote", "anywhere", "worldwide", "remote (global)"):
        return True, True, "Remote (India Eligible)"

    return False, False, ""


def _parse_salary_lpa(text: str) -> Tuple[Optional[float], Optional[float], str]:
    """Extract INR LPA or USD annual salary (converted conservatively at ~84 INR/USD) from text."""
    if not text:
        return None, None, ""
    # INR LPA patterns e.g. "18 - 25 LPA", "₹20 LPA", "15-22 lakhs"
    m_lpa = re.search(r"(?:₹|rs\.?|inr)?\s*(\d{1,2}(?:\.\d+)?)\s*(?:[-–to]+\s*(\d{1,2}(?:\.\d+)?))?\s*(?:lpa|lakhs?|lac)", text, re.IGNORECASE)
    if m_lpa:
        lo = float(m_lpa.group(1))
        hi = float(m_lpa.group(2)) if m_lpa.group(2) else lo
        if 3 <= lo <= 150 and 3 <= hi <= 180:
            return lo, hi, f"₹{lo:g}–{hi:g} LPA" if hi != lo else f"₹{lo:g} LPA"

    # USD annual patterns e.g. "$80,000 - $120,000"
    m_usd = re.search(r"\$\s*(\d{2,3}),?(\d{3})\s*(?:[-–to]+\s*\$?\s*(\d{2,3}),?(\d{3}))?", text)
    if m_usd:
        lo_usd = int(m_usd.group(1) + m_usd.group(2))
        hi_usd = int(m_usd.group(3) + m_usd.group(4)) if m_usd.group(3) else lo_usd
        lo_lpa = round(lo_usd * 84 / 100000, 1)
        hi_lpa = round(hi_usd * 84 / 100000, 1)
        return lo_lpa, hi_lpa, f"${lo_usd:,}–${hi_usd:,} (~₹{lo_lpa:g}–{hi_lpa:g} LPA)"

    return None, None, ""


def _route_track_and_resume(title: str) -> Tuple[str, str, str]:
    tl = (title or "").lower()
    if any(k in tl for k in ("security", "appsec", "cyber", "infosec")):
        return "Cybersecurity/AppSec", "Security-AI-Focus", "resumes/Shubham_Sachdeva_Security_Resume.pdf"
    if any(k in tl for k in ("ai ", " ai", "ml ", "machine learning", "llm", "genai", "deep learning", "nlp")):
        return "AI/ML", "AI-ML-Focus", "resumes/Shubham_Sachdeva_AI_Resume.pdf"
    if any(k in tl for k in ("data engineer", "data scien", "analytics", "etl", "spark", "warehouse")):
        return "Data Eng", "Data-Eng-Focus", "resumes/Shubham_Sachdeva_Data_Resume.pdf"
    if any(k in tl for k in ("sdet", "qa ", "quality", "test automation", "testing")):
        return "SDET/QA Automation", "SDET-Automation-Focus", "resumes/Shubham_Sachdeva_QA_Resume.pdf"
    if any(k in tl for k in ("devops", "sre", "site reliability", "cloud", "infrastructure", "platform", "kubernetes", "network")):
        return "DevOps/Cloud/NetAuto", "DevOps-NetAuto-Focus", "resumes/Shubham_Sachdeva_Cloud_Resume.pdf"
    return "SWE/Backend", "SWE-Backend-Focus", "resumes/Shubham_Sachdeva_SWE_Resume.pdf"


def _score_candidate(item: Dict[str, Any]) -> Dict[str, Any]:
    """Assign fit_score, priority_tier, company_type, and startup CTC compliance."""
    company = item["company"]
    title = item["job_title"]
    is_wl = any(w in company.lower() for w in WATCHLIST_LOWER)
    comp_type = item.get("company_type") or ("Big Tech" if is_wl else "Startup")
    lo, hi, sal_txt = _parse_salary_lpa(f"{item.get('salary_text', '')} {item.get('snippet', '')}")

    score = 74.0
    if is_wl:
        score += 10
    if any(k in title.lower() for k in ("graduate", "new grad", "entry", "2026", "2027", "junior", "associate")):
        score += 7
    if item.get("ats_platform") in ("Greenhouse", "Ashby", "Lever"):
        score += 3

    meets_ctc = True
    if comp_type == "Startup" and hi is not None:
        if hi >= STARTUP_TARGET_MIN_LPA:
            score += 6
        elif hi >= STARTUP_STRONG_ROLE_MIN_LPA:
            score += 1
        else:
            meets_ctc = False
            score -= 20

    score = min(98.0, max(50.0, score))
    if score >= 85:
        tier = "P1 - Must Apply (85-100)"
    elif score >= 75:
        tier = "P2 - Strong Fit (75-84)"
    else:
        tier = "P3 - Good Fit (65-74)"

    track, variant, pdf = _route_track_and_resume(title)
    item.update(
        {
            "company_type": comp_type,
            "fit_score": round(score, 1),
            "priority_tier": tier,
            "role_track": track,
            "resume_variant": variant,
            "resume_pdf": pdf,
            "salary_min_lpa": lo,
            "salary_max_lpa": hi,
            "salary_text": sal_txt or item.get("salary_text", ""),
            "meets_ctc_rule": meets_ctc,
        }
    )
    return item


def _fetch_greenhouse_board(slug: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        resp = httpx.get(
            f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
            headers=HEADERS,
            timeout=12.0,
        )
        if resp.status_code != 200:
            return out
        company = slug.replace("-", " ").title()
        for j in resp.json().get("jobs", []):
            title = j.get("title") or ""
            loc = (j.get("location") or {}).get("name") or ""
            if not _is_relevant_title(title):
                continue
            elig, is_rem, cat = _is_eligible_location(loc, title)
            if not elig:
                continue
            snippet = _clean_html(j.get("content") or "")[:600]
            out.append(
                {
                    "company": company,
                    "job_title": title,
                    "location": loc,
                    "is_remote": is_rem,
                    "eligibility_category": cat,
                    "ats_platform": "Greenhouse",
                    "source": "greenhouse",
                    "job_req_id": str(j.get("id") or ""),
                    "apply_url": j.get("absolute_url") or "",
                    "posted_date": (j.get("updated_at") or "")[:10] or date.today().isoformat(),
                    "snippet": snippet,
                }
            )
    except Exception:
        pass
    return out


def _fetch_ashby_board(slug: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        resp = httpx.get(
            f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
            headers=HEADERS,
            timeout=12.0,
        )
        if resp.status_code != 200:
            return out
        company = slug.replace("-", " ").title()
        for j in resp.json().get("jobs", []):
            title = j.get("title") or ""
            loc = j.get("location") or ""
            if not _is_relevant_title(title):
                continue
            elig, is_rem, cat = _is_eligible_location(loc, title)
            if not elig:
                continue
            sal_info = j.get("compensation") or {}
            sal_txt = str(sal_info.get("compensationTierSummary") or "")
            out.append(
                {
                    "company": company,
                    "company_type": "Startup",
                    "job_title": title,
                    "location": loc,
                    "is_remote": is_rem or bool(j.get("isRemote")),
                    "eligibility_category": cat,
                    "ats_platform": "Ashby",
                    "source": "ashby",
                    "job_req_id": str(j.get("id") or ""),
                    "apply_url": j.get("jobUrl") or j.get("applyUrl") or "",
                    "posted_date": (j.get("publishedAt") or "")[:10] or date.today().isoformat(),
                    "salary_text": sal_txt,
                    "snippet": _clean_html(j.get("descriptionPlain") or "")[:600],
                }
            )
    except Exception:
        pass
    return out


def _fetch_lever_board(slug: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        resp = httpx.get(
            f"https://api.lever.co/v0/postings/{slug}?mode=json",
            headers=HEADERS,
            timeout=12.0,
        )
        if resp.status_code != 200:
            return out
        company = slug.replace("-", " ").title()
        for j in resp.json():
            title = j.get("text") or ""
            cats = j.get("categories") or {}
            loc = cats.get("location") or ""
            if not _is_relevant_title(title):
                continue
            elig, is_rem, cat = _is_eligible_location(loc, title)
            if not elig:
                continue
            out.append(
                {
                    "company": company,
                    "job_title": title,
                    "location": loc,
                    "is_remote": is_rem,
                    "eligibility_category": cat,
                    "ats_platform": "Lever",
                    "source": "lever",
                    "job_req_id": str(j.get("id") or ""),
                    "apply_url": j.get("hostedUrl") or j.get("applyUrl") or "",
                    "posted_date": date.today().isoformat(),
                    "snippet": (j.get("descriptionPlain") or "")[:600],
                }
            )
    except Exception:
        pass
    return out


def _fetch_linkedin_guest(query: str, location: str = "India") -> List[Dict[str, Any]]:
    """Fetch public LinkedIn guest job search cards (no login required)."""
    out: List[Dict[str, Any]] = []
    try:
        url = (
            "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
            f"?keywords={quote_plus(query)}&location={quote_plus(location)}&f_TPR=r86400&start=0"
        )
        resp = httpx.get(url, headers=HEADERS, timeout=14.0, follow_redirects=True)
        if resp.status_code != 200:
            return out
        body = resp.text
        cards = re.findall(r"<li[\s\S]*?</li>", body)
        for card in cards[:25]:
            m_title = re.search(r'base-search-card__title[^>]*>([\s\S]*?)</h3>', card)
            m_comp = re.search(r'base-search-card__subtitle[^>]*>[\s\S]*?([A-Za-z0-9 &.,\-]+)\s*</(?:a|h4)>', card)
            m_loc = re.search(r'job-search-card__location[^>]*>([\s\S]*?)</span>', card)
            m_url = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"?]+)', card)
            if not (m_title and m_url):
                continue
            title = _clean_html(m_title.group(1))
            company = _clean_html(m_comp.group(1)) if m_comp else "LinkedIn Employer"
            loc = _clean_html(m_loc.group(1)) if m_loc else location
            if not _is_relevant_title(title):
                continue
            elig, is_rem, cat = _is_eligible_location(loc, title)
            if not elig:
                continue
            out.append(
                {
                    "company": company,
                    "job_title": title,
                    "location": loc,
                    "is_remote": is_rem,
                    "eligibility_category": cat,
                    "ats_platform": "LinkedIn",
                    "source": "linkedin",
                    "apply_url": m_url.group(1),
                    "posted_date": date.today().isoformat(),
                    "snippet": f"{company} {title} {loc}",
                }
            )
    except Exception:
        pass
    return out


def _fetch_remotive() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        resp = httpx.get("https://remotive.com/api/remote-jobs?category=software-dev&limit=80", headers=HEADERS, timeout=14.0)
        if resp.status_code != 200:
            return out
        for j in resp.json().get("jobs", []):
            title = j.get("title") or ""
            loc = j.get("candidate_required_location") or "Worldwide"
            if not _is_relevant_title(title):
                continue
            elig, is_rem, cat = _is_eligible_location(loc, title)
            if not elig:
                continue
            out.append(
                {
                    "company": j.get("company_name") or "Startup",
                    "company_type": "Startup",
                    "job_title": title,
                    "location": loc,
                    "is_remote": True,
                    "eligibility_category": cat or "Remote (India Eligible)",
                    "ats_platform": "Remotive",
                    "source": "remotive",
                    "job_req_id": str(j.get("id") or ""),
                    "apply_url": j.get("url") or "",
                    "posted_date": (j.get("publication_date") or "")[:10] or date.today().isoformat(),
                    "salary_text": j.get("salary") or "",
                    "snippet": _clean_html(j.get("description") or "")[:600],
                }
            )
    except Exception:
        pass
    return out


def _fetch_himalayas() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        resp = httpx.get("https://himalayas.app/jobs/api?limit=80", headers=HEADERS, timeout=14.0)
        if resp.status_code != 200:
            return out
        for j in resp.json().get("jobs", []):
            title = j.get("title") or ""
            locs = j.get("locationRestrictions") or ["Worldwide"]
            loc = ", ".join(locs) if isinstance(locs, list) else str(locs)
            if not _is_relevant_title(title):
                continue
            elig, is_rem, cat = _is_eligible_location(loc, title)
            if not elig:
                continue
            sal_min = j.get("minSalary")
            sal_max = j.get("maxSalary")
            sal_txt = f"${sal_min:,}–${sal_max:,}" if sal_min and sal_max else ""
            out.append(
                {
                    "company": j.get("companyName") or "Startup",
                    "company_type": "Startup",
                    "job_title": title,
                    "location": loc or "Worldwide",
                    "is_remote": True,
                    "eligibility_category": cat or "Remote (India Eligible)",
                    "ats_platform": "Himalayas",
                    "source": "himalayas",
                    "apply_url": j.get("applicationLink") or j.get("guid") or "",
                    "posted_date": date.today().isoformat(),
                    "salary_text": sal_txt,
                    "snippet": _clean_html(j.get("excerpt") or "")[:600],
                }
            )
    except Exception:
        pass
    return out


def run_discovery(target_new: int = 150, use_llm: bool = False) -> Dict[str, Any]:
    """Run all discovery sources concurrently, filter by role/location/CTC, and store new jobs."""
    raw_candidates: List[Dict[str, Any]] = []
    source_counts: Dict[str, int] = {}

    tasks = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        for slug in GREENHOUSE_BOARDS:
            tasks.append(("greenhouse", pool.submit(_fetch_greenhouse_board, slug)))
        for slug in ASHBY_BOARDS:
            tasks.append(("ashby", pool.submit(_fetch_ashby_board, slug)))
        for slug in LEVER_BOARDS:
            tasks.append(("lever", pool.submit(_fetch_lever_board, slug)))

        # Priority LinkedIn queries (Watchlist + Pan-India New Grad tracks)
        li_queries = [
            ("Anthropic OR Qualcomm OR BlackRock OR Visa OR Intel OR Walmart software", "India"),
            ("Graduate Software Engineer", "India"),
            ("AI ML Engineer 2026 OR 2027", "India"),
            ("Backend Software Engineer Junior", "India"),
            ("Data Engineer Entry Level", "India"),
            ("Site Reliability Engineer OR DevOps Junior", "India"),
        ]
        for q, loc in li_queries:
            tasks.append(("linkedin", pool.submit(_fetch_linkedin_guest, q, loc)))

        tasks.append(("remotive", pool.submit(_fetch_remotive)))
        tasks.append(("himalayas", pool.submit(_fetch_himalayas)))

        for src_name, fut in tasks:
            try:
                res = fut.result(timeout=20)
                if res:
                    source_counts[src_name] = source_counts.get(src_name, 0) + len(res)
                    raw_candidates.extend(res)
            except Exception:
                continue

    scored = [_score_candidate(c) for c in raw_candidates]
    # Enforce startup CTC filter (drop startups explicitly listed below 15 LPA)
    filtered = [c for c in scored if c.get("meets_ctc_rule", True)]
    # Sort highest fit & watchlist first
    filtered.sort(key=lambda x: (x.get("fit_score", 0), x.get("ats_platform") in ("Greenhouse", "Ashby", "Lever")), reverse=True)

    if target_new > 0:
        filtered = filtered[: target_new * 2]  # allow headroom for duplicates already in DB

    # Optional local deep-LLM enrichment on top 15 candidates
    if use_llm and filtered:
        router = DualTierLLMRouter()
        if router.deep_model:
            for item in filtered[:15]:
                llm_res = router.score_job(
                    item["company"], item["job_title"], item["location"], item.get("snippet", "")
                )
                if llm_res and isinstance(llm_res, dict):
                    if llm_res.get("fit_score") is not None:
                        item["fit_score"] = float(llm_res["fit_score"])
                    if llm_res.get("rationale"):
                        item["match_rationale"] = str(llm_res["rationale"])
                    if llm_res.get("salary_max_lpa") and not item.get("salary_max_lpa"):
                        item["salary_min_lpa"] = llm_res.get("salary_min_lpa")
                        item["salary_max_lpa"] = llm_res.get("salary_max_lpa")

    db_res = upsert_discovered_jobs(filtered[:target_new] if target_new > 0 else filtered)
    return {
        "raw_fetched": len(raw_candidates),
        "qualified": len(filtered),
        "source_counts": source_counts,
        **db_res,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Run multi-source job discovery")
    ap.add_argument("--target", type=int, default=150)
    ap.add_argument("--llm", action="store_true")
    args = ap.parse_args()
    out = run_discovery(target_new=args.target, use_llm=args.llm)
    print("Discovery complete:", out)

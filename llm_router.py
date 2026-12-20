"""Dual-tier Local LLM Router using Ollama on Apple Silicon (M2 Pro 16 GB).

- `fast` tier: lightweight model for bulk classification, role routing, and quick extraction
- `deep` tier: stronger model for JD fit scoring, startup CTC reasoning, and email/deadline parsing
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

import httpx

from config import DEEP_MODEL_CANDIDATES, FAST_MODEL_CANDIDATES, OLLAMA_BASE_URL


class DualTierLLMRouter:
    def __init__(self, base_url: str = OLLAMA_BASE_URL) -> None:
        self.base_url = base_url.rstrip("/")
        self.installed_models: List[str] = self._detect_models()
        self.fast_model: Optional[str] = self._pick_model(FAST_MODEL_CANDIDATES)
        self.deep_model: Optional[str] = self._pick_model(DEEP_MODEL_CANDIDATES)

    def _detect_models(self) -> List[str]:
        try:
            with httpx.Client(trust_env=False, timeout=3.0) as client:
                resp = client.get(f"{self.base_url}/api/tags")
            if resp.status_code == 200:
                data = resp.json()
                return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except Exception:
            pass
        return []

    def _pick_model(self, candidates: List[str]) -> Optional[str]:
        if not self.installed_models:
            return None
        for cand in candidates:
            if not cand:
                continue
            for m in self.installed_models:
                if m == cand or m.startswith(cand + ":") or cand in m:
                    return m
        return self.installed_models[0]

    def status(self) -> Dict[str, Any]:
        return {
            "online": bool(self.installed_models),
            "base_url": self.base_url,
            "installed_models": self.installed_models,
            "fast_model": self.fast_model,
            "deep_model": self.deep_model,
            "recommended_upgrade": (
                "Install qwen3:14b or qwen2.5-coder:14b for the deep tier once Ollama network is active "
                "(e.g. `ollama pull qwen3:14b`), keeping qwen3.5:9b for fast bulk triage."
                if self.fast_model == self.deep_model
                else "Dual-tier routing active"
            ),
        }

    def generate_json(
        self,
        prompt: str,
        tier: str = "fast",
        timeout: float = 30.0,
    ) -> Optional[Dict[str, Any]]:
        """Call Ollama /api/generate with JSON output and parse robustly."""
        model = self.deep_model if tier == "deep" else self.fast_model
        if not model:
            return None
        try:
            with httpx.Client(trust_env=False, timeout=timeout) as client:
                resp = client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "stream": False,
                        "format": "json",
                        "options": {"temperature": 0.1, "num_predict": 400},
                    },
                )
            if resp.status_code != 200:
                return None
            raw = (resp.json().get("response") or "").strip()
            # Strip think blocks if present
            raw = re.sub(r"<think>[\s\S]*?</think>", "", raw).strip()
            return json.loads(raw)
        except Exception:
            return None

    def score_job(self, company: str, title: str, location: str, snippet: str) -> Optional[Dict[str, Any]]:
        """Use deep tier to classify company_type, role_track, fit_score, and estimated CTC."""
        prompt = (
            "You are a career assistant for a 2027 CS/Engineering new grad in India (Python, AI/ML, Backend, "
            "Docker/K8s, CI/CD, QA/Security; 16 months internship exp at Intel & KonaAi).\n"
            f"Company: {company}\nTitle: {title}\nLocation: {location}\nSnippet: {snippet[:900]}\n"
            "Return ONLY valid JSON with keys: "
            '{"relevant": true/false, "fit_score": 0-100, "company_type": "Startup"|"Big Tech"|"Enterprise", '
            '"role_track": "SWE/Backend"|"AI/ML"|"Data Eng"|"DevOps/Cloud/NetAuto"|"SDET/QA Automation"|"Cybersecurity/AppSec", '
            '"salary_min_lpa": number or null, "salary_max_lpa": number or null, "rationale": "1 short sentence"}'
        )
        return self.generate_json(prompt, tier="deep", timeout=35.0)

    def classify_email(self, sender: str, subject: str, body: str) -> Optional[Dict[str, Any]]:
        """Use deep tier to classify a recruiter email and extract deadlines/action links."""
        prompt = (
            "Classify this job application email. Return ONLY valid JSON with keys: "
            '{"company": "...", "classification": "Interview"|"Assessment"|"Rejection"|"Offer"|"Confirmation"|"Other", '
            '"deadline_date": "YYYY-MM-DD or empty string", "action_url": "url or empty string", '
            '"next_steps": "short action summary"}'
            f"\nFrom: {sender}\nSubject: {subject}\nBody:\n{body[:1800]}"
        )
        return self.generate_json(prompt, tier="deep", timeout=35.0)

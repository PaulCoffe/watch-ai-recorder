"""OpenAI-compatible & Gemini LLM analyzer for noise filtering and note structuring."""

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import Settings

DEFAULT_SYSTEM_PROMPT = """You analyze voice recordings from a wearable watch and phone.
Analyze the transcript and respond ONLY with valid JSON matching this schema:
{
  "is_noise": boolean,
  "category": "note" | "idea" | "meeting" | "noise" | "other",
  "title": "Short descriptive title (max 80 chars)",
  "summary": "Concise 1-3 sentence summary in the same language as the transcript",
  "key_decisions": ["Decision 1", "..."],
  "action_items": ["Action item 1", "..."],
  "tags": ["tag1", "tag2"]
}
Rules:
1. Set "is_noise": true and "category": "noise" if the transcript is empty,
   unintelligible, ambient noise, accidental pocket audio, or non-speech filler.
2. Otherwise classify accurately as "note", "idea", "meeting", or "other".
3. Extract only real decisions and concrete action items explicitly present in the transcript.
4. Provide 2 to 4 concise lowercase tags."""

_NOISE_PATTERNS = re.compile(
    r"^(\s|\[.*?\]|\(.*?\)|\.|,|!|\?|-|um+|uh+|hmm+|тишина|музыка|шум)+$",
    re.IGNORECASE,
)


@dataclass(slots=True)
class AnalysisResult:
    is_noise: bool
    category: str
    title: str
    summary: str
    key_decisions: list[str] = field(default_factory=list)
    action_items: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


def is_trivial_noise(transcript: str) -> bool:
    """Return True if transcript is empty, pure filler tags, or fewer than 3 words."""
    cleaned = transcript.strip()
    if not cleaned:
        return True
    if _NOISE_PATTERNS.match(cleaned):
        return True
    words = re.findall(r"\w+", cleaned)
    return len(words) < 3


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1)
    else:
        brace_start = text.find("{")
        brace_end = text.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            text = text[brace_start : brace_end + 1]
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response JSON must be an object")
    return parsed


def _normalize_result(data: dict[str, Any], transcript: str) -> AnalysisResult:
    is_noise = bool(data.get("is_noise", False))
    category = str(data.get("category", "note")).lower().strip()
    if category not in {"note", "idea", "meeting", "noise", "other"}:
        category = "noise" if is_noise else "other"
    if is_noise:
        category = "noise"

    title = str(data.get("title") or "").strip()[:255]
    if not title:
        title = "Ambient Noise" if is_noise else transcript.strip()[:60] or "Voice Recording"

    summary = str(data.get("summary") or "").strip()
    if not summary and not is_noise:
        summary = transcript.strip()[:280]

    decisions = [str(x).strip() for x in (data.get("key_decisions") or []) if str(x).strip()]
    actions = [str(x).strip() for x in (data.get("action_items") or []) if str(x).strip()]
    tags = [
        str(x).strip().lower().replace(" ", "-")
        for x in (data.get("tags") or [])
        if str(x).strip()
    ]
    if not tags and not is_noise:
        tags = ["voice-note", category]

    return AnalysisResult(
        is_noise=is_noise,
        category=category,
        title=title,
        summary=summary,
        key_decisions=decisions,
        action_items=actions,
        tags=tags,
    )


class LLMAnalyzer:
    """Structured transcript analyzer with OpenAI-compatible, Gemini, and disabled modes."""

    def __init__(self, settings: Settings) -> None:
        self.backend = settings.llm_backend
        self.base_url = settings.llm_api_base_url.rstrip("/")
        self.api_key = settings.llm_api_key.strip()
        self.model = settings.llm_model
        self.default_system_prompt = settings.llm_system_prompt.strip() or DEFAULT_SYSTEM_PROMPT

    async def analyze(
        self,
        transcript: str,
        custom_prompt: str | None = None,
    ) -> AnalysisResult:
        """Analyze transcript; short-circuit empty/noise inputs without an API call."""
        if is_trivial_noise(transcript):
            return AnalysisResult(
                is_noise=True,
                category="noise",
                title="Filtered Ambient Noise",
                summary="Recording contained no intelligible speech.",
                tags=["noise"],
            )

        if self.backend == "disabled" or not self.api_key:
            return self._fallback_analysis(transcript)

        system_prompt = (custom_prompt or "").strip() or self.default_system_prompt

        if self.backend == "gemini":
            raw_json = await self._call_gemini(system_prompt, transcript)
        else:
            raw_json = await self._call_openai_compatible(system_prompt, transcript)

        parsed = _extract_json_object(raw_json)
        return _normalize_result(parsed, transcript)

    def _fallback_analysis(self, transcript: str) -> AnalysisResult:
        cleaned = " ".join(transcript.strip().split())
        first_sentence = re.split(r"[.!?]\s+", cleaned, maxsplit=1)[0][:80]
        return AnalysisResult(
            is_noise=False,
            category="note",
            title=first_sentence or "Voice Note",
            summary=cleaned[:280],
            key_decisions=[],
            action_items=[],
            tags=["voice-note", "unprocessed-llm"],
        )

    async def _call_openai_compatible(self, system_prompt: str, transcript: str) -> str:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Transcript:\n{transcript}"},
            ],
        }
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()

        return str(body["choices"][0]["message"]["content"])

    async def _call_gemini(self, system_prompt: str, transcript: str) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": f"Transcript:\n{transcript}"}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(
                url,
                params={"key": self.api_key},
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()

        return str(body["candidates"][0]["content"]["parts"][0]["text"])

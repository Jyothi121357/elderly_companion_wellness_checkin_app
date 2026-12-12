"""Translating a reminder into the elder's language.

- Indian languages: Bhashini (Government of India, free) when BHASHINI_INFERENCE_API_KEY is set.
- Foreign languages, and Indian ones until Bhashini is approved or if it fails: MyMemory
  (free, no sign-up; about 50,000 characters a day when a contact email is given).

Each reminder is translated once, when the family saves it, and the family can correct the
result before saving, so usage stays tiny.
"""
import logging
import re
from dataclasses import dataclass

import httpx

from app.config import get_settings
from app.languages import LANGUAGES, is_indian

logger = logging.getLogger("translate")

MYMEMORY_URL = "https://api.mymemory.translated.net/get"
BHASHINI_URL = "https://dhruva-api.bhashini.gov.in/services/inference/pipeline"
# Bhashini's general Indian-language translation model (IndicTrans2). Check it against the
# dashboard when the key arrives; on any error the app falls back to MyMemory.
BHASHINI_TRANSLATION_SERVICE = "ai4bharat/indictrans-v2-all-gpu--t4"
CHUNK = 450  # MyMemory takes up to 500 bytes per request, so long messages go in pieces


class TranslationError(Exception):
    pass


@dataclass
class Translation:
    text: str
    provider: str  # "same language" | "bhashini" | "mymemory"


def _chunks(text: str) -> list[str]:
    """Split on sentence ends so each piece stays under the request limit."""
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.!?।])\s+", text.strip()):
        while len(sentence.encode()) > CHUNK:  # one very long sentence: cut by words
            cut = sentence[:CHUNK // 3].rsplit(" ", 1)[0] or sentence[:CHUNK // 3]
            parts.append(cut)
            sentence = sentence[len(cut):].strip()
        if current and len((current + " " + sentence).encode()) > CHUNK:
            parts.append(current)
            current = sentence
        else:
            current = (current + " " + sentence).strip()
    if current:
        parts.append(current)
    return parts


def _mymemory(text: str, source: str, target: str) -> str:
    contact = get_settings().translate_contact_email or get_settings().gmail_address
    out = []
    with httpx.Client(timeout=15) as client:
        for piece in _chunks(text):
            params = {"q": piece, "langpair": f"{source}|{target}"}
            if contact:
                params["de"] = contact
            res = client.get(MYMEMORY_URL, params=params)
            data = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
            status = int(data.get("responseStatus") or res.status_code)
            translated = (data.get("responseData") or {}).get("translatedText")
            if status != 200 or not translated:
                raise TranslationError(f"MyMemory: {data.get('responseDetails') or res.status_code}")
            out.append(translated)
    return " ".join(out)


def _bhashini(text: str, source: str, target: str, key: str) -> str:
    body = {
        "pipelineTasks": [{"taskType": "translation", "config": {
            "language": {"sourceLanguage": source, "targetLanguage": target},
            "serviceId": BHASHINI_TRANSLATION_SERVICE}}],
        "inputData": {"input": [{"source": text}]},
    }
    res = httpx.post(BHASHINI_URL, json=body, headers={"Authorization": key}, timeout=20)
    if res.status_code != 200:
        raise TranslationError(f"Bhashini: HTTP {res.status_code}")
    try:
        return res.json()["pipelineResponse"][0]["output"][0]["target"]
    except (KeyError, IndexError, ValueError) as exc:
        raise TranslationError("Bhashini: unexpected answer") from exc


def translate(text: str, source: str, target: str) -> Translation:
    text = (text or "").strip()
    if source not in LANGUAGES or target not in LANGUAGES:
        raise TranslationError("That language isn't supported")
    if not text or source == target:
        return Translation(text, "same language")
    key = get_settings().bhashini_inference_api_key
    if key and is_indian(source) and is_indian(target):
        try:
            return Translation(_bhashini(text, source, target, key), "bhashini")
        except Exception as exc:  # fall back rather than leave the family stuck
            logger.warning("Bhashini failed, using MyMemory instead: %s", exc)
    try:
        return Translation(_mymemory(text, source, target), "mymemory")
    except TranslationError:
        raise
    except Exception as exc:
        raise TranslationError("Couldn't reach the translation service. Check the internet, or type it yourself.") from exc

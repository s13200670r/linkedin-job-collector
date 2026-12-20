from __future__ import annotations

import re

from langdetect import DetectorFactory, detect_langs
from langdetect.lang_detect_exception import LangDetectException


# The detector is probabilistic; a fixed seed makes repeat runs stable.
DetectorFactory.seed = 0


def detect_language(text: str | None) -> tuple[str, float]:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    if len(normalized) < 120:
        return "unknown", 0.0
    try:
        predictions = detect_langs(normalized[:20000])
    except LangDetectException:
        return "unknown", 0.0
    if not predictions:
        return "unknown", 0.0
    prediction = predictions[0]
    return prediction.lang, float(prediction.prob)


def is_confidently_english(language: str, confidence: float) -> bool:
    return language == "en" and confidence >= 0.75

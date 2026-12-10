"""Rule-based filter that blocks secrets, financial and ID numbers, and health data.

This is a heuristic, not a guarantee: it can miss unusual secrets and can block a
harmless fact. It errs on the side of blocking. It returns only a category name,
never the matched text, so callers can report the reason without leaking content.
"""

from __future__ import annotations

import re
import unicodedata

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_ARABIC_MARKS = re.compile("[ً-ْٰـ]")  # harakat, dagger alef, tatweel
_ALEF_FORMS = str.maketrans("أإآ", "ااا")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_DIGITS)
    text = _ARABIC_MARKS.sub("", text).translate(_ALEF_FORMS)
    return " ".join(text.lower().split())


# Arabic patterns are written in normalized form (alef without hamza, no harakat).
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "credential": (
        r"\bpass(?:word|wd|code|phrase)s?\b",
        r"\bpwd\b",
        r"\bpin(?:\s+code)?\b",
        r"\botp\b",
        r"\btokens?\b",
        r"\bapi[\s_-]?keys?\b",
        r"\bsecret(?:\s+key)?s?\b",
        r"\bbearer\b",
        r"\bcredentials?\b",
        r"\bprivate\s+key\b",
        r"كلمة\s*(?:ال)?(?:مرور|سر)",
        r"(?:ال)?رقم\s+(?:ال)?سري",
        r"رمز\s+(?:ال)?(?:تحقق|دخول|مرور)",
        r"توكن",
        r"مفتاح\s+(?:ال)?(?:api|سري|خاص)",
    ),
    "financial": (
        r"\b(?:credit|debit|bank)\s+cards?\b",
        r"\bcard\s+(?:number|no\.?|details)\b",
        r"\bcvv\b|\bcvc\b",
        r"\biban\b",
        r"\bswift\b",
        r"\bbank\s+account\b",
        r"\baccount\s+(?:number|no\.?)\b",
        r"\brouting\s+number\b",
        r"\bsort\s+code\b",
        r"بطاق(?:ة|تي)\s+(?:ال)?(?:ائتمان|بنك|فيزا|خصم)",
        r"رقم\s+(?:ال)?بطاق",
        r"حساب(?:ي)?\s+(?:ال)?بنك",
        r"رقم\s+(?:ال)?حساب",
        r"ايبان",
    ),
    "identity": (
        r"\bssn\b",
        r"\bsocial\s+security\b",
        r"\bnational\s+id\b",
        r"\bid\s+(?:number|no\.?|card)\b",
        r"\bpassport\b",
        r"\bdriver'?s?\s+licen[cs]e\b",
        r"(?:ال)?رقم\s+(?:ال)?قومي",
        r"رقم\s+(?:ال)?هوي",
        r"(?:بطاقة|رقم)\s+(?:ال)?هوية",
        r"(?:ال)?هوية\s+(?:ال)?وطنية",
        r"جواز\s+(?:ال)?سفر",
        r"رخصة\s+(?:ال)?قيادة",
    ),
    "health": (
        r"\bdiagnos(?:is|ed|e)\b",
        r"\bdiseases?\b",
        r"\billness(?:es)?\b",
        r"\bmedications?\b",
        r"\bprescriptions?\b",
        r"\ballerg(?:y|ies|ic)\b",
        r"\bdiabet(?:es|ic)\b",
        r"\bcancer\b",
        r"\bpregnan(?:t|cy)\b",
        r"\bhiv\b",
        r"\bdepression\b",
        r"\bmental\s+health\b",
        r"\bblood\s+(?:pressure|type|sugar)\b",
        r"\bsurgery\b",
        r"\bmy\s+(?:doctor|therapist|symptoms?)\b",
        r"مرض|مريض",
        r"تشخيص",
        r"دواء|ادوية",
        r"علاج",
        r"حامل",
        r"(?:ال)?سكري",
        r"ضغط\s+(?:ال)?دم",
        r"حساسية",
        r"سرطان",
        r"اكتئاب",
    ),
}

_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    kind: tuple(re.compile(pattern) for pattern in patterns)
    for kind, patterns in _KEYWORDS.items()
}

# Card, bank, ID and phone numbers: 9 or more digits, allowing spaces or dashes.
_LONG_NUMBER = re.compile(r"(?:\d[\s-]?){8}\d")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,8}")
_JWT = re.compile(r"\beyJ[\w-]{5,}\.[\w-]{5,}")
_KEY_PREFIX = re.compile(r"\b(?:sk|pk|rk|gsk|ghp|gho|xox[abprs]|AKIA)[-_]?[A-Za-z0-9]{12,}")
# Long random-looking strings that mix letters and digits.
_RANDOM_TOKEN = re.compile(
    r"(?<![\w-])(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{20,}(?![\w-])"
)


def sensitive_category(text: str) -> str | None:
    """Return why the text looks sensitive (a category name), or None if it looks safe."""
    normalized = _normalize(text)
    for kind, patterns in _PATTERNS.items():
        if any(pattern.search(normalized) for pattern in patterns):
            return kind
    if _LONG_NUMBER.search(normalized):
        return "long_number"
    raw = unicodedata.normalize("NFKC", text)
    if _IBAN.search(raw.upper()):
        return "financial"
    if _JWT.search(raw) or _KEY_PREFIX.search(raw) or _RANDOM_TOKEN.search(raw):
        return "secret_like"
    return None

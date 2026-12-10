"""Read the user's question for the four calculation agents (no LLM involved).

Forecasting, Inventory, Pricing and Routing are deterministic. They used to take their
parameters only from ``metadata``, which the chat never fills, so every question produced
the same "all products, default horizon, today" answer. This module turns the question
text itself into parameters:

* which products the user means (SKU like ``BEV-002``, a product name, or a category),
* how far ahead a forecast should look ("next week", "in 14 days", "الشهر القادم"),
* which delivery date a route plan is for ("today", "tomorrow", an ISO date).

Everything is rule-based and testable. When the question names nothing it can match, the
result is empty and the agents behave exactly as before (all products, defaults).
Explicit ``metadata`` values always win over what is read from the text.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from app.business.service import BusinessService

MAX_HORIZON_DAYS = 365

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_ARABIC_MARKS = re.compile("[ً-ْٰـ]")  # harakat, dagger alef, tatweel
_ARABIC_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي"})
_SKU = re.compile(r"\b([a-z]{3})\s?-\s?(\d{1,4})\b")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "ten": 10, "twelve": 12, "fourteen": 14,
}
_UNIT_DAYS = {"day": 1, "week": 7, "month": 30}
_ARABIC_UNIT_DAYS = (("يوم", 1), ("ايام", 1), ("اسبوع", 7), ("اسابيع", 7), ("شهر", 30), ("اشهر", 30), ("شهور", 30))


def normalize(text: str) -> str:
    """Lower-case, NFKC, Arabic digits to ASCII, Arabic letter variants unified."""
    text = unicodedata.normalize("NFKC", text).translate(_DIGITS).lower()
    text = _ARABIC_MARKS.sub("", text).translate(_ARABIC_LETTERS)
    return " ".join(text.replace("&", " and ").split())


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text: str) -> list[str]:
    return [_singular(token) for token in re.findall(r"[a-z0-9]+|[^\W\d_]+", normalize(text))]


def _contains_phrase(tokens: list[str], phrase: list[str]) -> bool:
    if not phrase or len(phrase) > len(tokens):
        return False
    return any(tokens[i : i + len(phrase)] == phrase for i in range(len(tokens) - len(phrase) + 1))


# Small Arabic vocabulary for the seeded categories (matched as normalized substrings,
# because Arabic attaches "ال" and prepositions to the word).
_ARABIC_CATEGORY_WORDS: dict[str, tuple[str, ...]] = {
    "beverages": ("مشروبات",),
    "snacks": ("سناكس", "وجبات خفيفه", "تسالي"),
    "dairy and eggs": ("البان", "منتجات الالبان"),
    "bakery": ("مخبوزات", "مخابز", "مخبز"),
    "household": ("منظفات", "مستلزمات منزليه"),
    "personal care": ("عنايه شخصيه", "العنايه الشخصيه"),
    "frozen foods": ("مجمدات", "اغذيه مجمده"),
    "canned goods": ("معلبات",),
}
_GENERIC_FIRST_WORDS = {"personal"}  # "personal" alone is too common to mean a category


@dataclass(frozen=True)
class CatalogItem:
    id: uuid.UUID
    sku: str
    name: str
    category: str


@dataclass(frozen=True)
class QuestionScope:
    """Products the question is about. Empty ``products`` means "no restriction"."""

    products: tuple[CatalogItem, ...] = ()
    label: str = ""
    unknown_skus: tuple[str, ...] = field(default=())

    @property
    def is_scoped(self) -> bool:
        return bool(self.products)

    @property
    def product_ids(self) -> tuple[uuid.UUID, ...]:
        return tuple(item.id for item in self.products)


def _sku_key(prefix: str, number: str) -> tuple[str, int]:
    return prefix.upper(), int(number)


def match_catalog(question: str, catalog: list[CatalogItem]) -> QuestionScope:
    """Find the products a question refers to: SKUs, product names and categories."""
    text = normalize(question)
    tokens = _tokens(question)
    by_sku = {_sku_key(*re.match(r"([A-Za-z]+)-(\d+)", item.sku).groups()): item for item in catalog if re.match(r"[A-Za-z]+-\d+", item.sku)}  # type: ignore[union-attr]

    chosen: dict[uuid.UUID, CatalogItem] = {}
    labels: list[str] = []
    unknown: list[str] = []

    for prefix, number in _SKU.findall(text):
        item = by_sku.get(_sku_key(prefix, number))
        if item is None:
            unknown.append(f"{prefix.upper()}-{number}")
        elif item.id not in chosen:
            chosen[item.id] = item
            labels.append(item.sku)

    # Product names: the full name ("Coffee Beans 4") beats the shared base name ("Coffee Beans").
    full_hits = [item for item in catalog if _contains_phrase(tokens, _tokens(item.name))]
    name_hits = full_hits
    if not full_hits:
        name_hits = [
            item
            for item in catalog
            if _contains_phrase(tokens, _tokens(re.sub(r"\s*\d+$", "", item.name)))
        ]
    if name_hits:
        label_parts: list[str] = []
        for item in name_hits:
            chosen.setdefault(item.id, item)
            base = re.sub(r"\s*\d+$", "", item.name) if not full_hits else item.name
            if base not in label_parts:
                label_parts.append(base)
        labels.extend(label_parts)

    for category in sorted({item.category for item in catalog}):
        key = normalize(category)
        words = key.split()
        aliases = [_tokens(category)]
        if words[0] not in _GENERIC_FIRST_WORDS:
            aliases.append([_singular(words[0])])
        matched = any(_contains_phrase(tokens, alias) for alias in aliases) or any(
            word in text for word in _ARABIC_CATEGORY_WORDS.get(key, ())
        )
        if matched:
            for item in catalog:
                if item.category == category:
                    chosen.setdefault(item.id, item)
            labels.append(category)

    return QuestionScope(
        products=tuple(sorted(chosen.values(), key=lambda item: item.sku)),
        label=", ".join(dict.fromkeys(labels)),
        unknown_skus=tuple(dict.fromkeys(unknown)),
    )


async def resolve_question_scope(business: "BusinessService", question: str) -> QuestionScope:
    """Load the catalog and match the question against it."""
    categories = {category.id: category.name for category in await business.categories()}
    products = await business.products(limit=1_000)
    catalog = [
        CatalogItem(
            id=product.id,
            sku=product.sku,
            name=product.name,
            category=categories.get(product.category_id, ""),
        )
        for product in products
    ]
    return match_catalog(question, catalog)


def unknown_sku_message(unknown: tuple[str, ...]) -> str:
    codes = ", ".join(unknown)
    return (
        f"I could not find a product with SKU {codes}. "
        "Check the code, or ask about a product name or a category instead."
    )


def parse_horizon_days(question: str) -> int | None:
    """How many days ahead the question asks about, or None if it does not say."""
    text = normalize(question)

    def clamp(days: int) -> int | None:
        return min(days, MAX_HORIZON_DAYS) if days > 0 else None

    numeric = re.search(
        r"(?<!last )(?<!past )\b(\d+|" + "|".join(_NUMBER_WORDS) + r")\s*(day|week|month)s?\b", text
    )
    if numeric and not re.search(r"\b(last|past|previous)\s+" + re.escape(numeric.group(0)), text):
        raw = numeric.group(1)
        count = int(raw) if raw.isdigit() else _NUMBER_WORDS[raw]
        return clamp(count * _UNIT_DAYS[numeric.group(2)])
    for pattern, days in (
        (r"\bnext\s+(year)\b", 365),
        (r"\bnext\s+quarter\b", 90),
        (r"\bfortnight\b", 14),
        (r"\b(next|this|coming)\s+month\b|\bmonthly\b", 30),
        (r"\b(next|this|coming)\s+week\b|\bweekly\b", 7),
        (r"\btomorrow\b", 1),
    ):
        if re.search(pattern, text):
            return days
    # Arabic (normalized: hamza removed, taa marbuta to haa).
    arabic_number = re.search(r"(\d+)\s*(" + "|".join(word for word, _ in _ARABIC_UNIT_DAYS) + r")", text)
    if arabic_number:
        unit = dict(_ARABIC_UNIT_DAYS)[arabic_number.group(2)]
        return clamp(int(arabic_number.group(1)) * unit)
    for pattern, days in (
        (r"اسبوعين", 14),
        (r"شهرين", 60),
        (r"الشهر (القادم|الجاي|الجاى|ده|هذا)|شهر", 30),
        (r"الاسبوع (القادم|الجاي|الجاى|ده|هذا)|اسبوع", 7),
        (r"غدا|بكره|بكرا", 1),
    ):
        if re.search(pattern, text):
            return days
    return None


def parse_target_date(question: str, today: date | None = None) -> date | None:
    """The calendar date a route plan is for, or None for the service default (today)."""
    today = today or date.today()
    text = normalize(question)
    iso = _ISO_DATE.search(text)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            return None
    if re.search(r"\btomorrow\b|غدا|بكره|بكرا", text):
        return today + timedelta(days=1)
    return None

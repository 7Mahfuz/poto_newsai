"""The fixed topic list. AI output is normalized onto it so filters and counts stay clean."""

CATEGORIES = [
    "US",
    "Politics",
    "World",
    "Business",
    "Technology",
    "Science",
    "Health",
    "Climate",
    "Sports",
    "Entertainment",
    "General",
]

_ALIASES = {
    "u.s.": "US", "usa": "US", "national": "US", "nation": "US", "local": "US", "crime": "US", "justice": "US",
    "government": "Politics", "election": "Politics", "elections": "Politics", "policy": "Politics",
    "international": "World", "global": "World", "foreign": "World",
    "economy": "Business", "finance": "Business", "markets": "Business", "money": "Business",
    "tech": "Technology", "ai": "Technology", "science & technology": "Technology",
    "space": "Science", "research": "Science",
    "medicine": "Health", "healthcare": "Health",
    "environment": "Climate", "weather": "Climate", "energy": "Climate",
    "sport": "Sports",
    "culture": "Entertainment", "arts": "Entertainment", "celebrity": "Entertainment", "media": "Entertainment",
}
_BY_LOWER = {c.lower(): c for c in CATEGORIES}


def normalize_category(value: str | None) -> str:
    v = (value or "").strip().lower()
    return _BY_LOWER.get(v) or _ALIASES.get(v) or "General"

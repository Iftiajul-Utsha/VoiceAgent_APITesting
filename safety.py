import math
import re
from collections import Counter

SECRET_PREFIX = re.compile(r"(?i)^\s*(?:sk_|AIza|nvapi-)")
LABELED_SECRET = re.compile(
    r"(?i)\b(?:password|api[\s_-]*key)\b\s*(?:is|:|=)?\s*[\"']?([^\s,;\"']{4,})"
)
CARD_LIKE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
TOKEN = re.compile(r"\b[A-Za-z0-9_-]{32,}\b")


def looks_like_secret(text: str) -> bool:
    if SECRET_PREFIX.search(text) or LABELED_SECRET.search(text) or CARD_LIKE.search(text):
        return True
    for candidate in TOKEN.findall(text):
        counts = Counter(candidate)
        entropy = -sum(
            (count / len(candidate)) * math.log2(count / len(candidate))
            for count in counts.values()
        )
        if entropy >= 3.5:
            return True
    return False

"""Course colours: a small set of muted inks that sit well on paper and on the dark theme.

A course without a chosen colour gets one from its id, so it keeps the same colour everywhere and forever.
"""

import hashlib

PALETTE = [
    ("#3b5b9a", "Blue"), ("#2f7473", "Teal"), ("#3e6b57", "Sage"), ("#6f7a3a", "Olive"), ("#a8741f", "Ochre"),
    ("#b5603a", "Clay"), ("#9a3f4f", "Wine"), ("#6e5a8a", "Plum"), ("#56708a", "Slate"),
]
VALUES = {c for c, _ in PALETTE}


def course_color(course_id, chosen: str | None) -> str:
    if chosen:
        return chosen
    if not course_id:
        return ""
    h = int(hashlib.sha256(str(course_id).encode()).hexdigest()[:8], 16)
    return PALETTE[h % len(PALETTE)][0]

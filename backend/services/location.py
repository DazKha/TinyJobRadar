"""Recover explicit location metadata from verified posting text."""
from __future__ import annotations

import re


def location_from_verified_description(description: str | None) -> str | None:
    """Recover a city line from the posting header without guessing from prose.

    Some job boards render location on its own line without a field label. Only
    inspect the short header: company descriptions and legal notices often name
    other offices and must not be interpreted as this vacancy's location.
    """
    if not description:
        return None
    lines = [line.strip() for line in description.splitlines() if line.strip()][:8]
    city = re.compile(
        r"^(?:Ho Chi Minh(?: City)?|Hồ Chí Minh(?: City)?|HCMC|Hanoi|Hà Nội|Da Nang|Đà Nẵng)(?:\s*,\s*(?:Vietnam|Việt Nam))?$",
        re.IGNORECASE,
    )
    for line in lines:
        value = re.sub(r"^(?:job |work )?location\s*[:\-]\s*", "", line, flags=re.IGNORECASE).strip()
        if city.fullmatch(value):
            return value
    return None

"""Name normalising shared by the lookups: the gender signs survive ("Nidoran♂" and "Nidoran♀" stay apart)."""
from __future__ import annotations

import re
import unicodedata


def norm_words(s) -> str:
    """Lower-case ASCII words split by one space; ♂ -> " m", ♀ -> " f", accents fold ("Flabébé" -> "flabebe")."""
    s = unicodedata.normalize("NFKD", str(s).replace("♂", " m").replace("♀", " f")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def match_name(name, names) -> str | None:
    """The one of `names` a typed `name` spells: in any letter case, else by norm_words ("poke ball" -> "Poké Ball").
    None when none does, or when several different ones do."""
    low, want = str(name or "").lower(), norm_words(name or "")
    hits = {n.lower(): n for n in names if n and (n.lower() == low or norm_words(n) == want != "")}
    return hits.get(low) or (next(iter(hits.values())) if len(hits) == 1 else None)

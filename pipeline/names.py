"""Name normalising shared by the lookups: the gender signs survive ("Nidoran♂" and "Nidoran♀" stay apart)."""
from __future__ import annotations

import re
import unicodedata


def norm_words(s) -> str:
    """Lower-case ASCII words split by one space; ♂ -> " m", ♀ -> " f", accents fold ("Flabébé" -> "flabebe")."""
    s = unicodedata.normalize("NFKD", str(s).replace("♂", " m").replace("♀", " f")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()

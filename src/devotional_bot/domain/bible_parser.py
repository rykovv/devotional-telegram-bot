"""Bible book fuzzy matching (RapidFuzz) and reference parsing."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz

BIBLE_BOOKS_BY_ABBR: dict[str, str] = {
    "gn": "Génesis",
    "ex": "Éxodo",
    "lv": "Levítico",
    "nm": "Números",
    "dt": "Deuteronomio",
    "js": "Josué",
    "jud": "Jueces",
    "rt": "Rut",
    "1sm": "1 Samuel",
    "2sm": "2 Samuel",
    "1kgs": "1 Reyes",
    "2kgs": "2 Reyes",
    "1ch": "1 Crónicas",
    "2ch": "2 Crónicas",
    "ezr": "Esdras",
    "ne": "Nehemías",
    "et": "Ester",
    "job": "Job",
    "ps": "Salmos",
    "prv": "Proverbios",
    "ec": "Eclesiastés",
    "so": "El Cantar de los Cantares",
    "is": "Isaías",
    "jr": "Jeremías",
    "lm": "Lamentaciones",
    "ez": "Ezequiel",
    "dn": "Daniel",
    "ho": "Oseas",
    "jl": "Joel",
    "am": "Amós",
    "ob": "Abdías",
    "jn": "Jonás",
    "mi": "Miqueas",
    "na": "Nahúm",
    "hk": "Habacuc",
    "zp": "Sofonías",
    "hg": "Ageo",
    "zc": "Zacarías",
    "ml": "Malaquías",
    "mt": "Mateo",
    "mk": "Marcos",
    "lk": "Lucas",
    "jo": "Juan",
    "act": "Hechos",
    "rm": "Romanos",
    "1co": "1 Corintios",
    "2co": "2 Corintios",
    "gl": "Gálatas",
    "eph": "Efesios",
    "ph": "Filipenses",
    "cl": "Colosenses",
    "1ts": "1 Tesalonicenses",
    "2ts": "2 Tesalonicenses",
    "1tm": "1 Timoteo",
    "2tm": "2 Timoteo",
    "tt": "Tito",
    "phm": "Filemón",
    "hb": "Hebreos",
    "jm": "Santiago",
    "1pe": "1 Pedro",
    "2pe": "2 Pedro",
    "1jo": "1 Juan",
    "2jo": "2 Juan",
    "3jo": "3 Juan",
    "jd": "Judas",
    "re": "Apocalipsis",
}


@dataclass(frozen=True, slots=True)
class BibleReference:
    book_abbr: str
    book_name: str
    chapter: int
    # Each tuple is (start_verse, end_verse); empty tuple means entire chapter.
    verse_ranges: tuple[tuple[int, int], ...]


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


_NORMALIZED_BOOKS: list[tuple[str, str]] = [
    (abbr, _normalize(name)) for abbr, name in BIBLE_BOOKS_BY_ABBR.items()
]


def match_bible_book(input_str: str) -> str:
    """Return the closest canonical Bible book abbreviation using RapidFuzz."""
    norm_input = _normalize(input_str)
    best_abbr = "gn"
    best_score = -1.0
    for abbr, norm_name in _NORMALIZED_BOOKS:
        if norm_input in (norm_name, abbr):
            return abbr
        score = fuzz.token_set_ratio(norm_input, norm_name)
        if score > best_score:
            best_score = score
            best_abbr = abbr
    return best_abbr


def parse_bible_reference(raw_reference: str) -> BibleReference | None:
    """Parse Spanish Bible references such as:
    - 'Génesis 1'
    - 'Isaías 40:31'
    - '1 Corintios 1:1-6'
    - 'Apocalipsis 14:1-7,12'
    """
    cleaned = raw_reference.strip()
    if not cleaned:
        return None
    try:
        parts = cleaned.split(":")
        left_tokens = parts[0].strip().split()
        if len(left_tokens) < 2:
            return None
        book_raw = " ".join(left_tokens[:-1])
        chapter = int(left_tokens[-1])
        if chapter <= 0:
            return None

        ranges: list[tuple[int, int]] = []
        if len(parts) > 1 and parts[1].strip():
            for seg in parts[1].split(","):
                seg = seg.strip()
                if not seg:
                    continue
                if "-" in seg:
                    bounds = seg.split("-", 1)
                    start, end = int(bounds[0].strip()), int(bounds[1].strip())
                    if start <= 0 or end < start:
                        return None
                    ranges.append((start, end))
                else:
                    verse = int(seg)
                    if verse <= 0:
                        return None
                    ranges.append((verse, verse))
        elif len(parts) > 2:
            return None
    except ValueError:
        return None

    abbr = match_bible_book(book_raw)
    return BibleReference(
        book_abbr=abbr,
        book_name=BIBLE_BOOKS_BY_ABBR[abbr],
        chapter=chapter,
        verse_ranges=tuple(ranges),
    )


def parse_inclusive_range(range_str: str) -> list[int]:
    """Parse an inclusive integer range like '1-5' -> [1, 2, 3, 4, 5]."""
    bounds = range_str.strip().split("-")
    if len(bounds) == 1:
        val = int(bounds[0])
        return [val]
    start, end = int(bounds[0]), int(bounds[1])
    return list(range(start, end + 1))

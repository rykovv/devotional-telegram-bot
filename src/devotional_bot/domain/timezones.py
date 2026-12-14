"""Global IANA timezone registry, region picker presets, and fuzzy city/country resolver.

Replaces GPS location sharing (`timezonefinder`) in chat flows and complements
request-IP timezone detection in Phase 4.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, available_timezones

from rapidfuzz import fuzz, process


@dataclass(frozen=True, slots=True)
class TimezoneOption:
    iana: str
    label: str
    aliases: tuple[str, ...] = ()


REGIONS: dict[str, tuple[str, tuple[TimezoneOption, ...]]] = {
    "latam_n": (
        "🌎 México y Centroamérica",
        (
            TimezoneOption("America/Mexico_City", "Ciudad de México", ("mexico", "cdmx", "guadalajara", "monterrey")),
            TimezoneOption("America/Tijuana", "Tijuana / Baja California", ("baja california", "mexicali")),
            TimezoneOption("America/Cancun", "Cancún / Quintana Roo", ("cancun", "quintana roo")),
            TimezoneOption("America/Guatemala", "Guatemala", ("guatemala",)),
            TimezoneOption("America/El_Salvador", "El Salvador", ("san salvador", "el salvador")),
            TimezoneOption("America/Tegucigalpa", "Honduras", ("honduras", "tegucigalpa")),
            TimezoneOption("America/Managua", "Nicaragua", ("nicaragua", "managua")),
            TimezoneOption("America/Costa_Rica", "Costa Rica", ("costa rica", "san jose")),
            TimezoneOption("America/Panama", "Panamá", ("panama",)),
            TimezoneOption("America/Havana", "Cuba", ("cuba", "la habana", "habana")),
            TimezoneOption("America/Santo_Domingo", "República Dominicana", ("republica dominicana", "santo domingo")),
            TimezoneOption("America/Puerto_Rico", "Puerto Rico", ("puerto rico", "san juan")),
        ),
    ),
    "latam_s": (
        "🌎 Sudamérica",
        (
            TimezoneOption("America/Bogota", "Colombia (Bogotá)", ("colombia", "bogota", "medellin", "cali")),
            TimezoneOption("America/Lima", "Perú (Lima)", ("peru", "lima", "arequipa")),
            TimezoneOption("America/Guayaquil", "Ecuador (Quito/Guayaquil)", ("ecuador", "quito", "guayaquil")),
            TimezoneOption("America/Caracas", "Venezuela (Caracas)", ("venezuela", "caracas")),
            TimezoneOption("America/La_Paz", "Bolivia (La Paz)", ("bolivia", "la paz", "santa cruz")),
            TimezoneOption("America/Santiago", "Chile (Santiago)", ("chile", "santiago")),
            TimezoneOption("America/Asuncion", "Paraguay (Asunción)", ("paraguay", "asuncion")),
            TimezoneOption("America/Argentina/Buenos_Aires", "Argentina (Buenos Aires)", ("argentina", "buenos aires", "cordoba", "rosario")),
            TimezoneOption("America/Montevideo", "Uruguay (Montevideo)", ("uruguay", "montevideo")),
            TimezoneOption("America/Sao_Paulo", "Brasil (São Paulo)", ("brasil", "brazil", "sao paulo", "rio de janeiro")),
        ),
    ),
    "na": (
        "🇺🇸🇨🇦 EE. UU. y Canadá",
        (
            TimezoneOption("America/New_York", "Este (Nueva York / Miami / Toronto)", ("new york", "nueva york", "miami", "washington", "boston", "atlanta", "toronto", "montreal", "est", "edt")),
            TimezoneOption("America/Chicago", "Central (Chicago / Houston / Dallas)", ("chicago", "houston", "dallas", "austin", "san antonio", "cst", "cdt")),
            TimezoneOption("America/Denver", "Montaña (Denver / Salt Lake)", ("denver", "utah", "colorado", "mst", "mdt")),
            TimezoneOption("America/Phoenix", "Arizona (Phoenix — sin DST)", ("phoenix", "arizona")),
            TimezoneOption("America/Los_Angeles", "Pacífico (Los Ángeles / Seattle / Vancouver)", ("los angeles", "california", "san francisco", "san diego", "seattle", "las vegas", "vancouver", "pst", "pdt")),
            TimezoneOption("America/Anchorage", "Alaska (Anchorage)", ("alaska", "anchorage")),
            TimezoneOption("Pacific/Honolulu", "Hawái (Honolulu)", ("hawaii", "hawai", "honolulu")),
            TimezoneOption("America/St_Johns", "Terranova (St. John's, -3:30)", ("newfoundland", "terranova", "st johns")),
        ),
    ),
    "eu": (
        "🇪🇺 Europa",
        (
            TimezoneOption("Europe/Madrid", "España (Madrid / Península)", ("espana", "spain", "madrid", "barcelona", "valencia", "sevilla")),
            TimezoneOption("Atlantic/Canary", "España (Islas Canarias)", ("canarias", "tenerife", "las palmas")),
            TimezoneOption("Europe/London", "Reino Unido (Londres)", ("londres", "london", "uk", "reino unido", "inglaterra")),
            TimezoneOption("Europe/Lisbon", "Portugal (Lisboa)", ("portugal", "lisboa", "lisbon")),
            TimezoneOption("Europe/Paris", "Francia / Alemania / Italia", ("paris", "francia", "berlin", "alemania", "roma", "italia", "suiza", "belgica")),
            TimezoneOption("Europe/Bucharest", "Europa del Este (Bucarest / Atenas)", ("rumania", "bucarest", "grecia", "atenas", "ucrania", "kyiv")),
            TimezoneOption("Europe/Moscow", "Rusia (Moscú)", ("moscu", "moscow", "rusia", "russia")),
        ),
    ),
    "other": (
        "🌏 Asia, África y Oceanía",
        (
            TimezoneOption("Asia/Jerusalem", "Israel (Jerusalén)", ("israel", "jerusalen", "jerusalem", "tel aviv")),
            TimezoneOption("Africa/Johannesburg", "Sudáfrica (Johannesburgo)", ("sudafrica", "johannesburgo")),
            TimezoneOption("Asia/Dubai", "Emiratos Árabes (Dubái)", ("dubai", "emiratos")),
            TimezoneOption("Asia/Kolkata", "India (Nueva Delhi / +5:30)", ("india", "delhi", "mumbai", "kolkata", "calcuta")),
            TimezoneOption("Asia/Kathmandu", "Nepal (Katmandú / +5:45)", ("nepal", "katmandu", "kathmandu")),
            TimezoneOption("Asia/Manila", "Filipinas (Manila)", ("filipinas", "philippines", "manila")),
            TimezoneOption("Asia/Tokyo", "Japón (Tokio)", ("japon", "japan", "tokio", "tokyo")),
            TimezoneOption("Australia/Adelaide", "Australia Central (Adelaida / +9:30)", ("adelaida", "adelaide")),
            TimezoneOption("Australia/Sydney", "Australia Este (Sídney)", ("australia", "sidney", "sydney", "melbourne")),
            TimezoneOption("Australia/Lord_Howe", "Isla Lord Howe (+10:30 / 30m DST)", ("lord howe",)),
            TimezoneOption("Pacific/Auckland", "Nueva Zelanda (Auckland)", ("nueva zelanda", "new zealand", "auckland")),
            TimezoneOption("Pacific/Chatham", "Islas Chatham (+12:45)", ("chatham",)),
        ),
    ),
}


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


_ALL_VALID_IANA: frozenset[str] = frozenset(available_timezones())
_IANA_BY_LOWER: dict[str, str] = {tz.lower(): tz for tz in _ALL_VALID_IANA}

# Search corpus mapping normalized alias -> canonical IANA timezone
_SEARCH_INDEX: dict[str, str] = {}
for _region_title, _options in REGIONS.values():
    for _opt in _options:
        _SEARCH_INDEX[_normalize(_opt.label)] = _opt.iana
        _SEARCH_INDEX[_normalize(_opt.iana)] = _opt.iana
        _SEARCH_INDEX[_normalize(_opt.iana.split("/")[-1].replace("_", " "))] = _opt.iana
        for _alias in _opt.aliases:
            _SEARCH_INDEX[_normalize(_alias)] = _opt.iana

for _iana in _ALL_VALID_IANA:
    if "/" in _iana:
        city = _normalize(_iana.split("/")[-1].replace("_", " "))
        _SEARCH_INDEX.setdefault(city, _iana)


def is_valid_iana(tz_name: str) -> bool:
    return tz_name in _ALL_VALID_IANA


def resolve_timezone_query(query: str, *, min_score: int = 75) -> str | None:
    """Resolve user-typed IANA string, city, or Spanish/English country name to an IANA timezone."""
    cleaned = query.strip()
    if not cleaned:
        return None

    # 1. Exact IANA match (case-insensitive)
    if cleaned in _ALL_VALID_IANA:
        return cleaned
    lowered = cleaned.lower()
    if lowered in _IANA_BY_LOWER:
        return _IANA_BY_LOWER[lowered]

    # 2. Exact normalized alias match
    norm = _normalize(cleaned)
    if norm in _SEARCH_INDEX:
        return _SEARCH_INDEX[norm]

    # 3. Fuzzy match against known cities/countries/IANA entries
    match = process.extractOne(norm, _SEARCH_INDEX.keys(), scorer=fuzz.WRatio)
    if match and match[1] >= min_score:
        return _SEARCH_INDEX[match[0]]

    return None


def format_utc_offset(tz_name: str, now_utc: datetime | None = None) -> str:
    """Format the current UTC offset of an IANA timezone, e.g. 'UTC-07:00' or 'UTC+05:30'."""
    ts = now_utc or datetime.now(UTC)
    offset = ts.astimezone(ZoneInfo(tz_name)).utcoffset()
    if offset is None:
        return "UTC"
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    abs_min = abs(total_minutes)
    hours, minutes = divmod(abs_min, 60)
    return f"UTC{sign}{hours:02d}:{minutes:02d}"

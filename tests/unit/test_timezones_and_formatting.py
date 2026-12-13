"""Unit tests for timezone resolution, Bible reference parsing, and tag-safe HTML splitting."""

from __future__ import annotations

import re

import pytest

from devotional_bot.domain.bible_parser import parse_bible_reference
from devotional_bot.domain.formatting import format_admin_broadcast, split_html_message
from devotional_bot.domain.timezones import resolve_timezone_query


@pytest.mark.parametrize(
    ("query", "expected_iana"),
    [
        ("Madrid", "Europe/Madrid"),
        ("España", "Europe/Madrid"),
        ("Bogotá", "America/Bogota"),
        ("bogota", "America/Bogota"),
        ("cdmx", "America/Mexico_City"),
        ("Ciudad de México", "America/Mexico_City"),
        ("Los Ángeles", "America/Los_Angeles"),
        ("Buenos Aires", "America/Argentina/Buenos_Aires"),
        ("Asia/Kolkata", "Asia/Kolkata"),
        ("asia/kathmandu", "Asia/Kathmandu"),
        ("Katmandú", "Asia/Kathmandu"),
        ("Pacific/Chatham", "Pacific/Chatham"),
    ],
)
def test_resolve_timezone_query(query: str, expected_iana: str) -> None:
    assert resolve_timezone_query(query) == expected_iana


def test_resolve_timezone_query_invalid() -> None:
    assert resolve_timezone_query("") is None
    assert resolve_timezone_query("zzzz_not_a_place_12345") is None


def test_parse_bible_references() -> None:
    ref1 = parse_bible_reference("Génesis 1")
    assert ref1 is not None
    assert ref1.book_abbr == "gn"
    assert ref1.chapter == 1
    assert ref1.verse_ranges == ()

    ref2 = parse_bible_reference("Isaias 40:31")
    assert ref2 is not None
    assert ref2.book_abbr == "is"
    assert ref2.chapter == 40
    assert ref2.verse_ranges == ((31, 31),)

    ref3 = parse_bible_reference("1 corintios 1:1-6")
    assert ref3 is not None
    assert ref3.book_abbr == "1co"
    assert ref3.verse_ranges == ((1, 6),)

    ref4 = parse_bible_reference("apocalipsis 14:1-7,12")
    assert ref4 is not None
    assert ref4.book_abbr == "re"
    assert ref4.verse_ranges == ((1, 7), (12, 12))

    assert parse_bible_reference("SoloLibro") is None
    assert parse_bible_reference("Juan 3:10-5") is None


def test_split_html_message_preserves_balanced_tags() -> None:
    # Simulate a huge chapter like Psalm 119 (>15,000 chars) with nested/repeated HTML tags
    verses = [
        f"[{i}] <i>Bienaventurados los perfectos de camino, los que andan en la ley de Jehová.</i>"
        for i in range(1, 200)
    ]
    huge_html = "📖 <b>Salmos 119</b>\n\n" + "\n".join(verses)
    assert len(huge_html) > 15000

    chunks = split_html_message(huge_html, max_length=4096)
    assert len(chunks) >= 4
    for chunk in chunks:
        assert len(chunk) <= 4096
        # Verify balanced <i> and <b> tags in every single chunk
        assert len(re.findall(r"<i>", chunk)) == len(re.findall(r"</i>", chunk))
        assert len(re.findall(r"<b>", chunk)) == len(re.findall(r"</b>", chunk))


def test_split_html_message_mid_bold_tag() -> None:
    long_bold = "<b>" + ("palabra " * 800) + "</b>"
    chunks = split_html_message(long_bold, max_length=1000)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 1000
        assert chunk.startswith("<b>")
        assert chunk.endswith("</b>")


def test_format_admin_broadcast() -> None:
    assert format_admin_broadcast("Hola#Nuevo - Punto 1 - Punto 2") == "Hola\nNuevo\n - Punto 1\n - Punto 2"

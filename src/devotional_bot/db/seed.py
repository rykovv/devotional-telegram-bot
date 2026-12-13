"""Explicit, idempotent CLI content seeder (never runs at import time).

Usage:
    python -m devotional_bot.db.seed
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from devotional_bot.config import Settings, get_settings
from devotional_bot.db.engine import create_engine_from_url, create_session_factory
from devotional_bot.db.models import (
    Base,
    Bible,
    Book,
    Counsel,
    Devotional,
    Promise,
    Question,
    Statistics,
    Study,
)
from devotional_bot.domain.bible_parser import BIBLE_BOOKS_BY_ABBR
from devotional_bot.logging_config import configure_logging

logger = logging.getLogger(__name__)


def _load_json(path: Path) -> Any:
    # utf-8-sig handles both standard UTF-8 and BOM-prefixed JSON files (e.g. es_rvr.json)
    with path.open("r", encoding="utf-8-sig") as fp:
        return json.load(fp)


async def seed_devotional(
    session: AsyncSession, *, name: str, json_path: Path
) -> int:
    data: list[dict[str, Any]] = _load_json(json_path)
    existing = int(
        await session.scalar(select(func.count(Devotional.id)).where(Devotional.name == name)) or 0
    )
    if existing == len(data):
        logger.info("[SEED] Devotional '%s' already seeded (%d entries).", name, existing)
        return 0

    if existing > 0:
        logger.warning(
            "[SEED] Devotional '%s' had partial count %d/%d; replacing cleanly.",
            name,
            existing,
            len(data),
        )
        await session.execute(delete(Devotional).where(Devotional.name == name))

    rows = [
        Devotional(
            name=name,
            title_date=item["title_date"],
            title=item["title"],
            date=item["date"],
            month=int(item["month"]),
            day=int(item["day"]),
            verse=item["verse"],
            paragraphs_count=int(item["paragraphs_count"]),
            paragraphs=item["paragraphs"],
            urls=item.get("urls") or {},
            telegram_file_ids=item.get("telegram_file_ids") or {},
            year_day=idx,
        )
        for idx, item in enumerate(data, start=1)
    ]
    session.add_all(rows)
    await session.commit()
    logger.info("[SEED] Seeded devotional '%s' (%d entries).", name, len(rows))
    return len(rows)


async def seed_book(session: AsyncSession, *, name: str, json_path: Path) -> int:
    data: list[dict[str, Any]] = _load_json(json_path)
    existing = int(
        await session.scalar(select(func.count(Book.id)).where(Book.name == name)) or 0
    )
    if existing == len(data):
        logger.info("[SEED] Book '%s' already seeded (%d chapters).", name, existing)
        return 0

    if existing > 0:
        await session.execute(delete(Book).where(Book.name == name))

    rows = [
        Book(
            name=name,
            chapter_number=int(ch["chapter_number"]),
            chapter_title=ch["chapter_title"],
            paragraphs_count=int(ch["paragraphs_count"]),
            paragraphs=ch["paragraphs"],
            urls=ch.get("urls") or {},
            telegram_file_ids=ch.get("telegram_file_ids") or {},
        )
        for ch in data
    ]
    session.add_all(rows)
    await session.commit()
    logger.info("[SEED] Seeded book '%s' (%d chapters).", name, len(rows))
    return len(rows)


async def seed_study(
    session: AsyncSession, *, book_name: str, study_name: str, json_path: Path
) -> int:
    data: list[dict[str, Any]] = _load_json(json_path)
    existing = int(
        await session.scalar(select(func.count(Study.id)).where(Study.book_name == book_name)) or 0
    )
    if existing == len(data):
        logger.info("[SEED] Study '%s' already seeded (%d days).", book_name, existing)
        return 0

    if existing > 0:
        await session.execute(delete(Study).where(Study.book_name == book_name))

    rows = [
        Study(
            book_name=book_name,
            study_name=study_name,
            chapter_number=int(item["chapter_number"]),
            chapter_title=item["chapter_title"],
            verse=item["verse"],
            day=int(item["day"]),
            paragraphs_count=int(item["paragraphs_count"]),
            paragraphs=item["paragraphs"],
            chapter_paragraphs=str(item["chapter_paragraphs"]),
            questions=str(item["questions"]),
            urls=item.get("urls") or {},
            telegram_file_ids=item.get("telegram_file_ids") or {},
        )
        for item in data
    ]
    session.add_all(rows)
    await session.commit()
    logger.info("[SEED] Seeded study '%s' (%d days).", book_name, len(rows))
    return len(rows)


async def seed_questions(
    session: AsyncSession, *, book_name: str, study_name: str, json_path: Path
) -> int:
    data: list[dict[str, Any]] = _load_json(json_path)
    existing = int(
        await session.scalar(
            select(func.count(Question.id)).where(Question.book_name == book_name)
        )
        or 0
    )
    if existing == len(data):
        logger.info("[SEED] Questions for '%s' already seeded (%d).", book_name, existing)
        return 0

    if existing > 0:
        await session.execute(delete(Question).where(Question.book_name == book_name))

    rows = [
        Question(
            book_name=book_name,
            study_name=item.get("study_name") or study_name,
            chapter_number=int(item["chapter"]),
            number=int(item["question_number"]),
            question=item["question"],
            options=item["options"],
            correct_option=str(item["correct_option"]).strip().lower(),
            reference=item.get("reference"),
        )
        for item in data
    ]
    session.add_all(rows)
    await session.commit()
    logger.info("[SEED] Seeded %d questions for '%s'.", len(rows), book_name)
    return len(rows)


async def seed_bible(session: AsyncSession, *, json_path: Path) -> int:
    existing = int(await session.scalar(select(func.count(Bible.id))) or 0)
    if existing > 0:
        logger.info("[SEED] Bible RVR1960 already seeded (%d verses).", existing)
        return 0

    bible_data: list[dict[str, Any]] = _load_json(json_path)
    rows: list[Bible] = []
    verse_bible_number = 1
    for book_idx, book in enumerate(bible_data, start=1):
        abbr = book["abbrev"]
        book_name = BIBLE_BOOKS_BY_ABBR[abbr]
        verse_book_number = 1
        for chapter_idx, chapter in enumerate(book["chapters"], start=1):
            for verse_idx, verse_text in enumerate(chapter, start=1):
                rows.append(
                    Bible(
                        book_name=book_name,
                        book_number=book_idx,
                        book_abbr=abbr,
                        chapter_number=chapter_idx,
                        verse_chapter_number=verse_idx,
                        verse_book_number=verse_book_number,
                        verse_bible_number=verse_bible_number,
                        verse=verse_text,
                    )
                )
                verse_book_number += 1
                verse_bible_number += 1

    # Batch insert to keep memory and transaction overhead low
    batch_size = 2000
    for start in range(0, len(rows), batch_size):
        session.add_all(rows[start : start + batch_size])
        await session.flush()
    await session.commit()
    logger.info("[SEED] Seeded Bible RVR1960 (%d verses).", len(rows))
    return len(rows)


async def seed_promises(session: AsyncSession, *, json_path: Path) -> int:
    data: list[dict[str, Any]] = _load_json(json_path)
    existing = int(await session.scalar(select(func.count(Promise.id))) or 0)
    if existing == len(data):
        logger.info("[SEED] Promises already seeded (%d entries).", existing)
        return 0
    if existing > 0:
        await session.execute(delete(Promise))

    rows = [
        Promise(
            original_order=int(item["original_order"]),
            random_order=int(item["random_order"]),
            verse_bible_reference=item["verse_bible_reference"],
        )
        for item in data
    ]
    session.add_all(rows)
    await session.commit()
    logger.info("[SEED] Seeded %d promises.", len(rows))
    return len(rows)


async def seed_counsels(session: AsyncSession, *, json_path: Path) -> int:
    data: list[dict[str, Any]] = _load_json(json_path)
    existing = int(await session.scalar(select(func.count(Counsel.id))) or 0)
    if existing == len(data):
        logger.info("[SEED] Counsels already seeded (%d entries).", existing)
        return 0
    if existing > 0:
        await session.execute(delete(Counsel))

    rows = [
        Counsel(
            original_order=int(item["original_order"]),
            random_order=int(item["random_order"]),
            counsel=item["counsel"],
            reference=item["reference"],
        )
        for item in data
    ]
    session.add_all(rows)
    await session.commit()
    logger.info("[SEED] Seeded %d counsels.", len(rows))
    return len(rows)


async def seed_all(settings: Settings, *, create_tables: bool = False) -> None:
    engine = create_engine_from_url(settings.database_url)
    try:
        if create_tables:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        session_factory = create_session_factory(engine)
        json_dir = settings.json_dir
        async with session_factory() as session:
            # Ensure statistics singleton row exists
            if await session.get(Statistics, 1) is None:
                session.add(Statistics(id=1))
                await session.commit()

            await seed_devotional(
                session,
                name="¡Maranata: El Señor Viene!",
                json_path=json_dir / "es_MSV76.json",
            )
            await seed_devotional(
                session,
                name="A Fin de Conocerle",
                json_path=json_dir / "es_AFC.json",
            )
            await seed_book(
                session,
                name="El Conflicto de los Siglos",
                json_path=json_dir / "es_CS.json",
            )
            await seed_study(
                session,
                book_name="El Conflicto de los Siglos",
                study_name="El Tiempo de Estar Preparado",
                json_path=json_dir / "es_CS_study.json",
            )
            await seed_questions(
                session,
                book_name="El Conflicto de los Siglos",
                study_name="El Tiempo de Estar Preparado",
                json_path=json_dir / "es_CS_quiz.json",
            )
            await seed_bible(session, json_path=json_dir / "es_rvr.json")
            await seed_promises(session, json_path=json_dir / "es_365_promises.json")
            await seed_counsels(session, json_path=json_dir / "es_365_counsels.json")
    finally:
        await engine.dispose()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    asyncio.run(seed_all(settings))


if __name__ == "__main__":
    main()

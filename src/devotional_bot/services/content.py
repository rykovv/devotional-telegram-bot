"""Content composition service (devotionals, books, studies, Bible, promises, counsels)."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devotional_bot.db.repositories import ContentRepository, StatisticsRepository
from devotional_bot.domain.bible_parser import parse_bible_reference
from devotional_bot.domain.catalog import (
    BIBLE_VERSES_COUNT,
    BIBLE_WHITE_MARGIN_COUNT,
    MaterialKind,
    extract_material_name,
    get_material_by_title,
)


@dataclass(frozen=True, slots=True)
class ComposedContent:
    text: str
    file_ids: dict[str, list[str]]
    include_documents: bool = True


class ContentService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def total_items_for_material(self, subscription_title: str) -> int:
        spec = get_material_by_title(subscription_title)
        if spec is None:
            return 0
        async with self._session_factory() as session:
            repo = ContentRepository(session)
            if spec.kind == MaterialKind.DEVOTIONAL:
                return await repo.count_devotionals(spec.content_name)
            if spec.kind == MaterialKind.BOOK:
                return await repo.count_book_chapters(spec.content_name)
            if spec.kind == MaterialKind.STUDY:
                return await repo.count_study_days(spec.content_name)
            if spec.kind == MaterialKind.PROMISE:
                return await repo.count_promises()
            if spec.kind == MaterialKind.COUNSEL:
                return await repo.count_counsels()
        return 0

    async def is_expired(self, subscription_title: str, next_day_number: int) -> bool:
        total = await self.total_items_for_material(subscription_title)
        return total > 0 and next_day_number > total

    async def compose(
        self,
        *,
        subscription_title: str,
        content_date: date,
        sequence_day: int,
    ) -> ComposedContent:
        spec = get_material_by_title(subscription_title)
        if spec is None:
            raise ValueError(f"Unknown material title: {subscription_title!r}")

        if spec.kind == MaterialKind.DEVOTIONAL:
            return await self._compose_devotional(
                spec.content_name, content_date.month, content_date.day, spec.include_documents
            )
        if spec.kind == MaterialKind.BOOK:
            return await self._compose_book(spec.content_name, sequence_day, spec.include_documents)
        if spec.kind == MaterialKind.STUDY:
            return await self._compose_study(spec.content_name, sequence_day, spec.include_documents)
        if spec.kind == MaterialKind.PROMISE:
            return await self._compose_promise(sequence_day)
        if spec.kind == MaterialKind.COUNSEL:
            return await self._compose_counsel(sequence_day)

        raise ValueError(f"Unsupported material kind: {spec.kind}")

    async def _compose_devotional(
        self, name: str, month: int, day: int, include_documents: bool
    ) -> ComposedContent:
        async with self._session_factory() as session:
            devotional = await ContentRepository(session).get_devotional(name, month, day)

        if devotional is None:
            return ComposedContent(
                text=(
                    "Querido hermano/a,\n\n"
                    "Lamentablemente, esta matutina originalmente no tiene este día. "
                    "Mañana usted va a recibir el devocional del día. "
                    "Esto ocurre porque algunos devocionales no tienen días como el 29 de febrero.\n\n"
                    "Pedimos nuestras disculpas,\n"
                    "El equipo de Una Mirada de Fe y Esperanza"
                ),
                file_ids={},
                include_documents=False,
            )

        lines = [
            f"📅 <b>{devotional.date}</b>",
            f"📃 <b>{devotional.title}</b>",
            "",
            f"<i>📖 {devotional.verse}</i>",
            "",
        ]
        for paragraph in devotional.paragraphs:
            lines.append(paragraph)
            lines.append("")
        for source, url in (devotional.urls or {}).items():
            lines.append(f"{source}: {url}")

        return ComposedContent(
            text="\n".join(lines).strip(),
            file_ids=devotional.telegram_file_ids or {},
            include_documents=include_documents,
        )

    async def _compose_book(
        self, name: str, chapter_number: int, include_documents: bool
    ) -> ComposedContent:
        async with self._session_factory() as session:
            chapter = await ContentRepository(session).get_book_chapter(name, chapter_number)

        if chapter is None:
            return ComposedContent(
                text=(
                    "Querido hermano/a,\n\n"
                    "Esta lectura ha llegado a su fin. "
                    "Usted ya ha recibido todos los capítulos y no hay nada más que enviar.\n\n"
                    "Esperamos mucho que haya sido de bendición espiritual.\n"
                    "¡Felicidades por terminar la lectura!\n"
                    "El equipo de Una Mirada de Fe y Esperanza"
                ),
                file_ids={},
                include_documents=False,
            )

        lines = [
            f"📖 <b>Capítulo {chapter.chapter_number}</b>",
            f"📃 <b>{chapter.chapter_title}</b>",
            "",
        ]
        for paragraph in chapter.paragraphs:
            lines.append(paragraph)
            lines.append("")
        for source, url in (chapter.urls or {}).items():
            lines.append(f"{source}: {url}")

        return ComposedContent(
            text="\n".join(lines).strip(),
            file_ids=chapter.telegram_file_ids or {},
            include_documents=include_documents,
        )

    async def _compose_study(
        self, book_name: str, day: int, include_documents: bool
    ) -> ComposedContent:
        async with self._session_factory() as session:
            study = await ContentRepository(session).get_study_day(book_name, day)

        if study is None:
            return ComposedContent(
                text=(
                    "Querido hermano/a,\n\n"
                    "Usted ya ha recibido todos los días de este estudio y no hay nada más que enviar.\n\n"
                    "Esperamos mucho que haya sido de bendición espiritual para usted.\n"
                    "¡Felicidades por terminar el estudio!\n"
                    "El equipo de Una Mirada de Fe y Esperanza"
                ),
                file_ids={},
                include_documents=False,
            )

        lines = [
            f"📅 <b>Día {study.day}</b>",
            f"📃 <b>{study.chapter_title}, párrafos {study.chapter_paragraphs}</b>",
            "",
            f"<i>📖 {study.verse}</i>",
            "",
        ]
        for paragraph in study.paragraphs:
            lines.append(paragraph)
            lines.append("")
        for source, url in (study.urls or {}).items():
            lines.append(f"{source}: {url}")

        return ComposedContent(
            text="\n".join(lines).strip(),
            file_ids=study.telegram_file_ids or {},
            include_documents=include_documents,
        )

    async def _compose_promise(self, day: int) -> ComposedContent:
        async with self._session_factory() as session:
            promise = await ContentRepository(session).get_promise(day)

        if promise is None:
            return ComposedContent(
                text=(
                    "😞 Disculpe, hubo un error al construir el mensaje. "
                    "Apreciamos que nos lo comunique para resolverlo rápido."
                ),
                file_ids={},
                include_documents=False,
            )

        bible_text = await self.compose_bible(promise.verse_bible_reference, header_ref=False)
        if bible_text is None:
            return ComposedContent(
                text=(
                    "😞 Disculpe, hubo un error al construir el mensaje. "
                    "Apreciamos que nos lo comunique para resolverlo rápido."
                ),
                file_ids={},
                include_documents=False,
            )

        return ComposedContent(
            text=(
                f"🌼 <b>La promesa del día {day}</b> 📆\n\n"
                f"📖 {bible_text}\n"
                f"{promise.verse_bible_reference} ❤️"
            ),
            file_ids={},
            include_documents=False,
        )

    async def _compose_counsel(self, day: int) -> ComposedContent:
        async with self._session_factory() as session:
            counsel = await ContentRepository(session).get_counsel(day)

        if counsel is None:
            return ComposedContent(
                text=(
                    "😞 Disculpe, hubo un error al construir el mensaje. "
                    "Apreciamos que nos lo comunique para resolverlo rápido."
                ),
                file_ids={},
                include_documents=False,
            )

        return ComposedContent(
            text=(
                f"🌼 <b>El consejo del día {day}</b> 📆\n\n"
                f"📖 {counsel.counsel}\n\n"
                f"{counsel.reference} ❤️"
            ),
            file_ids={},
            include_documents=False,
        )

    async def compose_prophetic_verse(self, *, record_stat: bool = True) -> str:
        verse_num = random.randint(1, BIBLE_VERSES_COUNT + BIBLE_WHITE_MARGIN_COUNT)
        async with self._session_factory() as session:
            if record_stat:
                await StatisticsRepository(session).increment("prophetic_queries")
                await session.commit()

            if verse_num > BIBLE_VERSES_COUNT:
                return "Versículo vacío."

            verse = await ContentRepository(session).get_bible_verse_by_global_number(verse_num)
            if verse is None:
                return "Versículo vacío."
            return f"{verse.verse}\n\n{verse.book_name} {verse.chapter_number}:{verse.verse_chapter_number}"

    async def compose_bible(
        self,
        raw_reference: str,
        *,
        header_ref: bool = True,
        record_stat: bool = False,
    ) -> str | None:
        parsed = parse_bible_reference(raw_reference)
        async with self._session_factory() as session:
            if record_stat:
                await StatisticsRepository(session).increment("bible_queries")
                await session.commit()

            if parsed is None:
                return None

            repo = ContentRepository(session)
            parts: list[str] = []

            # Case 1: whole chapter
            if len(parsed.verse_ranges) == 0:
                if header_ref:
                    parts.append(f"📖 <b>{parsed.book_name} {parsed.chapter}</b>\n")
                verses = await repo.get_bible_chapter(parsed.book_abbr, parsed.chapter)
                if verses:
                    for v in verses:
                        parts.append(f"[{v.verse_chapter_number}] <i>{v.verse}</i>")
                else:
                    parts.append("😞 El capítulo no existe.")
                return "\n".join(parts)

            # Case 2: single verse
            if len(parsed.verse_ranges) == 1 and parsed.verse_ranges[0][0] == parsed.verse_ranges[0][1]:
                v_num = parsed.verse_ranges[0][0]
                if header_ref:
                    parts.append(f"📖 <b>{parsed.book_name} {parsed.chapter}:{v_num}</b>\n")
                verse = await repo.get_bible_verse(parsed.book_abbr, parsed.chapter, v_num)
                if verse is not None:
                    parts.append(f"<i>{verse.verse}</i>")
                else:
                    parts.append("😞 El versículo no existe.")
                return "\n".join(parts)

            # Case 3: single continuous range
            if len(parsed.verse_ranges) == 1:
                start_v, end_v = parsed.verse_ranges[0]
                if header_ref:
                    parts.append(f"📖 <b>{parsed.book_name} {parsed.chapter}:{start_v}-{end_v}</b>\n")
                verses = await repo.get_bible_verse_range(
                    parsed.book_abbr, parsed.chapter, start_v, end_v
                )
                if verses:
                    for v in verses:
                        parts.append(f"[{v.verse_chapter_number}] <i>{v.verse}</i>")
                else:
                    parts.append("😞 La secuencia no existe.")
                return "\n".join(parts)

            # Case 4: discontinuous sequence(s)
            if header_ref:
                range_summary = ",".join(
                    f"{s}" if s == e else f"{s}-{e}" for s, e in parsed.verse_ranges
                )
                parts.append(f"📖 <b>{parsed.book_name} {parsed.chapter}:{range_summary}</b>\n")
            for start_v, end_v in parsed.verse_ranges:
                if start_v == end_v:
                    verse = await repo.get_bible_verse(parsed.book_abbr, parsed.chapter, start_v)
                    if verse is not None:
                        parts.append(f"[{verse.verse_chapter_number}] <i>{verse.verse}</i>")
                    else:
                        parts.append(f"😞 [{start_v}] El versículo no existe.")
                else:
                    verses = await repo.get_bible_verse_range(
                        parsed.book_abbr, parsed.chapter, start_v, end_v
                    )
                    if verses:
                        for v in verses:
                            parts.append(f"[{v.verse_chapter_number}] <i>{v.verse}</i>")
                    else:
                        parts.append(f"😞 [{start_v}-{end_v}] La secuencia no existe.")

            return "\n".join(parts)

    @staticmethod
    def material_name(subscription_title: str) -> str:
        return extract_material_name(subscription_title)

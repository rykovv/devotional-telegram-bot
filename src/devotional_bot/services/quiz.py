"""Modernized async quiz service (no global mutable buffer)."""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from string import ascii_lowercase

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devotional_bot.db.models import Quiz, Subscription
from devotional_bot.db.repositories import ContentRepository, QuizRepository, StatisticsRepository
from devotional_bot.domain.bible_parser import parse_inclusive_range
from devotional_bot.domain.catalog import (
    CHAPTER_QUIZ_TOTAL_QUESTIONS,
    DAY_QUIZ_TOTAL_QUESTIONS,
    QUIZ_INDEPENDENT_DAY,
    extract_material_name,
)


@dataclass
class ActiveQuizState:
    subscription_id: str
    book_name: str
    study_name: str
    day: int
    chapter: int
    questions_spec: str
    questions_range: list[int]
    total: int
    chapter_quiz: bool
    current_index: int = 0
    correct: int = 0
    wrong: int = 0

    @property
    def is_finished(self) -> bool:
        return self.current_index >= self.total


@dataclass(frozen=True, slots=True)
class QuizStepView:
    text: str
    option_letters: list[str]
    finished: bool = False


class QuizService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def start_subscription_quiz(
        self, subscription: Subscription
    ) -> tuple[ActiveQuizState, QuizStepView] | None:
        book_name = extract_material_name(subscription.title)
        study_day = max(1, subscription.delivered_days + 1)

        async with self._session_factory() as session:
            content_repo = ContentRepository(session)
            quiz_repo = QuizRepository(session)

            study = await content_repo.get_study_day(book_name, study_day)
            if study is None:
                return None

            days_in_chapter = await content_repo.count_study_days_in_chapter(
                book_name, study.chapter_number
            )
            most_recent = await quiz_repo.get_most_recent_quiz(subscription.id)
            chapter_quiz = most_recent is not None and days_in_chapter == most_recent.day

            if chapter_quiz:
                chapter_q_count = await quiz_repo.count_chapter_questions(
                    book_name, study.chapter_number
                )
                if chapter_q_count == 0:
                    return None
                total = min(CHAPTER_QUIZ_TOTAL_QUESTIONS, chapter_q_count)
                q_range = random.sample(range(1, chapter_q_count + 1), total)
            else:
                day_questions = parse_inclusive_range(study.questions)
                if not day_questions:
                    return None
                total = min(DAY_QUIZ_TOTAL_QUESTIONS, len(day_questions))
                q_range = random.sample(day_questions, total)

            state = ActiveQuizState(
                subscription_id=str(subscription.id),
                book_name=book_name,
                study_name=study.study_name,
                day=study_day,
                chapter=study.chapter_number,
                questions_spec=study.questions,
                questions_range=q_range,
                total=total,
                chapter_quiz=chapter_quiz,
            )
            step = await self._render_current_question(
                quiz_repo,
                state,
                prefix=(
                    f"📝 <b>Cuestionario del capítulo {study.chapter_number}</b>\n"
                    if chapter_quiz
                    else f"📝 <b>Cuestionario del día {study_day}</b>\n"
                )
                + "🏁 ¡Empecemos! 🏁\n\n",
            )
            if step is None:
                return None
            return state, step

    async def start_independent_quiz(
        self,
        subscription: Subscription,
        *,
        specifier: str,
        number: int,
    ) -> tuple[ActiveQuizState, QuizStepView] | None:
        if number <= 0:
            return None
        book_name = extract_material_name(subscription.title)
        chapter_quiz = specifier.lower() in {"capítulo", "capitulo"}

        async with self._session_factory() as session:
            content_repo = ContentRepository(session)
            quiz_repo = QuizRepository(session)

            if chapter_quiz:
                study = await content_repo.get_first_study_for_book(book_name)
                chapter_q_count = await quiz_repo.count_chapter_questions(book_name, number)
                if chapter_q_count == 0:
                    return None
                total = min(CHAPTER_QUIZ_TOTAL_QUESTIONS, chapter_q_count)
                q_range = random.sample(range(1, chapter_q_count + 1), total)
                study_name = study.study_name if study else book_name
                questions_spec = study.questions if study else ""
                chapter_num = number
            else:
                study = await content_repo.get_study_day(book_name, number)
                if study is None:
                    return None
                day_questions = parse_inclusive_range(study.questions)
                if not day_questions:
                    return None
                total = min(DAY_QUIZ_TOTAL_QUESTIONS, len(day_questions))
                q_range = random.sample(day_questions, total)
                study_name = study.study_name
                questions_spec = study.questions
                chapter_num = study.chapter_number

            state = ActiveQuizState(
                subscription_id=str(subscription.id),
                book_name=book_name,
                study_name=study_name,
                day=QUIZ_INDEPENDENT_DAY,
                chapter=chapter_num,
                questions_spec=questions_spec,
                questions_range=q_range,
                total=total,
                chapter_quiz=chapter_quiz,
            )
            header = (
                f"📝 <b>Cuestionario del capítulo {number}</b>\n"
                if chapter_quiz
                else f"📝 <b>Cuestionario del día {number}</b>\n"
            )
            step = await self._render_current_question(
                quiz_repo, state, prefix=header + "🏁 ¡Empecemos! 🏁\n\n"
            )
            if step is None:
                return None
            return state, step

    async def submit_answer(
        self, state: ActiveQuizState, answer_letter: str
    ) -> QuizStepView:
        async with self._session_factory() as session:
            quiz_repo = QuizRepository(session)
            content_repo = ContentRepository(session)

            answered_idx = state.current_index - 1
            feedback = ""
            if 0 <= answered_idx < len(state.questions_range):
                prev_q = await quiz_repo.get_question(
                    state.book_name, state.chapter, state.questions_range[answered_idx]
                )
                if prev_q is not None:
                    if answer_letter.strip().lower() == prev_q.correct_option.strip().lower():
                        state.correct += 1
                        feedback += "✅ <b>Correcto</b>\n\n"
                    else:
                        state.wrong += 1
                        feedback += (
                            f"❌ <b>Incorrecto</b> (respuesta correcta: <b>{prev_q.correct_option}</b>)\n\n"
                        )
                    if prev_q.reference:
                        feedback += f"📖 {prev_q.reference}\n\n"

            if not state.is_finished:
                next_step = await self._render_current_question(quiz_repo, state, prefix=feedback)
                if next_step is not None:
                    return next_step

            # Quiz finished — persist score & generate report
            knowledge = (state.correct / state.total * 100.0) if state.total > 0 else 0.0
            sub_uuid = uuid.UUID(state.subscription_id)
            quiz_row = Quiz(
                subscription_id=sub_uuid,
                book_name=state.book_name,
                study_name=state.study_name,
                day=state.day,
                chapter=state.chapter,
                questions=state.questions_spec,
                correct=state.correct,
                wrong=state.wrong,
                total=state.total,
                knowledge=knowledge,
                chapter_quiz=state.chapter_quiz,
                completed_at=datetime.now(UTC),
            )
            quiz_repo.add_quiz(quiz_row)
            await StatisticsRepository(session).increment("quizzes")
            await session.commit()

            avg_knowledge = await quiz_repo.get_average_knowledge(sub_uuid)
            days_in_chapter = await content_repo.count_study_days_in_chapter(
                state.book_name, state.chapter
            )
            is_last_day_of_chapter = (
                not state.chapter_quiz and state.day != QUIZ_INDEPENDENT_DAY and state.day == days_in_chapter
            )

            if state.chapter_quiz:
                done_line = f"🙌 Cuestionario general del capítulo {state.chapter} completado 🙌\n\n"
            elif state.day == QUIZ_INDEPENDENT_DAY:
                done_line = "🙌 Cuestionario completado con éxito 🙌\n\n"
            else:
                done_line = f"🙌 Cuestionario del día {state.day} completado con éxito 🙌\n\n"

            report = (
                f"{feedback}"
                f"{done_line}"
                "🎌 <b>Informe</b> 🎌\n"
                f"✅ Respuestas correctas: {state.correct} de {state.total}\n"
                f"💯 Calificación: {round(knowledge)} de 100\n"
                f"📈 Conocimiento medio del libro: {round(avg_knowledge)} de 100."
            )
            if is_last_day_of_chapter:
                report += (
                    f"\n\nEste fue el último cuestionario del capítulo {state.chapter}. "
                    "Ahora está listo/a para el cuestionario del capítulo entero. "
                    "¡Marque 👉 /cuestionario 👈 para empezar!"
                )
            else:
                report += "\n\nSi quiere repetir la prueba con más preguntas, marque 👉 /cuestionario 👈 de nuevo."

            return QuizStepView(text=report, option_letters=[], finished=True)

    async def _render_current_question(
        self,
        quiz_repo: QuizRepository,
        state: ActiveQuizState,
        *,
        prefix: str = "",
    ) -> QuizStepView | None:
        if state.current_index >= len(state.questions_range):
            return None
        q_num = state.questions_range[state.current_index]
        question = await quiz_repo.get_question(state.book_name, state.chapter, q_num)
        if question is None:
            return None

        option_letters: list[str] = []
        options_lines: list[str] = []
        for idx, opt in enumerate(question.options):
            letter = ascii_lowercase[idx]
            option_letters.append(letter)
            options_lines.append(f"<b>{letter}.</b> {opt}")

        q_text = (
            f"{prefix}"
            f"Pregunta {state.current_index + 1} de {state.total}\n\n"
            f"💭 {question.question} 💭\n\n"
            + "\n".join(options_lines)
        )
        state.current_index += 1
        return QuizStepView(text=q_text, option_letters=option_letters, finished=False)

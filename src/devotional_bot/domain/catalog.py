"""Material catalog and domain constants."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class MaterialKind(StrEnum):
    DEVOTIONAL = "Devotional"
    BOOK = "Book"
    STUDY = "Study"
    PROMISE = "Promise"
    COUNSEL = "Counsel"


@dataclass(frozen=True, slots=True)
class MaterialSpec:
    slug: str
    title: str
    content_name: str
    kind: MaterialKind
    unit_singular_es: str
    image_filename: str | None = None
    acronym: str | None = None
    enabled_by_default: bool = True
    include_documents: bool = True


CATALOG: tuple[MaterialSpec, ...] = (
    MaterialSpec(
        slug="maranata",
        title="Devocional: ¡Maranata: El Señor Viene!",
        content_name="¡Maranata: El Señor Viene!",
        kind=MaterialKind.DEVOTIONAL,
        unit_singular_es="devocional",
        image_filename="es_MAR.jpg",
        include_documents=False,
    ),
    MaterialSpec(
        slug="afc",
        title="Devocional: A Fin de Conocerle",
        content_name="A Fin de Conocerle",
        kind=MaterialKind.DEVOTIONAL,
        unit_singular_es="devocional",
        image_filename="es_AFC.jpg",
        include_documents=False,
    ),
    MaterialSpec(
        slug="cs_book",
        title="Libro: El Conflicto de los Siglos",
        content_name="El Conflicto de los Siglos",
        kind=MaterialKind.BOOK,
        unit_singular_es="capítulo",
        image_filename="es_CS.jpg",
        include_documents=True,
    ),
    MaterialSpec(
        slug="promises_365",
        title="Promesas: 365 Promesas para Cada Día",
        content_name="365 Promesas para Cada Día",
        kind=MaterialKind.PROMISE,
        unit_singular_es="promesa",
        image_filename="es_365_promises.jpg",
        include_documents=True,
    ),
    MaterialSpec(
        slug="counsels_365",
        title="Consejos: 365 Consejos para Cada Día",
        content_name="365 Consejos para Cada Día",
        kind=MaterialKind.COUNSEL,
        unit_singular_es="consejo",
        image_filename=None,
        include_documents=True,
    ),
    MaterialSpec(
        slug="cs_study",
        title="Estudio: El Conflicto de los Siglos",
        content_name="El Conflicto de los Siglos",
        kind=MaterialKind.STUDY,
        unit_singular_es="estudio",
        image_filename="es_CS.jpg",
        acronym="CS",
        enabled_by_default=False,
        include_documents=True,
    ),
)

CATALOG_BY_TITLE: dict[str, MaterialSpec] = {m.title: m for m in CATALOG}
CATALOG_BY_SLUG: dict[str, MaterialSpec] = {m.slug: m for m in CATALOG}
STUDY_BY_ACRONYM: dict[str, MaterialSpec] = {
    m.acronym: m for m in CATALOG if m.acronym is not None and m.kind == MaterialKind.STUDY
}


def available_materials(*, include_studies: bool = False) -> list[MaterialSpec]:
    return [m for m in CATALOG if m.enabled_by_default or (include_studies and m.kind == MaterialKind.STUDY)]


def get_material_by_title(title: str) -> MaterialSpec | None:
    return CATALOG_BY_TITLE.get(title)


def get_material_by_slug(slug: str) -> MaterialSpec | None:
    return CATALOG_BY_SLUG.get(slug)


def extract_material_name(subscription_title: str) -> str:
    spec = CATALOG_BY_TITLE.get(subscription_title)
    if spec is not None:
        return spec.content_name
    parts = subscription_title.split(":", 1)
    return parts[0] if len(parts) < 2 else parts[1].strip()


# Quiz constants
CHAPTER_QUIZ_TOTAL_QUESTIONS = 10
DAY_QUIZ_TOTAL_QUESTIONS = 5
QUIZ_INDEPENDENT_DAY = 999
QUIZ_SPECIFIERS = frozenset({"dia", "día", "capitulo", "capítulo"})

# Bible constants
BIBLE_VERSES_COUNT = 31102
BIBLE_WHITE_MARGIN_COUNT = 3000

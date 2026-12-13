"""Tag-safe Telegram HTML message chunker and text formatters."""

from __future__ import annotations

import html
import re

TELEGRAM_MAX_MESSAGE_LENGTH = 4096
_TAG_RE = re.compile(r"<(/?)(b|i|u|s|code|pre|a|blockquote)(?:\s[^>]*)?>", re.IGNORECASE)


def escape_html(text: str) -> str:
    return html.escape(text, quote=False)


def format_admin_broadcast(raw_msg: str) -> str:
    """Format admin broadcast shorthand ('#' -> newline, ' - ' -> bullet newline)."""
    formatted = raw_msg.replace("#", "\n")
    formatted = formatted.replace(" - ", "\n - ")
    return formatted


def split_html_message(text: str, max_length: int = TELEGRAM_MAX_MESSAGE_LENGTH) -> list[str]:
    """Split a Telegram HTML message into chunks <= `max_length` without breaking HTML tags.

    Prefers splitting on paragraph (`\\n\\n`), line (`\\n`), or space boundaries.
    Any open inline tags (<b>, <i>, <u>, <s>, <code>, <pre>, <blockquote>) are cleanly
    closed at the end of a chunk and reopened at the start of the next chunk.
    """
    if len(text) <= max_length:
        return [text]

    chunks: list[str] = []
    remaining = text
    open_tags: list[tuple[str, str]] = []  # (tag_name, full_opening_tag)

    while remaining:
        prefix = "".join(opening for _, opening in open_tags)
        # Reserve room for closing tags at the end of the chunk
        closing_reserve = sum(len(name) + 3 for name, _ in open_tags) + 32
        budget = max_length - len(prefix) - closing_reserve
        if budget <= 0:
            raise ValueError(f"max_length={max_length} is too small for nested HTML tags")

        if len(prefix) + len(remaining) <= max_length:
            chunks.append(prefix + remaining)
            break

        cut = _find_safe_cut_index(remaining, budget)
        piece = remaining[:cut]
        remaining = remaining[cut:].lstrip("\n")

        # Update tag stack across `piece`
        piece_tags = list(open_tags)
        for match in _TAG_RE.finditer(piece):
            is_closing = bool(match.group(1))
            tag_name = match.group(2).lower()
            if not is_closing:
                piece_tags.append((tag_name, match.group(0)))
            else:
                for idx in range(len(piece_tags) - 1, -1, -1):
                    if piece_tags[idx][0] == tag_name:
                        piece_tags.pop(idx)
                        break

        suffix = "".join(f"</{name}>" for name, _ in reversed(piece_tags))
        chunks.append(prefix + piece + suffix)
        open_tags = piece_tags

    return chunks


def _find_safe_cut_index(text: str, budget: int) -> int:
    """Find a cut index <= budget that never splits inside an HTML `<...>` tag."""
    if len(text) <= budget:
        return len(text)

    candidate = text[:budget]

    # Try clean boundaries in priority order
    for sep in ("\n\n", "\n", " "):
        pos = candidate.rfind(sep)
        if pos > budget // 3:
            cut = pos + len(sep)
            if not _is_inside_tag(text, cut):
                return cut

    # Fallback: hard cut, backing up out of any partial `<...` tag
    cut = budget
    last_lt = text.rfind("<", 0, cut)
    last_gt = text.rfind(">", 0, cut)
    if last_lt > last_gt:
        cut = last_lt if last_lt > 0 else cut
    return cut


def _is_inside_tag(text: str, index: int) -> bool:
    last_lt = text.rfind("<", 0, index)
    last_gt = text.rfind(">", 0, index)
    return last_lt > last_gt

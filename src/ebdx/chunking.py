"""Deterministic character-based passage chunking for EPUB sections."""

from collections.abc import Iterable
from typing import NamedTuple

from ebdx.extractor import EpubSection

DEFAULT_CHUNK_SIZE_CHARS = 1200
DEFAULT_OVERLAP_CHARS = 120
CHUNKER_VERSION = 1


class Passage(NamedTuple):
    """One searchable passage and its source context."""

    position: int
    source: str
    chapter_title: str
    text: str


def _normalize(text: str) -> str:
    """Normalize whitespace while retaining paragraph boundaries."""
    paragraphs = [" ".join(part.split()) for part in text.splitlines()]
    return "\n\n".join(part for part in paragraphs if part)


def _window_end(text: str, start: int, maximum: int) -> int:
    """Choose a paragraph or word boundary within the next character window."""
    end = min(start + maximum, len(text))
    if end == len(text):
        return end

    paragraph = text.rfind("\n\n", start + maximum // 2, end)
    if paragraph > start:
        return paragraph

    word = text.rfind(" ", start + 1, end)
    return word if word > start else end


def _next_start(text: str, end: int, overlap: int) -> int:
    """Return a word-aligned next start with approximately ``overlap`` chars."""
    if overlap == 0:
        return end
    desired = max(0, end - overlap)
    if desired == 0 or text[desired].isspace():
        start = desired
    else:
        boundary = max(text.rfind(" ", 0, desired), text.rfind("\n", 0, desired))
        start = boundary + 1 if boundary >= 0 else end
    while start < len(text) and text[start].isspace():
        start += 1
    return start


def _chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Split text into bounded chunks with word-aligned overlap."""
    text = _normalize(text)
    chunks = []
    start = 0
    while start < len(text):
        end = _window_end(text, start, size)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        next_start = _next_start(text, end, overlap)
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks


def chunk_sections(
    sections: Iterable[EpubSection],
    *,
    chunk_size_chars: int = DEFAULT_CHUNK_SIZE_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[Passage]:
    """Return ordered passages for extracted sections.

    A chunk ends at a paragraph boundary where one occurs after the first half
    of its character budget; otherwise it ends at a word boundary. The next
    chunk begins with the requested overlap, aligned to a word boundary.
    """
    if chunk_size_chars <= 0:
        raise ValueError("chunk_size_chars must be greater than zero")
    if overlap_chars < 0 or overlap_chars >= chunk_size_chars:
        raise ValueError("overlap_chars must be non-negative and smaller than chunk_size_chars")

    passages = []
    for section in sections:
        for text in _chunk_text(section.text, chunk_size_chars, overlap_chars):
            passages.append(
                Passage(
                    position=len(passages),
                    source=section.source,
                    chapter_title=section.title,
                    text=text,
                )
            )
    return passages

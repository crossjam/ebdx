"""
EPUB metadata extraction module for ebdx.

Extracts metadata from .epub files using ebooklib.
"""

import math
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from ebooklib.epub import EpubBook


def _text(value: object) -> str:
    """Return a metadata value as a string.

    An empty element such as ``<dc:subject/>`` reaches us as ``None``, so
    every value read out of the OPF goes through here before it is stored
    or joined.
    """
    return "" if value is None else str(value)


def _read_package(epub_path: Path) -> "EpubBook":
    """Read an EPUB's package metadata without loading the book's contents.

    ``epub.read_epub`` decompresses every chapter, image and font on the way to
    the few fields wanted here, which is nearly all of its cost on a large
    book. The manifest step is what loads them, and the spine and guide only
    describe them, so those three are switched off and ebooklib's own container
    and metadata parsing does the rest. Should a later ebooklib rename them,
    the full read comes back: slower, but still correct.
    """
    from ebooklib import epub

    reader = epub.EpubReader(str(epub_path))
    for step in ("_load_manifest", "_load_spine", "_load_guide"):
        setattr(reader, step, lambda: None)
    return reader.load()


def extract_metadata(epub_path: Path) -> dict | None:
    """Extract metadata from an EPUB file.

    Only the container and package documents are read, so a book whose chapters
    or images are damaged still yields its metadata.

    Args:
        epub_path: Path to the .epub file.

    Returns:
        A dictionary with book metadata, or None if extraction fails.
    """
    try:
        book = _read_package(epub_path)

        # Extract core metadata
        title = _text(book.title)
        creators = book.get_metadata("DC", "creator")
        author = _text(creators[0][0]) if creators else ""

        series = ""
        series_index = None
        series_meta = book.get_metadata("OPF", "series")
        if series_meta:
            series = _text(series_meta[0][0])
        series_num_meta = book.get_metadata("OPF", "series_index")
        if series_num_meta:
            with suppress(ValueError, TypeError):
                parsed = float(series_num_meta[0][0])
                if math.isfinite(parsed):
                    series_index = parsed

        publisher_meta = book.get_metadata("DC", "publisher")
        publisher = _text(publisher_meta[0][0]) if publisher_meta else ""

        date_meta = book.get_metadata("DC", "date")
        published = _text(date_meta[0][0]) if date_meta else ""

        isbn = ""
        for value, attrs in book.get_metadata("DC", "identifier"):
            # attrs is a dict (e.g. {"scheme": "ISBN"} or a namespaced key);
            # match an ISBN scheme or a urn:isbn: value without assuming shape.
            haystack = f"{_text(value)} {' '.join(str(v) for v in attrs.values())}".lower()
            if "isbn" in haystack:
                isbn = _text(value)
                break

        language_meta = book.get_metadata("DC", "language")
        language = _text(language_meta[0][0]) if language_meta else ""

        tags = []
        for subject in book.get_metadata("DC", "subject"):
            # An empty <dc:subject/> carries no text; drop it rather than
            # recording a blank tag.
            tag = _text(subject[0]).strip()
            if tag:
                tags.append(tag)

        metadata = {
            "title": title,
            "author": author,
            "series": series,
            "series_index": series_index,
            "publisher": publisher,
            "published": published,
            "isbn": isbn,
            "language": language,
            "tags": ", ".join(tags),
        }

        logger.debug(f"Extracted metadata from {epub_path.name}: {metadata['title']}")
        return metadata

    except Exception as e:
        # Callers recover from this by counting the file as failed and moving
        # on, so it is a warning rather than an error -- which is what lets
        # --quiet stay silent for an unreadable file.
        logger.warning(f"Failed to extract metadata from {epub_path}: {e}")
        return None

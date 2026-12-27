"""
EPUB metadata extraction module for ebdx.

Extracts metadata from .epub files using ebooklib.
"""

import html
import math
import re
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from ebooklib.epub import EpubBook


# The version of the metadata read from each book. Raise it whenever extraction
# gains or changes a field: the next index run then reads every book again,
# including those whose files have not changed.
METADATA_VERSION = 1

_OPF_ROLE = "{http://www.idpf.org/2007/opf}role"

# Markup is recognised by name because descriptions of programming books hold
# code such as ``std::vector<int>``, which an HTML parser would take for a tag.
_BLOCK_TAGS = (
    *("address", "article", "aside", "blockquote", "body", "br", "center", "dd", "div"),
    *("dl", "dt", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "html", "li"),
    *("ol", "p", "pre", "section", "table", "tbody", "td", "th", "thead", "tr", "ul"),
)
_INLINE_TAGS = (
    *("a", "b", "big", "cite", "code", "em", "font", "i", "img", "s", "small", "span"),
    *("strong", "sub", "sup", "tt", "u"),
)
_HTML_TAG = re.compile(rf"</?(?:{'|'.join(_BLOCK_TAGS + _INLINE_TAGS)})(?:\s[^<>]*)?/?>", re.I)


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


def _authors(book: "EpubBook") -> list[tuple[str, str]]:
    """Return every creator as a ``(name, role)`` pair, in document order.

    EPUB 2 gives the role as an attribute, often a blank one, and EPUB 3 in a
    separate element that refers to the creator by id. A creator that names
    several people is kept whole: no rule splits them without breaking names
    such as "Neff, Gina".
    """
    refined_roles: dict[str, str] = {}
    for value, attrs in book.get_metadata("OPF", "meta"):
        if attrs.get("property") == "role":
            refined_roles.setdefault(_text(attrs.get("refines")), _text(value).strip())

    authors = []
    for value, attrs in book.get_metadata("DC", "creator"):
        name = " ".join(_text(value).split())
        role = _text(attrs.get(_OPF_ROLE)).strip()
        if not role and attrs.get("id"):
            role = refined_roles.get(f"#{attrs['id']}", "")
        if name and (name, role) not in authors:
            authors.append((name, role))
    return authors


def _plain_text(value: str) -> str:
    """Return text without HTML markup, entities, or extra whitespace.

    Two passes, because some books escape their markup twice: the first then
    only uncovers the tags that the second removes.
    """
    for _ in range(2):
        value = _strip_tags(value) if _HTML_TAG.search(value) else html.unescape(value)
    return " ".join(value.split())


def _strip_tags(value: str) -> str:
    """Remove HTML tags, keeping words apart where a block or line ended."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(value, "html.parser")
    for tag in soup.find_all(_BLOCK_TAGS):
        tag.insert_before(" ")
        tag.insert_after(" ")
    return soup.get_text()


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
        authors = _authors(book)

        descriptions = (
            _plain_text(_text(value)) for value, _ in book.get_metadata("DC", "description")
        )
        description = next(filter(None, descriptions), "")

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
            # A name appears once in the text, however many roles it has.
            "author": ", ".join(dict.fromkeys(name for name, _ in authors)),
            "authors": authors,
            "series": series,
            "series_index": series_index,
            "publisher": publisher,
            "published": published,
            "isbn": isbn,
            "language": language,
            "tags": ", ".join(tags),
            "description": description,
        }

        logger.debug(f"Extracted metadata from {epub_path.name}: {metadata['title']}")
        return metadata

    except Exception as e:
        # Callers recover from this by counting the file as failed and moving
        # on, so it is a warning rather than an error -- which is what lets
        # --quiet stay silent for an unreadable file.
        logger.warning(f"Failed to extract metadata from {epub_path}: {e}")
        return None

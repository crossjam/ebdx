"""Passage-level text, semantic, and reciprocal-rank hybrid search."""

import json
from collections import defaultdict

from ebdx.db import count_search_books, resolve_query, search_books
from ebdx.embedding import semantic_passages
from ebdx.profiles import active_profile


def search_passages(db, query: str, *, mode: str = "hybrid", limit: int = 20, fts: bool = False):
    """Search passages and metadata, returning one record per passage hit."""
    # --fts/--raw historically means an expression against the metadata index,
    # whose columns include title, author, and series. Passage FTS has different
    # columns and must not receive those expressions.
    if fts:
        mode = "metadata"
    if mode not in {"hybrid", "text", "semantic", "metadata"}:
        raise ValueError(f"unknown search mode: {mode}")
    tables = set(db.table_names())
    has_passages = {"passages", "passages_fts"}.issubset(tables)
    if not has_passages:
        if mode == "semantic":
            raise RuntimeError(
                "This database has no passage index. Run index before semantic search."
            )
        if mode in {"hybrid", "metadata"}:
            return _metadata_records(search_books(db, query, limit=limit, fts=fts))
        return []

    ranked: dict[int, dict] = {}
    signals: dict[int, list[tuple[str, int]]] = defaultdict(list)
    candidate_limit = limit or 1_000_000

    def add_passages(ids, signal):
        for rank, passage_id in enumerate(ids, 1):
            signals[passage_id].append((signal, rank))
            ranked.setdefault(passage_id, {})

    if mode in {"hybrid", "text"}:
        expression = resolve_query(query, fts=fts)
        if expression:
            rows = db.execute(
                "SELECT p.id FROM passages_fts JOIN passages p ON p.id=passages_fts.rowid "
                "WHERE passages_fts MATCH ? ORDER BY rank LIMIT ?",
                (expression, candidate_limit),
            ).fetchall()
            add_passages([row[0] for row in rows], "text")

    profile = None
    semantic_error = None
    if mode in {"hybrid", "semantic"}:
        if "embedding_profile" not in tables or "passage_embeddings" not in tables:
            semantic_error = "No active embedding profile. Run index --profile NAME, then embed."
        else:
            try:
                profile = active_profile(db)
            except ValueError as error:
                semantic_error = str(error)
        if profile is None and semantic_error is None:
            semantic_error = "No active embedding profile. Run index --profile NAME, then embed."
        if profile is not None:
            try:
                semantic = semantic_passages(db, profile, query, candidate_limit)
                add_passages([passage_id for passage_id, _ in semantic], "semantic")
            except Exception as error:
                semantic_error = str(error)
    if mode == "semantic" and semantic_error:
        raise RuntimeError(semantic_error)

    records = {}
    for passage_id in ranked:
        marked = "missing_since" in db["book_files"].columns_dict
        missing_expr = "missing_since IS NOT NULL" if marked else "0"
        file_missing_expr = "f.missing_since IS NOT NULL" if marked else "0"
        row = db.execute(
            "SELECT p.id, p.book_id, p.chapter_title, p.source, p.text, b.title, b.author, "
            f"b.description, b.series, b.series_index, f.path, {file_missing_expr}, "
            f"(SELECT json_group_array(json_array(path, {missing_expr})) "
            "FROM book_files WHERE book_id=b.id) "
            "FROM passages p JOIN books b ON b.id=p.book_id "
            f"JOIN book_files f ON f.book_id=b.id AND NOT ({file_missing_expr}) "
            "WHERE p.id=? ORDER BY f.path LIMIT 1",
            (passage_id,),
        ).fetchone()
        if not row:
            continue
        paths = sorted(json.loads(row[12] or "[]"))
        present_paths = [path for path, is_missing in paths if not is_missing]
        missing_paths = [path for path, is_missing in paths if is_missing]
        rank_score = sum(1 / (60 + rank) for _, rank in signals[passage_id])
        match_type = "+".join(
            signal
            for signal in ("text", "semantic")
            if signal in {s for s, _ in signals[passage_id]}
        )
        records[passage_id] = {
            "id": row[1],
            "passage_id": row[0],
            "title": row[5],
            "author": row[6],
            "description": row[7],
            "series": row[8],
            "series_index": row[9],
            "path": row[10],
            "paths": [path for path, _ in paths],
            "missing": not present_paths,
            "missing_paths": missing_paths,
            "chapter_title": row[2],
            "source": row[3],
            "excerpt": row[4],
            "score": rank_score,
            "match_type": match_type,
        }

    if mode in {"hybrid", "metadata"}:
        metadata = search_books(db, query, limit=candidate_limit, fts=fts)
        for book_rank, book in enumerate(metadata, 1):
            same_book = [record for record in records.values() if record["id"] == book["id"]]
            if same_book:
                for record in same_book:
                    record["score"] += 1 / (60 + book_rank)
                    if "metadata" not in record["match_type"].split("+"):
                        record["match_type"] += "+metadata"
                continue
            records[-book["id"]] = _metadata_record(book, book_rank)

    results = sorted(records.values(), key=lambda item: item["score"], reverse=True)
    return results[:limit] if limit else results


def _metadata_record(book: dict, rank: int) -> dict:
    """Add passage-search fields to one metadata-only result."""
    return {
        **book,
        "passage_id": None,
        "chapter_title": "",
        "source": "",
        "excerpt": "",
        "score": 1 / (60 + rank),
        "match_type": "metadata",
    }


def _metadata_records(books: list[dict]) -> list[dict]:
    return [_metadata_record(book, rank) for rank, book in enumerate(books, 1)]


def count_passage_results(db, query: str, *, mode: str = "hybrid", fts: bool = False) -> int:
    """Return the number of unique passage and metadata records that can match."""
    if fts:
        mode = "metadata"
    if mode == "metadata":
        return count_search_books(db, query, fts=fts)
    tables = set(db.table_names())
    has_passages = {"passages", "passages_fts"}.issubset(tables)
    if not has_passages:
        if mode == "semantic":
            raise RuntimeError(
                "This database has no passage index. Run index before semantic search."
            )
        return count_search_books(db, query, fts=fts) if mode == "hybrid" else 0

    expression = resolve_query(query, fts=fts)
    passage_ids: set[int] = set()
    present_file_clause = (
        " AND f.missing_since IS NULL"
        if "missing_since" in db["book_files"].columns_dict
        else ""
    )
    has_present_file = (
        "EXISTS (SELECT 1 FROM book_files f WHERE f.book_id=p.book_id"
        f"{present_file_clause})"
    )
    if expression and mode in {"text", "hybrid"}:
        passage_ids.update(
            row[0]
            for row in db.execute(
                "SELECT p.id FROM passages_fts JOIN passages p ON p.id=passages_fts.rowid "
                f"WHERE passages_fts MATCH ? AND {has_present_file}",
                (expression,),
            ).fetchall()
        )

    profile = None
    if mode in {"hybrid", "semantic"}:
        if {"embedding_profile", "passage_embeddings"}.issubset(tables):
            try:
                profile = active_profile(db)
            except ValueError:
                profile = None
        if profile is not None:
            passage_ids.update(
                row[0]
                for row in db.execute(
                    "SELECT DISTINCT e.passage_id FROM passage_embeddings e "
                    "JOIN passages p ON p.id=e.passage_id WHERE e.status='complete' "
                    f"AND e.profile_fingerprint=? AND {has_present_file}",
                    (profile.fingerprint,),
                ).fetchall()
            )
        elif mode == "semantic":
            raise RuntimeError("No active embedding profile. Run index --profile NAME, then embed.")

    passage_book_ids = set()
    if passage_ids:
        placeholders = ",".join("?" for _ in passage_ids)
        passage_book_ids = {
            row[0]
            for row in db.execute(
                f"SELECT DISTINCT book_id FROM passages WHERE id IN ({placeholders})",
                tuple(passage_ids),
            ).fetchall()
        }
    metadata = search_books(db, query, limit=0, fts=fts) if mode == "hybrid" else []
    metadata_ids = {book["id"] for book in metadata}
    return len(passage_ids) + len(metadata_ids - passage_book_ids)

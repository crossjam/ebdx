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

    profile = active_profile(db)
    semantic_error = None
    if mode in {"hybrid", "semantic"}:
        if profile is None:
            semantic_error = "No active embedding profile. Run index --profile NAME, then embed."
        else:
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
            f"b.series, b.series_index, f.path, {file_missing_expr}, "
            f"(SELECT json_group_array(json_array(path, {missing_expr})) "
            "FROM book_files WHERE book_id=b.id) "
            "FROM passages p JOIN books b ON b.id=p.book_id "
            f"JOIN book_files f ON f.book_id=b.id AND NOT ({file_missing_expr}) "
            "WHERE p.id=? ORDER BY f.path LIMIT 1",
            (passage_id,),
        ).fetchone()
        if not row:
            continue
        paths = sorted(json.loads(row[11] or "[]"))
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
            "series": row[7],
            "series_index": row[8],
            "path": row[9],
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
            book["passage_id"] = None
            book["chapter_title"] = ""
            book["source"] = ""
            book["excerpt"] = ""
            book["score"] = 1 / (60 + book_rank)
            book["match_type"] = "metadata"
            records[-book["id"]] = book

    results = sorted(records.values(), key=lambda item: item["score"], reverse=True)
    return results[:limit] if limit else results


def count_passage_results(db, query: str, *, mode: str = "hybrid", fts: bool = False) -> int:
    """Return a conservative count for structured-result pagination notices."""
    if fts:
        mode = "metadata"
    if mode == "metadata":
        return count_search_books(db, query, fts=fts)
    expression = resolve_query(query, fts=fts)
    passage_count = (
        db.execute(
            "SELECT count(*) FROM passages_fts WHERE passages_fts MATCH ?", (expression,)
        ).fetchone()[0]
        if expression and mode in {"text", "hybrid"}
        else 0
    )
    semantic_count = 0
    if mode in {"hybrid", "semantic"}:
        semantic_count = db.execute(
            "SELECT count(*) FROM passage_embeddings e JOIN embedding_profile p "
            "ON p.id=1 AND p.fingerprint=e.profile_fingerprint WHERE e.status='complete'"
        ).fetchone()[0]
    metadata = search_books(db, query, limit=0, fts=fts) if mode == "hybrid" else []
    overlap = 0
    if metadata and passage_count:
        expression = resolve_query(query, fts=fts)
        metadata_ids = {book["id"] for book in metadata}
        passage_book_ids = {
            row[0]
            for row in db.execute(
                "SELECT DISTINCT p.book_id FROM passages_fts "
                "JOIN passages p ON p.id=passages_fts.rowid "
                "WHERE passages_fts MATCH ?",
                (expression,),
            ).fetchall()
        }
        overlap = len(metadata_ids & passage_book_ids)
    return passage_count + semantic_count + len(metadata) - overlap

"""Passage-level text, semantic, and reciprocal-rank hybrid search."""

from collections import defaultdict

from ebdx.db import count_search_books, resolve_query, search_books
from ebdx.embedding import semantic_passages
from ebdx.profiles import active_profile


def search_passages(db, query: str, *, mode: str = "hybrid", limit: int = 20, fts: bool = False):
    """Search passages and metadata, returning one record per passage hit."""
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
        row = db.execute(
            "SELECT p.id, p.book_id, p.chapter_title, p.source, p.text, b.title, b.author, "
            "b.series, b.series_index, f.path FROM passages p JOIN books b ON b.id=p.book_id "
            "JOIN book_files f ON f.book_id=b.id AND f.missing_since IS NULL "
            "WHERE p.id=? ORDER BY f.path LIMIT 1",
            (passage_id,),
        ).fetchone()
        if not row:
            continue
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
            book["excerpt"] = book.get("description", "")
            book["score"] = 1 / (60 + book_rank)
            book["match_type"] = "metadata"
            records[-book["id"]] = book

    results = sorted(records.values(), key=lambda item: item["score"], reverse=True)
    return results[:limit] if limit else results


def count_passage_results(db, query: str, *, mode: str = "hybrid", fts: bool = False) -> int:
    """Return a conservative count for structured-result pagination notices."""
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
    metadata_count = count_search_books(db, query, fts=fts) if mode == "hybrid" else 0
    return passage_count + semantic_count + metadata_count

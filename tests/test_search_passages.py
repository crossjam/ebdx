"""Behavioral coverage for passage and hybrid search compatibility."""

from __future__ import annotations

import json
from dataclasses import asdict

from click.testing import CliRunner

from ebdx.cli import cli
from ebdx.db import get_database
from ebdx.profiles import EmbeddingProfile
from ebdx.scanner import scan_and_index
from ebdx.search import count_passage_results, search_passages


def _indexed_book(tmp_path, make_epub, *, description=""):
    library = tmp_path / "library"
    path = make_epub(
        "library/dune.epub", title="Dune", author="Frank Herbert", description=description
    )
    db = get_database(str(tmp_path / "library.db"))
    scan_and_index(library, db)
    return db, path


def test_hybrid_search_merges_metadata_with_matching_passage(tmp_path, make_epub):
    db, _ = _indexed_book(tmp_path, make_epub, description="A novel about Arrakis.")

    results = search_passages(db, "Dune", limit=0)

    assert len(results) == 1
    assert results[0]["passage_id"] is not None
    assert results[0]["description"] == "A novel about Arrakis."
    assert count_passage_results(db, "Dune") == 1


def test_passage_hit_lists_present_and_missing_copies(tmp_path, make_epub):
    db, path = _indexed_book(tmp_path, make_epub)
    book_id = db.execute("SELECT book_id FROM book_files WHERE path=?", (str(path),)).fetchone()[0]
    missing_path = str(path.with_name("missing-copy.epub"))
    db.execute(
        "INSERT INTO book_files(path, book_id, missing_since) VALUES (?, ?, 'now')",
        (missing_path, book_id),
    )

    (result,) = search_passages(db, "Dune", mode="text", limit=0)

    assert result["paths"] == sorted([str(path), missing_path])
    assert result["missing"] is False
    assert result["missing_paths"] == [missing_path]


def test_fts_expression_uses_metadata_even_when_passages_are_indexed(tmp_path, make_epub):
    db, _ = _indexed_book(tmp_path, make_epub)

    results = search_passages(db, "title:Dune", fts=True, limit=0)

    assert len(results) == 1
    assert results[0]["match_type"] == "metadata"
    assert results[0]["passage_id"] is None


def test_hybrid_count_deduplicates_text_and_semantic_passage(monkeypatch, tmp_path, make_epub):
    db, _ = _indexed_book(tmp_path, make_epub)
    (passage_id,) = db.execute("SELECT id FROM passages LIMIT 1").fetchone()
    profile = EmbeddingProfile("local", "test-model")
    db.execute(
        "INSERT INTO embedding_profile(id, name, model_id, settings_json, fingerprint, updated_at) "
        "VALUES (1, ?, ?, ?, ?, 'now')",
        (profile.name, profile.model_id, json.dumps(asdict(profile)), profile.fingerprint),
    )
    db.execute(
        "INSERT INTO passage_embeddings(passage_id, profile_fingerprint, status, vector, "
        "updated_at) "
        "VALUES (?, ?, 'complete', x'00', 'now')",
        (passage_id, profile.fingerprint),
    )
    monkeypatch.setattr(
        "ebdx.search.semantic_passages", lambda _db, _profile, _query, _limit: [(passage_id, 0.1)]
    )

    results = search_passages(db, "Dune", limit=0)

    assert len(results) == 1
    assert results[0]["match_type"] == "text+semantic+metadata"
    assert count_passage_results(db, "Dune") == 1


def test_read_only_search_falls_back_when_passage_tables_are_absent(tmp_path, make_epub):
    db, _ = _indexed_book(tmp_path, make_epub)
    db.execute("DROP TABLE passages_fts")
    db.execute("DROP TABLE passage_embeddings")
    db.execute("DROP TABLE embedding_profile")
    db.execute("DROP TABLE passage_state")
    db.execute("DROP TABLE passages")
    db.execute("PRAGMA user_version = 7")
    db_path = tmp_path / "library.db"
    db.conn.close()

    result = CliRunner().invoke(
        cli, ["--dry-run", "--format", "json", "search", "Dune", "-d", str(db_path)]
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)[0]["title"] == "Dune"


def test_fts_rejects_an_explicit_non_metadata_mode(tmp_path, make_epub):
    db, _ = _indexed_book(tmp_path, make_epub)
    database = db.conn.execute("PRAGMA database_list").fetchone()[2]
    db.conn.close()

    result = CliRunner().invoke(
        cli,
        ["search", "--fts", "--mode", "text", "Dune", "-d", database],
    )

    assert result.exit_code == 2
    assert "--fts expressions apply only to --mode metadata" in result.output

"""Resumable local passage embedding through the ``llm`` plugin API."""

import struct
from contextlib import suppress
from datetime import UTC, datetime

import sqlite_utils

from ebdx.profiles import EmbeddingProfile


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _pack(vector) -> bytes:
    values = [float(value) for value in vector]
    return struct.pack(f"<{len(values)}f", *values)


def _load_sqlite_vec(db: sqlite_utils.Database) -> None:
    """Load sqlite-vec for one connection, then disable extension loading."""
    import sqlite_vec

    try:
        db.conn.enable_load_extension(True)
        sqlite_vec.load(db.conn)
    except Exception as error:
        raise RuntimeError(f"Cannot load the sqlite-vec extension: {error}") from error
    finally:
        with suppress(Exception):
            db.conn.enable_load_extension(False)


def _activate_vector_table(
    db: sqlite_utils.Database, dimensions: int, profile_fingerprint: str
) -> None:
    """Keep a rebuildable sqlite-vec table for the currently selected model."""
    _load_sqlite_vec(db)
    db.execute(
        "CREATE TABLE IF NOT EXISTS vector_index_state "
        "(id INTEGER PRIMARY KEY CHECK(id=1), profile_fingerprint TEXT NOT NULL, "
        "dimensions INTEGER NOT NULL)"
    )
    state = db.execute(
        "SELECT profile_fingerprint, dimensions FROM vector_index_state WHERE id=1"
    ).fetchone()
    existing = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='passage_vectors'"
    ).fetchone()
    if existing and (
        f"float[{dimensions}]" not in existing[0].lower()
        or "distance_metric=cosine" not in existing[0].lower().replace(" ", "")
        or state is None
        or state[0] != profile_fingerprint
        or state[1] != dimensions
    ):
        db.execute("DROP TABLE passage_vectors")
        existing = None
    if not existing:
        db.execute(
            "CREATE VIRTUAL TABLE passage_vectors USING vec0(passage_id INTEGER PRIMARY KEY, "
            f"embedding float[{dimensions}] distance_metric=cosine)"
        )
        db.execute(
            "INSERT OR REPLACE INTO vector_index_state(id, profile_fingerprint, dimensions) "
            "VALUES (1, ?, ?)",
            (profile_fingerprint, dimensions),
        )
        rows = db.execute(
            "SELECT passage_id, vector FROM passage_embeddings WHERE status='complete' "
            "AND profile_fingerprint=(SELECT fingerprint FROM embedding_profile WHERE id=1)"
        ).fetchall()
        for passage_id, vector in rows:
            db.execute(
                "INSERT INTO passage_vectors(passage_id, embedding) VALUES (?, ?)",
                (passage_id, vector),
            )


def embed_pending(db: sqlite_utils.Database, profile: EmbeddingProfile) -> dict[str, int]:
    """Embed pending passages, committing each bounded batch independently."""
    try:
        import llm

        model = llm.get_embedding_model(profile.model_id)
    except Exception as error:
        raise RuntimeError(
            f"Cannot load embedding model {profile.model_id!r}; make sure its llm plugin "
            "is installed and the selected provider is available."
        ) from error

    fingerprint = profile.fingerprint
    pending = db.execute(
        "SELECT p.id, p.text FROM passages p LEFT JOIN passage_embeddings e "
        "ON e.passage_id=p.id AND e.profile_fingerprint=? AND e.status='complete' "
        "WHERE e.passage_id IS NULL ORDER BY p.id",
        (fingerprint,),
    ).fetchall()
    stats = {"pending": len(pending), "complete": 0, "failed": 0}
    dimensions = None
    for offset in range(0, len(pending), profile.batch_size):
        batch = pending[offset : offset + profile.batch_size]
        texts = [profile.passage_prefix + row[1] for row in batch]
        try:
            vectors = list(model.embed_multi(texts, batch_size=profile.batch_size))
            if len(vectors) != len(batch):
                raise RuntimeError("embedding model returned an unexpected number of vectors")
            if not vectors:
                continue
            dimensions = len(vectors[0])
            if not dimensions or any(len(vector) != dimensions for vector in vectors):
                raise RuntimeError("embedding model returned vectors with inconsistent dimensions")
        except Exception as error:
            with db.atomic():
                for passage_id, _ in batch:
                    db.execute(
                        "INSERT OR REPLACE INTO passage_embeddings "
                        "(passage_id, profile_fingerprint, status, vector, error, updated_at) "
                        "VALUES (?, ?, 'failed', NULL, ?, ?)",
                        (passage_id, fingerprint, str(error), _now()),
                    )
            stats["failed"] += len(batch)
            continue

        if dimensions is not None:
            _activate_vector_table(db, dimensions, fingerprint)
            db.execute("UPDATE embedding_profile SET dimensions=? WHERE id=1", (dimensions,))
        with db.atomic():
            for (passage_id, _), vector in zip(batch, vectors, strict=True):
                packed = _pack(vector)
                db.execute(
                    "INSERT OR REPLACE INTO passage_embeddings "
                    "(passage_id, profile_fingerprint, status, vector, error, updated_at) "
                    "VALUES (?, ?, 'complete', ?, NULL, ?)",
                    (passage_id, fingerprint, packed, _now()),
                )
                db.execute(
                    "INSERT OR REPLACE INTO passage_vectors(passage_id, embedding) VALUES (?, ?)",
                    (passage_id, packed),
                )
        stats["complete"] += len(batch)
    stats["failed"] = db.execute(
        "SELECT count(*) FROM passage_embeddings WHERE profile_fingerprint=? AND status='failed'",
        (fingerprint,),
    ).fetchone()[0]
    stats["complete"] = db.execute(
        "SELECT count(*) FROM passage_embeddings WHERE profile_fingerprint=? AND status='complete'",
        (fingerprint,),
    ).fetchone()[0]
    return stats


def semantic_passages(db: sqlite_utils.Database, profile: EmbeddingProfile, query: str, limit: int):
    """Return nearest passage ids and scores for a local query embedding."""
    try:
        import llm

        model = llm.get_embedding_model(profile.model_id)
        vector = model.embed(profile.query_prefix + query)
    except Exception as error:
        raise RuntimeError(
            f"Cannot embed query with model {profile.model_id!r}: {error}"
        ) from error
    _load_sqlite_vec(db)
    state = (
        db.execute(
            "SELECT profile_fingerprint, dimensions FROM vector_index_state WHERE id=1"
        ).fetchone()
        if "vector_index_state" in db.table_names()
        else None
    )
    if state is None or state[0] != profile.fingerprint or state[1] != len(vector):
        raise RuntimeError("No embeddings are available for the active profile; run ebdx embed.")
    rows = db.execute(
        "SELECT passage_id, distance FROM passage_vectors WHERE embedding MATCH ? "
        "AND k = ? ORDER BY distance",
        (_pack(vector), limit),
    ).fetchall()
    return [(row[0], float(row[1])) for row in rows]

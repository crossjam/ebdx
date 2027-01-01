"""Named local embedding profiles stored in the user's ebdx config directory."""

import hashlib
import json
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path

from platformdirs import user_config_dir

from ebdx.chunking import DEFAULT_CHUNK_SIZE_CHARS, DEFAULT_OVERLAP_CHARS


@dataclass(frozen=True)
class EmbeddingProfile:
    """Resolved parameters for one embedding profile."""

    name: str
    model_id: str
    chunk_size_chars: int = DEFAULT_CHUNK_SIZE_CHARS
    overlap_chars: int = DEFAULT_OVERLAP_CHARS
    batch_size: int = 32
    query_prefix: str = ""
    passage_prefix: str = ""

    @property
    def fingerprint(self) -> str:
        value = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(value.encode()).hexdigest()


def profiles_path() -> Path:
    """Return the standard user config path for named profiles."""
    return Path(user_config_dir("ebdx", "crossjam")) / "profiles.toml"


def load_profile(name: str, path: Path | None = None) -> EmbeddingProfile:
    """Load and validate a named profile with useful source-local errors."""
    source = path or profiles_path()
    try:
        with source.open("rb") as file:
            data = tomllib.load(file)
    except OSError as error:
        raise ValueError(f"cannot read profile file {source}: {error}") from error
    profiles = data.get("profiles", {})
    if not isinstance(profiles, dict) or name not in profiles:
        raise ValueError(f"profile {name!r} not found in {source}")
    values = profiles[name]
    if not isinstance(values, dict):
        raise ValueError(f"{source}: [profiles.{name}] must be a table")
    model_id = values.get("model_id")
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError(f"{source}: [profiles.{name}].model_id must be a non-empty string")
    numeric = {}
    for field, default in (("chunk_size_chars", 1200), ("overlap_chars", 120), ("batch_size", 32)):
        value = values.get(field, default)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{source}: [profiles.{name}].{field} must be an integer")
        numeric[field] = value
    if numeric["chunk_size_chars"] <= 0:
        raise ValueError(f"{source}: [profiles.{name}].chunk_size_chars must be greater than zero")
    if not 0 <= numeric["overlap_chars"] < numeric["chunk_size_chars"]:
        raise ValueError(
            f"{source}: [profiles.{name}].overlap_chars must be non-negative and "
            "smaller than chunk_size_chars"
        )
    if numeric["batch_size"] <= 0:
        raise ValueError(f"{source}: [profiles.{name}].batch_size must be greater than zero")
    prefixes = {}
    for field in ("query_prefix", "passage_prefix"):
        value = values.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"{source}: [profiles.{name}].{field} must be a string")
        prefixes[field] = value
    return EmbeddingProfile(name=name, model_id=model_id.strip(), **numeric, **prefixes)


def active_profile(db) -> EmbeddingProfile | None:
    """Return the database's saved profile snapshot, independent of TOML."""
    row = db.execute("SELECT settings_json FROM embedding_profile WHERE id=1").fetchone()
    if not row:
        return None
    try:
        values = json.loads(row[0])
        return EmbeddingProfile(**values)
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        raise ValueError(
            f"database contains an invalid active embedding profile: {error}"
        ) from error

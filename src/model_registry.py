"""Local model provenance registry. No GCP dependency or cloud cost."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = PROJECT_ROOT / "data" / "model_registry.jsonl"


def artifact_hash(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def register_model(metadata: dict[str, Any], artifact_path: str | Path) -> Path:
    """Append immutable, auditable model metadata and artifact checksum locally."""
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    record = dict(metadata)
    record["artifact_path"] = str(Path(artifact_path).resolve())
    record["artifact_sha256"] = artifact_hash(artifact_path)
    record["status"] = "demo" if str(record.get("training_source", "")).startswith("synthetic") else "registered-local"

    with REGISTRY_PATH.open("a", encoding="utf-8") as registry:
        registry.write(json.dumps(record, sort_keys=True, default=str) + "\n")
    return REGISTRY_PATH

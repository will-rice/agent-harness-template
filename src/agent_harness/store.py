"""Crash-safe, append-only storage for results."""

import json
import os
import platform
from datetime import UTC, datetime
from pathlib import Path

from agent_harness.result import Result

SCHEMA_VERSION = 1


class ResultStore:
    """Append results to `results.jsonl`, next to a manifest describing the run.

    Only one process may write to a directory at a time.
    """

    def __init__(self, directory: Path, settings: dict[str, object]) -> None:
        """Open a run directory, refusing one created with different settings."""
        self.path = directory / "results.jsonl"
        settings = {"schema_version": SCHEMA_VERSION, **settings}
        manifest_path = directory / "manifest.json"
        directory.mkdir(parents=True, exist_ok=True)
        if manifest_path.exists():
            existing = json.loads(manifest_path.read_text())["settings"]
            if existing != settings:
                raise ValueError(
                    f"{directory} holds a run with different settings: "
                    f"{existing} != {settings}. Use a new output_dir."
                )
            return
        if self.path.exists():
            raise ValueError(f"{self.path} exists without a manifest")
        manifest = {
            "settings": settings,
            "created_at": datetime.now(UTC).isoformat(),
            "python": platform.python_version(),
            "platform": platform.platform(),
        }
        temporary = manifest_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(manifest, indent=2) + "\n")
        temporary.replace(manifest_path)

    def load(self) -> list[Result]:
        """Return logged results, dropping a final line cut short by a crash."""
        if not self.path.exists():
            return []
        data = self.path.read_bytes()
        end = data.rfind(b"\n") + 1
        if end != len(data):
            os.truncate(self.path, end)
        return [Result.model_validate_json(line) for line in data[:end].splitlines()]

    def append(self, result: Result) -> None:
        """Write one result and force it to disk."""
        with self.path.open("ab") as file:
            file.write(result.model_dump_json().encode() + b"\n")
            file.flush()
            os.fsync(file.fileno())

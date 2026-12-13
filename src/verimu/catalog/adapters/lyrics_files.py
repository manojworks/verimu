"""The `lyrics_files` adapter (design §4): copies one lyrics folder into a snapshot.

Each file is named by its song's primary key (for example `<song_id>.txt`). Problems are
recorded, never dropped: text that is not valid UTF-8 keeps its raw bytes, and files whose
key has no row in the source snapshot, or that share a key, are listed.
"""

import base64
import hashlib
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ADAPTER_VERSION = "lyrics_files-2"
SOURCE_NAMES = {"roman": "lyrics_files_roman", "devanagari": "lyrics_files_devanagari"}
EXPECTED_SUFFIX = ".txt"
BOM = "\ufeff"


@dataclass
class FolderReport:
    files: int = 0
    skipped_hidden: list[str] = field(default_factory=list)
    unexpected_suffix: list[str] = field(default_factory=list)
    invalid_utf8: list[str] = field(default_factory=list)
    nul_bytes: list[str] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)
    duplicate_keys: dict[str, list[str]] = field(default_factory=dict)

    def summary(self, limit: int = 20) -> dict[str, Any]:
        """Counts, with at most `limit` examples of each problem."""
        out: dict[str, Any] = {"files": self.files}
        for name in ("skipped_hidden", "unexpected_suffix", "invalid_utf8", "nul_bytes", "empty",
                     "orphans"):
            items = getattr(self, name)
            out[name] = {"count": len(items), "examples": items[:limit]}
        dup = sorted(self.duplicate_keys.items())
        out["duplicate_keys"] = {"count": len(dup), "examples": dict(dup[:limit])}
        return out


def _files(folder: Path) -> list[Path]:
    return sorted((p for p in folder.rglob("*") if p.is_file()),
                  key=lambda p: p.relative_to(folder).as_posix())


def read_file(path: Path) -> dict[str, Any]:
    """The payload for one file: its text, and its raw bytes if they are not valid UTF-8."""
    raw = path.read_bytes()
    payload: dict[str, Any] = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    try:
        decoded = raw.decode("utf-8")
        payload["utf8_valid"] = True
    except UnicodeDecodeError:
        decoded = raw.decode("utf-8", errors="replace")
        payload["utf8_valid"] = False
        payload["raw_base64"] = base64.b64encode(raw).decode("ascii")
    # PostgreSQL text cannot hold NUL characters: they are removed from the text, and the
    # raw bytes are kept as for invalid UTF-8.
    nuls = decoded.count("\x00")
    if nuls:
        payload["nul_bytes"] = nuls
        payload.setdefault("raw_base64", base64.b64encode(raw).decode("ascii"))
        decoded = decoded.replace("\x00", "")
    payload["had_bom"] = decoded.startswith(BOM)
    payload["text"] = decoded.removeprefix(BOM)
    return payload


def scan_folder(folder: Path, known_keys: set[str] | None,
                report: FolderReport) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield (relative path, payload) for every file, sorted by path, filling `report`.

    `known_keys` are the primary keys in the source snapshot; None skips the orphan check.
    """
    files = [p for p in _files(folder)]
    stems: Counter[str] = Counter()
    kept: list[Path] = []
    for path in files:
        rel = path.relative_to(folder).as_posix()
        if any(part.startswith(".") for part in Path(rel).parts):
            report.skipped_hidden.append(rel)
            continue
        kept.append(path)
        stems[path.stem] += 1
    for path in kept:
        rel = path.relative_to(folder).as_posix()
        song_key = path.stem
        payload = read_file(path)
        payload.update({"path": rel, "song_key": song_key})
        report.files += 1
        if path.suffix != EXPECTED_SUFFIX:
            report.unexpected_suffix.append(rel)
        if not payload["utf8_valid"]:
            report.invalid_utf8.append(rel)
        if payload.get("nul_bytes"):
            report.nul_bytes.append(rel)
        if not payload["text"].strip():
            report.empty.append(rel)
        if known_keys is not None and song_key not in known_keys:
            report.orphans.append(rel)
        if stems[song_key] > 1:
            report.duplicate_keys.setdefault(song_key, []).append(rel)
        yield rel, payload

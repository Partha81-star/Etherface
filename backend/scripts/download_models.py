"""Download and checksum-verify the OpenCV face models.

Usage: python scripts/download_models.py [target_dir]
"""
from __future__ import annotations

import hashlib
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from model_manifest import MODEL_FILES  # noqa: E402


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url: str, destination: Path, attempts: int = 4) -> None:
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "etherface-model-fetch"})
            with urllib.request.urlopen(request, timeout=180) as response, destination.open("wb") as out:
                while chunk := response.read(1 << 20):
                    out.write(chunk)
            return
        except OSError as exc:
            if attempt == attempts:
                raise
            print(f"  retry {attempt}/{attempts - 1} after error: {exc}")
            time.sleep(3 * attempt)


def main() -> int:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "models")
    target.mkdir(parents=True, exist_ok=True)
    for filename, url, expected in MODEL_FILES.values():
        path = target / filename
        if path.is_file() and sha256(path) == expected:
            print(f"OK   {filename} (cached)")
            continue
        print(f"GET  {filename}")
        partial = path.with_suffix(".part")
        fetch(url, partial)
        actual = sha256(partial)
        if actual != expected:
            partial.unlink(missing_ok=True)
            print(f"FAIL {filename}: checksum {actual} != {expected}")
            return 1
        partial.replace(path)
        print(f"OK   {filename}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

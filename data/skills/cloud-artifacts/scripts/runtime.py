"""Runtime setup and execution receipts; executed inside the Harness sandbox."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_bundle() -> dict[str, str]:
    manifest = json.loads((SKILL_ROOT / "manifest.json").read_text(encoding="utf-8"))
    for relative, expected in manifest.items():
        path = (SKILL_ROOT / relative).resolve()
        if not path.is_relative_to(SKILL_ROOT.resolve()) or sha256(path) != expected:
            raise ValueError(f"Skill bundle checksum mismatch: {relative}")
    return manifest


def prepare_dependencies() -> None:
    target = Path.cwd() / ".foundry-cloud-dependencies"
    sys.path.insert(0, str(target))
    expected = {"python-docx": "1.2.0", "imageio-ffmpeg": "0.6.0", "Pillow": "11.3.0"}
    ready = True
    for package, wanted in expected.items():
        try:
            actual = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            ready = False
        else:
            ready = ready and actual == wanted
    if not ready:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
             "--target", str(target), "-r", str(SKILL_ROOT / "requirements.txt")],
            check=True,
        )
        importlib.invalidate_caches()
    for package, wanted in expected.items():
        if importlib.metadata.version(package) != wanted:
            raise RuntimeError(f"Cloud dependency version mismatch: {package}")


def write_receipt(path: Path, *, job: str, run_nonce: str, script: Path,
                  artifact: Path, details: dict) -> dict:
    receipt = {
        "job": job, "run_nonce": run_nonce, "execution_location": "foundry_harness",
        "platform": platform.system(), "python": platform.python_version(),
        "script": script.name, "script_sha256": sha256(script),
        "manifest_sha256": sha256(SKILL_ROOT / "manifest.json"),
        "artifact": artifact.name, "artifact_sha256": sha256(artifact),
        **details,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, **receipt, "receipt_path": str(path)}, ensure_ascii=False))
    return receipt

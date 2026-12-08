"""Validate the uploaded evidence package using the bundled canonical validator."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from runtime import SKILL_ROOT, sha256, verify_bundle

sys.path.insert(0, str(SKILL_ROOT / "lib"))
import workshop_cases


def read_validated(path: Path) -> dict:
    verify_bundle()
    payload = json.loads(path.read_text(encoding="utf-8"))
    nonce = payload.get("run_nonce")
    if not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", nonce):
        raise ValueError("Missing or invalid run_nonce")
    package = workshop_cases.validate_evidence(payload)
    metric_ids = {ref for metric in package["report"]["metrics"] for ref in metric["evidence_ids"]}
    if not set(package["required_evidence_ids"]).issubset(metric_ids):
        raise ValueError("Metrics do not cover every required evidence ID")
    return {"run_nonce": nonce, **package}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        package = read_validated(args.input)
    except (ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"validation_failed": True, "reason": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2) from exc
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"validated": True, "run_nonce": package["run_nonce"],
                      "script_sha256": sha256(Path(__file__)),
                      "evidence_ids": package["required_evidence_ids"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()

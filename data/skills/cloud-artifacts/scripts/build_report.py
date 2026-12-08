"""Render the supplied Word template entirely in the Harness workspace."""

from __future__ import annotations

import argparse
from pathlib import Path

from runtime import SKILL_ROOT, prepare_dependencies, sha256, write_receipt
from validate_evidence import read_validated, workshop_cases


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    package = read_validated(args.input)
    prepare_dependencies()
    template = SKILL_ROOT / "assets/report_template.docx"
    report = workshop_cases.case_report(package, args.output, template_path=template)
    write_receipt(
        args.receipt, job="report", run_nonce=package["run_nonce"], script=Path(__file__),
        artifact=report,
        details={"evidence_ids": package["required_evidence_ids"], "template_sha256": sha256(template),
                 "report": package["report"]},
    )


if __name__ == "__main__":
    main()

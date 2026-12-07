from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any


TOOLS_DIR = Path(__file__).resolve().parents[1]


def _load_tool(name: str, filename: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GATE = _load_tool("check_pr_test_evidence_gate", "check_pr_test_evidence_gate.py")
VALIDATOR = _load_tool("validate_test_evidence", "validate_test_evidence.py")

SAMPLE_SHA = "b" * 40


def _record_line(ev_id: str = "EV-20261126-001") -> str:
    return json.dumps(
        {
            "schema": VALIDATOR.SCHEMA,
            "id": ev_id,
            "date": "2026-11-26",
            "track": "dev-workflow",
            "task_id": "UNBOUND",
            "pr": 4,
            "branch": "feat/test-evidence-anti-omission-gates-20261126",
            "commit_sha": SAMPLE_SHA,
            "test_layer": "unit",
            "outcome": "PASS",
            "proven": ["anti_omission_gate_tests_passed"],
            "not_proven": ["t1_live_not_executed"],
            "authorization": {
                "id": None,
                "state": "none",
                "replay_permitted": False,
            },
            "mutations": {
                "t1": False,
                "usb": False,
                "board": False,
                "docker": False,
                "prod_authority": False,
            },
            "kf_refs": [],
            "artifact_refs": {},
            "summary": "Unit tests passed for PR evidence gate.",
            "detail_doc": None,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


class PrTestEvidenceGateTests(unittest.TestCase):
    def test_draft_pr_skips_omission_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = GATE.evaluate_gate(
                root=Path(tmp),
                changed_files=["host/greenhouse-manager/src/app.py"],
                is_draft=True,
                pr_body="",
                base_ledger_text="",
                head_ledger_text="",
            )
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["status"], "DRAFT_SKIPPED")

    def test_docs_only_pr_does_not_require_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = GATE.evaluate_gate(
                root=Path(tmp),
                changed_files=["docs/README.md", ".github/PULL_REQUEST_TEMPLATE.md"],
                is_draft=False,
                pr_body="",
                base_ledger_text="",
                head_ledger_text="",
            )
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["status"], "NO_TRIGGER_PATHS")

    def test_ready_code_pr_without_evidence_or_exemption_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = GATE.evaluate_gate(
                root=Path(tmp),
                changed_files=["tools/record_test_evidence.py"],
                is_draft=False,
                pr_body="## Scope\nUpdate recorder.",
                base_ledger_text="",
                head_ledger_text="",
            )
            self.assertEqual(result["status"], "MISSING_TEST_EVIDENCE")
            self.assertTrue(result["errors"])

    def test_ready_code_pr_with_new_valid_evidence_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            line = _record_line("EV-20261126-001")
            result = GATE.evaluate_gate(
                root=Path(tmp),
                changed_files=[
                    "tools/check_pr_test_evidence_gate.py",
                    "docs/test-evidence/index.jsonl",
                ],
                is_draft=False,
                pr_body="TEST_EVIDENCE_IDS=EV-20261126-001",
                base_ledger_text="",
                head_ledger_text=line + "\n",
            )
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["status"], "EVIDENCE_RECORDED")
            self.assertEqual(result["added_evidence_ids"], ["EV-20261126-001"])

    def test_ready_code_pr_with_concrete_exemption_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = GATE.evaluate_gate(
                root=Path(tmp),
                changed_files=["tools/validate_test_evidence.py"],
                is_draft=False,
                pr_body="TEST_EVIDENCE_EXEMPT=Comment-only docstring wording cleanup with zero behavior change.",
                base_ledger_text="",
                head_ledger_text="",
            )
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["status"], "EXEMPTED")

    def test_commented_or_placeholder_exemption_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            commented = GATE.evaluate_gate(
                root=Path(tmp),
                changed_files=["firmware/esphome_rc/test.yaml"],
                is_draft=False,
                pr_body="<!-- TEST_EVIDENCE_EXEMPT=Commented out template line -->",
                base_ledger_text="",
                head_ledger_text="",
            )
            self.assertEqual(commented["status"], "MISSING_TEST_EVIDENCE")

            placeholder = GATE.evaluate_gate(
                root=Path(tmp),
                changed_files=["firmware/esphome_rc/test.yaml"],
                is_draft=False,
                pr_body="TEST_EVIDENCE_EXEMPT=<reason>",
                base_ledger_text="",
                head_ledger_text="",
            )
            self.assertEqual(placeholder["status"], "MISSING_TEST_EVIDENCE")
            self.assertTrue(
                any("non-placeholder reason" in err for err in placeholder["errors"])
            )

    def test_declared_nonexistent_ev_id_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = GATE.evaluate_gate(
                root=Path(tmp),
                changed_files=["docs/README.md"],
                is_draft=False,
                pr_body="TEST_EVIDENCE_IDS=EV-20261126-999",
                base_ledger_text="",
                head_ledger_text="",
            )
            self.assertTrue(
                any("EV-20261126-999" in err for err in result["errors"])
            )

    def test_cli_end_to_end_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "docs" / "test-evidence" / "index.jsonl"
            ledger.parent.mkdir(parents=True)
            ledger.write_text("", encoding="utf-8")

            out_fail, err_fail = io.StringIO(), io.StringIO()
            with redirect_stdout(out_fail), redirect_stderr(err_fail):
                rc_fail = GATE.main(
                    [
                        "--root",
                        str(root),
                        "--not-draft",
                        "--changed-file",
                        "tools/foo.py",
                        "--pr-body",
                        "No evidence here.",
                    ]
                )
            self.assertEqual(rc_fail, 1)
            self.assertIn("PR_TEST_EVIDENCE_GATE=FAIL", out_fail.getvalue())

            ledger.write_text(_record_line("EV-20261126-001") + "\n", encoding="utf-8")
            out_pass, err_pass = io.StringIO(), io.StringIO()
            with redirect_stdout(out_pass), redirect_stderr(err_pass):
                rc_pass = GATE.main(
                    [
                        "--root",
                        str(root),
                        "--not-draft",
                        "--changed-file",
                        "tools/foo.py",
                        "--changed-file",
                        "docs/test-evidence/index.jsonl",
                        "--pr-body",
                        "TEST_EVIDENCE_IDS=EV-20261126-001",
                    ]
                )
            self.assertEqual(rc_pass, 0, err_pass.getvalue())
            self.assertIn("PR_TEST_EVIDENCE_GATE=PASS", out_pass.getvalue())


if __name__ == "__main__":
    unittest.main()

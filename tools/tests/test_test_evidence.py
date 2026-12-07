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


VALIDATOR = _load_tool("validate_test_evidence", "validate_test_evidence.py")
RECORDER = _load_tool("record_test_evidence", "record_test_evidence.py")

SAMPLE_SHA = "a" * 40


def _sample_record(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "schema": VALIDATOR.SCHEMA,
        "id": "EV-20261126-001",
        "date": "2026-11-26",
        "track": "t1-ota-v1.2",
        "task_id": "R1",
        "pr": 1,
        "branch": "docs/test-evidence-ledger-20261126",
        "commit_sha": SAMPLE_SHA,
        "test_layer": "ci_fast",
        "outcome": "PASS",
        "proven": ["fast_unit_and_safety_checks_passed"],
        "not_proven": ["t1_live_runtime_not_executed"],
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
        "artifact_refs": {"ci_run_id": 12345},
        "summary": "Fast CI unit and safety checks passed on exact head.",
        "detail_doc": None,
    }
    record.update(overrides)
    return record


class TestEvidenceValidationTests(unittest.TestCase):
    def test_empty_ledger_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "docs" / "test-evidence" / "index.jsonl"
            ledger.parent.mkdir(parents=True)
            ledger.write_text("", encoding="utf-8")
            result = VALIDATOR.validate_ledger(ledger, root=root)
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["record_count"], 0)

    def test_valid_record_passes(self) -> None:
        self.assertEqual(VALIDATOR.validate_record(_sample_record()), [])

    def test_rejects_unknown_and_missing_keys(self) -> None:
        bad = _sample_record(extra_key=True)
        errors = VALIDATOR.validate_record(bad)
        self.assertTrue(any("unknown keys" in err for err in errors))

        missing = _sample_record()
        del missing["not_proven"]
        errors = VALIDATOR.validate_record(missing)
        self.assertTrue(any("missing required keys" in err for err in errors))

    def test_rejects_empty_not_proven(self) -> None:
        bad = _sample_record(not_proven=[])
        errors = VALIDATOR.validate_record(bad)
        self.assertTrue(any("not_proven" in err for err in errors))

    def test_rejects_consumed_authorization_with_replay_permitted(self) -> None:
        bad = _sample_record(
            test_layer="t1_live_mutation",
            outcome="STOP",
            authorization={
                "id": "AUTH_20261126_01",
                "state": "consumed",
                "replay_permitted": True,
            },
        )
        errors = VALIDATOR.validate_record(bad)
        self.assertTrue(any("replay_permitted=false" in err for err in errors))

    def test_rejects_live_mutation_without_authorization_state(self) -> None:
        bad = _sample_record(
            test_layer="t1_live_mutation",
            outcome="STOP",
        )
        errors = VALIDATOR.validate_record(bad)
        self.assertTrue(any("explicit authorization state" in err for err in errors))

    def test_rejects_t1_readonly_with_mutation_flags(self) -> None:
        bad = _sample_record(
            test_layer="t1_readonly",
            mutations={
                "t1": True,
                "usb": False,
                "board": False,
                "docker": False,
                "prod_authority": False,
            },
        )
        errors = VALIDATOR.validate_record(bad)
        self.assertTrue(any("t1_readonly" in err for err in errors))

    def test_rejects_duplicate_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "docs" / "test-evidence" / "index.jsonl"
            ledger.parent.mkdir(parents=True)
            line = json.dumps(_sample_record())
            ledger.write_text(f"{line}\n{line}\n", encoding="utf-8")
            result = VALIDATOR.validate_ledger(ledger, root=root)
            self.assertTrue(
                any("duplicate evidence id" in err for err in result["errors"])
            )

    def test_rejects_detail_doc_traversal_and_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            traversal = _sample_record(detail_doc="../escape.md")
            errors = VALIDATOR.validate_record(traversal, root=root)
            self.assertTrue(any("parent-traversal" in err for err in errors))

            missing = _sample_record(detail_doc="docs/test-evidence/t1-ota/missing.md")
            errors = VALIDATOR.validate_record(missing, root=root)
            self.assertTrue(any("does not exist" in err for err in errors))

    def test_rejects_public_safety_leaks_without_echoing_value(self) -> None:
        token = "ghp_" + ("a" * 40)
        private_ip = "192." + "168.50.25"
        home_path = "/" + "Users/example/project"
        bad = _sample_record(
            summary=f"Saw {token} on {private_ip} at {home_path}",
        )
        errors = VALIDATOR.validate_record(bad)
        joined = "\n".join(errors)
        self.assertIn("github-access-token", joined)
        self.assertIn("private-network-address", joined)
        self.assertIn("developer-home-path", joined)
        self.assertNotIn(token, joined)
        self.assertNotIn(private_ip, joined)
        self.assertNotIn(home_path, joined)


class TestEvidenceRecorderCliTests(unittest.TestCase):
    def test_dry_run_validates_without_modifying_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "docs" / "test-evidence" / "index.jsonl"
            ledger.parent.mkdir(parents=True)
            ledger.write_text("", encoding="utf-8")

            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = RECORDER.main(
                    [
                        "--root",
                        str(root),
                        "--date",
                        "2026-11-26",
                        "--track",
                        "t1-ota-v1.2",
                        "--task-id",
                        "R1",
                        "--branch",
                        "feat/test",
                        "--commit-sha",
                        SAMPLE_SHA,
                        "--test-layer",
                        "ci_fast",
                        "--outcome",
                        "PASS",
                        "--proven",
                        "unit_tests_passed",
                        "--not-proven",
                        "t1_live_not_run",
                        "--summary",
                        "Dry run verification.",
                        "--dry-run",
                    ]
                )
            self.assertEqual(rc, 0, stderr.getvalue())
            self.assertEqual(ledger.read_text(encoding="utf-8"), "")
            parsed = json.loads(stdout.getvalue().strip())
            self.assertEqual(parsed["id"], "EV-20261126-001")

    def test_append_sequential_ids_and_detail_doc_scaffold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "docs" / "test-evidence" / "index.jsonl"
            ledger.parent.mkdir(parents=True)
            ledger.write_text("", encoding="utf-8")

            base_args = [
                "--root",
                str(root),
                "--date",
                "2026-11-26",
                "--track",
                "t1-ota-v1.2",
                "--task-id",
                "R8.1",
                "--pr",
                "824",
                "--branch",
                "review/r8",
                "--commit-sha",
                SAMPLE_SHA,
                "--proven",
                "stopped_before_write",
                "--not-proven",
                "live_apply_not_completed",
                "--artifact-ref",
                "ci_run_id=45740740218",
                "--kf-ref",
                "KF-147",
            ]

            stdout1 = io.StringIO()
            stderr1 = io.StringIO()
            with redirect_stdout(stdout1), redirect_stderr(stderr1):
                rc1 = RECORDER.main(
                    base_args
                    + [
                        "--test-layer",
                        "t1_live_mutation",
                        "--outcome",
                        "STOP",
                        "--auth-id",
                        "AUTH_R8_01",
                        "--auth-state",
                        "unclaimed",
                        "--summary",
                        "Attempt 01 stopped safely before write.",
                        "--create-detail-doc",
                        "u4-import-stop",
                    ]
                )
            self.assertEqual(rc1, 0, stderr1.getvalue())
            first = json.loads(stdout1.getvalue().strip())
            self.assertEqual(first["id"], "EV-20261126-001")
            self.assertEqual(first["artifact_refs"]["ci_run_id"], 45740740218)
            detail_path = root / first["detail_doc"]
            self.assertTrue(detail_path.is_file())
            self.assertIn("EV-20261126-001", detail_path.read_text(encoding="utf-8"))

            stdout2 = io.StringIO()
            stderr2 = io.StringIO()
            with redirect_stdout(stdout2), redirect_stderr(stderr2):
                rc2 = RECORDER.main(
                    base_args
                    + [
                        "--test-layer",
                        "ci_full",
                        "--outcome",
                        "PASS",
                        "--summary",
                        "Follow-up CI passed.",
                    ]
                )
            self.assertEqual(rc2, 0, stderr2.getvalue())
            second = json.loads(stdout2.getvalue().strip())
            self.assertEqual(second["id"], "EV-20261126-002")

            result = VALIDATOR.validate_ledger(ledger, root=root)
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["record_count"], 2)

    def test_recorder_rejects_leaky_input_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "docs" / "test-evidence" / "index.jsonl"
            ledger.parent.mkdir(parents=True)
            ledger.write_text("", encoding="utf-8")

            token = "ghp_" + ("b" * 40)
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = RECORDER.main(
                    [
                        "--root",
                        str(root),
                        "--date",
                        "2026-11-26",
                        "--track",
                        "t1-ota-v1.2",
                        "--branch",
                        "feat/test",
                        "--commit-sha",
                        SAMPLE_SHA,
                        "--test-layer",
                        "ci_fast",
                        "--outcome",
                        "FAIL",
                        "--proven",
                        "leak_blocked",
                        "--not-proven",
                        "live_not_run",
                        "--summary",
                        f"Leaked {token}",
                    ]
                )
            self.assertEqual(rc, 1)
            self.assertEqual(ledger.read_text(encoding="utf-8"), "")
            self.assertNotIn(token, stderr.getvalue())


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Validate the structured test evidence ledger under docs/test-evidence/.

Enforces schema completeness, exact enum boundaries, authorization/mutation
safety invariants, detail_doc path integrity, and public-repository leak rules.
Never echoes matched secret values.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Sequence


SCHEMA = "gh.test-evidence-record/1"
DEFAULT_LEDGER_RELATIVE = Path("docs/test-evidence/index.jsonl")

VALID_TEST_LAYERS = frozenset(
    {
        "unit",
        "contract",
        "ci_fast",
        "ci_full",
        "simulation",
        "e2e",
        "board_physical",
        "t1_readonly",
        "t1_live_mutation",
    }
)
VALID_OUTCOMES = frozenset(
    {
        "PASS",
        "FAIL",
        "STOP",
        "PARTIAL",
        "CANCELLED_SUPERSEDED",
    }
)
VALID_AUTH_STATES = frozenset(
    {
        "none",
        "granted",
        "unclaimed",
        "claimed",
        "consumed",
    }
)
REQUIRED_MUTATION_KEYS = frozenset(
    {
        "t1",
        "usb",
        "board",
        "docker",
        "prod_authority",
    }
)
REQUIRED_AUTH_KEYS = frozenset({"id", "state", "replay_permitted"})
REQUIRED_TOP_LEVEL_KEYS = frozenset(
    {
        "schema",
        "id",
        "date",
        "track",
        "task_id",
        "pr",
        "branch",
        "commit_sha",
        "test_layer",
        "outcome",
        "proven",
        "not_proven",
        "authorization",
        "mutations",
        "kf_refs",
        "artifact_refs",
        "summary",
        "detail_doc",
    }
)

EVIDENCE_ID_RE = re.compile(r"^EV-(\d{8})-(\d{3,})$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TRACK_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
KF_REF_RE = re.compile(r"^KF-\d+$")


def _load_safety_module() -> Any:
    safety_path = Path(__file__).resolve().parent / "check_public_repository_safety.py"
    spec = importlib.util.spec_from_file_location(
        "_test_evidence_public_safety", safety_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load check_public_repository_safety.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_SAFETY_MODULE = _load_safety_module()


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _validate_detail_doc_path(detail_doc: str, root: Path | None) -> list[str]:
    errors: list[str] = []
    if detail_doc.startswith("/") or "\\" in detail_doc:
        return ["detail_doc must be a repo-relative POSIX path"]
    pure = PurePosixPath(detail_doc)
    if any(part in {"", ".", ".."} for part in pure.parts):
        return ["detail_doc must not contain empty or parent-traversal segments"]
    blocked = _SAFETY_MODULE.blocked_path_reason(detail_doc)
    if blocked is not None:
        return [f"detail_doc violates public-safety path policy ({blocked})"]
    if root is not None:
        resolved_root = root.resolve()
        candidate = root / Path(*pure.parts)
        if candidate.is_symlink() or not candidate.is_file():
            errors.append(f"detail_doc does not exist as a regular file: {detail_doc}")
            return errors
        try:
            candidate.resolve().relative_to(resolved_root)
        except ValueError:
            errors.append("detail_doc escapes repository root")
            return errors
        findings = _SAFETY_MODULE.scan_blob(detail_doc, candidate.read_bytes())
        for finding in findings:
            errors.append(f"detail_doc public-safety violation: {finding.render()}")
    return errors


def validate_record(
    record: Any,
    *,
    root: Path | None = None,
    line_number: int | None = None,
) -> list[str]:
    """Validate one parsed test-evidence record and return error strings."""
    prefix = f"line {line_number}: " if line_number is not None else ""
    if not isinstance(record, dict):
        return [f"{prefix}record must be a JSON object"]

    errors: list[str] = []
    keys = set(record.keys())
    missing = sorted(REQUIRED_TOP_LEVEL_KEYS - keys)
    unknown = sorted(keys - REQUIRED_TOP_LEVEL_KEYS)
    if missing:
        errors.append(f"{prefix}missing required keys: {', '.join(missing)}")
    if unknown:
        errors.append(f"{prefix}unknown keys: {', '.join(unknown)}")
    if errors:
        return errors

    if record["schema"] != SCHEMA:
        errors.append(f"{prefix}schema must be {SCHEMA!r}")

    ev_id = record["id"]
    date_str = record["date"]
    if not isinstance(ev_id, str) or EVIDENCE_ID_RE.fullmatch(ev_id) is None:
        errors.append(f"{prefix}id must match EV-YYYYMMDD-NNN")
    if not isinstance(date_str, str) or DATE_RE.fullmatch(date_str) is None:
        errors.append(f"{prefix}date must match YYYY-MM-DD")
    elif isinstance(ev_id, str):
        match = EVIDENCE_ID_RE.fullmatch(ev_id)
        if match and match.group(1) != date_str.replace("-", ""):
            errors.append(f"{prefix}id date segment must match date field")

    if not isinstance(record["track"], str) or TRACK_RE.fullmatch(record["track"]) is None:
        errors.append(f"{prefix}track must be a lowercase slug")
    if not _is_nonempty_str(record["task_id"]):
        errors.append(f"{prefix}task_id must be a non-empty string")
    if record["pr"] is not None and not _is_positive_int(record["pr"]):
        errors.append(f"{prefix}pr must be null or a positive integer")
    if not _is_nonempty_str(record["branch"]):
        errors.append(f"{prefix}branch must be a non-empty string")
    if (
        not isinstance(record["commit_sha"], str)
        or SHA40_RE.fullmatch(record["commit_sha"]) is None
    ):
        errors.append(f"{prefix}commit_sha must be a 40-char lowercase hex SHA")

    test_layer = record["test_layer"]
    if test_layer not in VALID_TEST_LAYERS:
        errors.append(f"{prefix}invalid test_layer {test_layer!r}")

    outcome = record["outcome"]
    if outcome not in VALID_OUTCOMES:
        errors.append(f"{prefix}invalid outcome {outcome!r}")

    for field in ("proven", "not_proven"):
        items = record[field]
        if (
            not isinstance(items, list)
            or not items
            or not all(_is_nonempty_str(item) for item in items)
        ):
            errors.append(f"{prefix}{field} must be a non-empty list of non-empty strings")

    auth = record["authorization"]
    if not isinstance(auth, dict) or set(auth.keys()) != REQUIRED_AUTH_KEYS:
        errors.append(
            f"{prefix}authorization must be an object with exact keys id, state, replay_permitted"
        )
    else:
        auth_id = auth["id"]
        auth_state = auth["state"]
        replay = auth["replay_permitted"]
        if auth_id is not None and not _is_nonempty_str(auth_id):
            errors.append(f"{prefix}authorization.id must be null or a non-empty string")
        if auth_state not in VALID_AUTH_STATES:
            errors.append(f"{prefix}invalid authorization.state {auth_state!r}")
        if not _is_bool(replay):
            errors.append(f"{prefix}authorization.replay_permitted must be a boolean")
        if auth_state in {"claimed", "consumed"} and replay is not False:
            errors.append(
                f"{prefix}claimed or consumed authorization must set replay_permitted=false"
            )
        if auth_state != "none" and auth_id is None:
            errors.append(
                f"{prefix}authorization.id is required when authorization.state != 'none'"
            )
        if (
            test_layer == "t1_live_mutation"
            and outcome != "CANCELLED_SUPERSEDED"
            and auth_state == "none"
        ):
            errors.append(
                f"{prefix}t1_live_mutation record must specify an explicit authorization state"
            )

    mutations = record["mutations"]
    if not isinstance(mutations, dict) or set(mutations.keys()) != REQUIRED_MUTATION_KEYS:
        errors.append(
            f"{prefix}mutations must be an object with exact keys "
            f"{', '.join(sorted(REQUIRED_MUTATION_KEYS))}"
        )
    elif not all(_is_bool(mutations[k]) for k in REQUIRED_MUTATION_KEYS):
        errors.append(f"{prefix}all mutations flags must be booleans")
    elif test_layer == "t1_readonly":
        if any(mutations[k] for k in ("t1", "usb", "docker", "prod_authority")):
            errors.append(
                f"{prefix}t1_readonly record cannot set t1/usb/docker/prod_authority mutation=true"
            )

    kf_refs = record["kf_refs"]
    if not isinstance(kf_refs, list) or not all(
        isinstance(item, str) and KF_REF_RE.fullmatch(item) is not None
        for item in kf_refs
    ):
        errors.append(f"{prefix}kf_refs must be a list of strings matching KF-<digits>")

    artifact_refs = record["artifact_refs"]
    if not isinstance(artifact_refs, dict) or not all(
        _is_nonempty_str(k) for k in artifact_refs.keys()
    ):
        errors.append(f"{prefix}artifact_refs must be an object with non-empty string keys")

    if not _is_nonempty_str(record["summary"]):
        errors.append(f"{prefix}summary must be a non-empty string")

    detail_doc = record["detail_doc"]
    if detail_doc is not None:
        if not _is_nonempty_str(detail_doc):
            errors.append(f"{prefix}detail_doc must be null or a non-empty path string")
        else:
            for path_error in _validate_detail_doc_path(detail_doc, root):
                errors.append(f"{prefix}{path_error}")

    serialized = json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8")
    for finding in _SAFETY_MODULE.scan_blob("test-evidence-record.jsonl", serialized):
        errors.append(f"{prefix}public-safety violation: {finding.rule}")

    return errors


def validate_ledger(
    ledger_path: Path,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Validate a JSONL test-evidence ledger file."""
    errors: list[str] = []
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    if ledger_path.is_symlink() or not ledger_path.is_file():
        return {
            "schema": "gh.test-evidence-validation/1",
            "ledger": str(ledger_path),
            "record_count": 0,
            "errors": [f"ledger file missing or invalid: {ledger_path}"],
        }

    try:
        raw_bytes = ledger_path.read_bytes()
        text = raw_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return {
            "schema": "gh.test-evidence-validation/1",
            "ledger": str(ledger_path),
            "record_count": 0,
            "errors": [f"unable to read ledger as UTF-8: {type(error).__name__}"],
        }

    relative_ledger = (
        ledger_path.resolve().relative_to(root.resolve()).as_posix()
        if root is not None
        else ledger_path.name
    )
    for finding in _SAFETY_MODULE.scan_blob(relative_ledger, raw_bytes):
        errors.append(f"ledger public-safety violation: {finding.render()}")

    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as error:
            errors.append(f"line {line_number}: invalid JSON ({error.msg})")
            continue
        record_errors = validate_record(parsed, root=root, line_number=line_number)
        errors.extend(record_errors)
        if isinstance(parsed, dict):
            ev_id = parsed.get("id")
            if isinstance(ev_id, str):
                if ev_id in seen_ids:
                    errors.append(f"line {line_number}: duplicate evidence id {ev_id!r}")
                else:
                    seen_ids.add(ev_id)
            if not record_errors:
                records.append(parsed)

    return {
        "schema": "gh.test-evidence-validation/1",
        "ledger": relative_ledger,
        "record_count": len(records),
        "errors": errors,
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate docs/test-evidence/index.jsonl against schema and safety rules."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root directory.",
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="Optional explicit ledger path (defaults to <root>/docs/test-evidence/index.jsonl).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    root = args.root.resolve()
    ledger = args.ledger.resolve() if args.ledger else root / DEFAULT_LEDGER_RELATIVE
    result = validate_ledger(ledger, root=root)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    if result["errors"]:
        for error in result["errors"]:
            print(f"TEST_EVIDENCE_ERROR={error}", file=sys.stderr)
        print("TEST_EVIDENCE_VALIDATION=FAIL")
        return 1
    print("TEST_EVIDENCE_VALIDATION=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

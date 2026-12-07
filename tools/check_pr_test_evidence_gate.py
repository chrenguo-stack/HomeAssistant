#!/usr/bin/env python3
"""Enforce the Ready-for-review PR anti-omission test-evidence gate.

Policy:
- Draft PRs are skipped so early exploration is never blocked.
- PRs that do not touch code, firmware, infra, protocol, tool, deploy, or
  workflow paths are automatically exempt.
- Ready-for-review PRs touching protected paths must EITHER:
  1. Add at least one valid new EV-YYYYMMDD-NNN record in
     docs/test-evidence/index.jsonl (compared to the PR base), OR
  2. Provide an explicit non-placeholder exemption line in the PR body:
     TEST_EVIDENCE_EXEMPT=<concrete reason (>= 10 chars)>
- If the PR body lists explicit EV-YYYYMMDD-NNN IDs under TEST_EVIDENCE_IDS=,
  every referenced ID must exist in docs/test-evidence/index.jsonl.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Sequence


DEFAULT_LEDGER_RELATIVE = Path("docs/test-evidence/index.jsonl")

REQUIRED_PATH_PREFIXES = (
    "host/",
    "firmware/",
    "infra/",
    "protocols/",
    "tools/",
    "deploy/",
    ".github/workflows/",
)

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
EXEMPT_LINE_RE = re.compile(r"(?m)^\s*TEST_EVIDENCE_EXEMPT\s*=\s*(.+?)\s*$")
EVIDENCE_IDS_LINE_RE = re.compile(r"(?m)^\s*TEST_EVIDENCE_IDS\s*=\s*(.+?)\s*$")
EV_ID_TOKEN_RE = re.compile(r"\bEV-\d{8}-\d{3,}\b")

PLACEHOLDER_EXEMPTIONS = frozenset(
    {
        "none",
        "n/a",
        "na",
        "tbd",
        "todo",
        "skip",
        "exempt",
        "reason",
        "placeholder",
    }
)


def _load_validator_module() -> Any:
    validator_path = Path(__file__).resolve().parent / "validate_test_evidence.py"
    spec = importlib.util.spec_from_file_location(
        "_pr_gate_validate_test_evidence", validator_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load validate_test_evidence.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_VALIDATOR = _load_validator_module()


def _strip_html_comments(text: str) -> str:
    return HTML_COMMENT_RE.sub("", text)


def parse_exemption(pr_body: str) -> tuple[str | None, str | None]:
    """Return (valid_reason, error_reason) for TEST_EVIDENCE_EXEMPT in PR body."""
    cleaned = _strip_html_comments(pr_body)
    matches = EXEMPT_LINE_RE.findall(cleaned)
    if not matches:
        return None, None
    value = matches[-1].strip().strip("`")
    normalized = value.lower()
    if (
        not value
        or "<" in value
        or ">" in value
        or normalized in PLACEHOLDER_EXEMPTIONS
        or len(re.sub(r"\s+", "", value)) < 10
    ):
        return (
            None,
            "TEST_EVIDENCE_EXEMPT must provide a concrete non-placeholder reason (>= 10 non-space chars)",
        )
    return value, None


def parse_declared_evidence_ids(pr_body: str) -> list[str]:
    """Extract explicit EV-YYYYMMDD-NNN IDs declared on TEST_EVIDENCE_IDS= lines."""
    cleaned = _strip_html_comments(pr_body)
    found: list[str] = []
    for line_value in EVIDENCE_IDS_LINE_RE.findall(cleaned):
        for ev_id in EV_ID_TOKEN_RE.findall(line_value):
            if ev_id not in found:
                found.append(ev_id)
    return found


def requires_test_evidence(changed_files: Sequence[str]) -> list[str]:
    """Return sorted list of changed paths that require test evidence."""
    triggered: list[str] = []
    for raw in changed_files:
        normalized = PurePosixPath(raw).as_posix().lstrip("./")
        if any(normalized.startswith(prefix) for prefix in REQUIRED_PATH_PREFIXES):
            triggered.append(normalized)
    return sorted(set(triggered))


def _run_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def git_changed_files(root: Path, base_sha: str, head_sha: str) -> list[str]:
    three_dot = _run_git(root, "diff", "--name-only", f"{base_sha}...{head_sha}")
    if three_dot.returncode == 0:
        return [line.strip() for line in three_dot.stdout.splitlines() if line.strip()]
    two_dot = _run_git(root, "diff", "--name-only", base_sha, head_sha)
    if two_dot.returncode == 0:
        return [line.strip() for line in two_dot.stdout.splitlines() if line.strip()]
    raise RuntimeError(
        f"unable to compute changed files between {base_sha} and {head_sha}: "
        f"{two_dot.stderr.strip() or three_dot.stderr.strip()}"
    )


def _parse_ledger_text(text: str) -> tuple[dict[str, dict[str, Any]], list[str]]:
    records: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as error:
            errors.append(f"line {line_number}: invalid JSON ({error.msg})")
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
            errors.append(f"line {line_number}: missing string evidence id")
            continue
        ev_id = obj["id"]
        if ev_id in records:
            errors.append(f"line {line_number}: duplicate evidence id {ev_id!r}")
            continue
        records[ev_id] = obj
    return records, errors


def _read_ledger_at_ref(root: Path, ref: str, relative_ledger: Path) -> str:
    proc = _run_git(root, "show", f"{ref}:{relative_ledger.as_posix()}")
    if proc.returncode != 0:
        return ""
    return proc.stdout


def evaluate_gate(
    *,
    root: Path,
    changed_files: Sequence[str],
    is_draft: bool,
    pr_body: str,
    base_ledger_text: str,
    head_ledger_text: str,
) -> dict[str, Any]:
    """Evaluate the PR test-evidence anti-omission gate."""
    triggered = requires_test_evidence(changed_files)
    base_records, _ = _parse_ledger_text(base_ledger_text)
    head_records, parse_errors = _parse_ledger_text(head_ledger_text)

    errors: list[str] = list(parse_errors)
    added_ids = sorted(set(head_records) - set(base_records))

    for ev_id in added_ids:
        rec_errors = _VALIDATOR.validate_record(head_records[ev_id], root=root)
        errors.extend(f"{ev_id}: {err}" for err in rec_errors)

    declared_ids = parse_declared_evidence_ids(pr_body)
    for ev_id in declared_ids:
        if ev_id not in head_records:
            errors.append(
                f"PR body references TEST_EVIDENCE_IDS entry {ev_id!r} not found in docs/test-evidence/index.jsonl"
            )

    if is_draft:
        return {
            "schema": "gh.pr-test-evidence-gate/1",
            "status": "DRAFT_SKIPPED" if not errors else "INVALID_EVIDENCE",
            "is_draft": True,
            "triggered_files_count": len(triggered),
            "added_evidence_ids": added_ids,
            "declared_evidence_ids": declared_ids,
            "exemption_reason": None,
            "errors": errors,
        }

    if not triggered:
        return {
            "schema": "gh.pr-test-evidence-gate/1",
            "status": "NO_TRIGGER_PATHS" if not errors else "INVALID_EVIDENCE",
            "is_draft": False,
            "triggered_files_count": 0,
            "added_evidence_ids": added_ids,
            "declared_evidence_ids": declared_ids,
            "exemption_reason": None,
            "errors": errors,
        }

    if added_ids:
        return {
            "schema": "gh.pr-test-evidence-gate/1",
            "status": "EVIDENCE_RECORDED" if not errors else "INVALID_EVIDENCE",
            "is_draft": False,
            "triggered_files_count": len(triggered),
            "added_evidence_ids": added_ids,
            "declared_evidence_ids": declared_ids,
            "exemption_reason": None,
            "errors": errors,
        }

    exemption_reason, exemption_error = parse_exemption(pr_body)
    if exemption_error:
        errors.append(exemption_error)
    if exemption_reason and not errors:
        return {
            "schema": "gh.pr-test-evidence-gate/1",
            "status": "EXEMPTED",
            "is_draft": False,
            "triggered_files_count": len(triggered),
            "added_evidence_ids": added_ids,
            "declared_evidence_ids": declared_ids,
            "exemption_reason": exemption_reason,
            "errors": [],
        }

    if not exemption_error:
        errors.append(
            "Ready-for-review PR modifies code/tooling/workflow paths without adding a new "
            "EV-YYYYMMDD-NNN entry in docs/test-evidence/index.jsonl or declaring a valid "
            "TEST_EVIDENCE_EXEMPT=<concrete reason> line in the PR body."
        )
    return {
        "schema": "gh.pr-test-evidence-gate/1",
        "status": "MISSING_TEST_EVIDENCE",
        "is_draft": False,
        "triggered_files_count": len(triggered),
        "added_evidence_ids": added_ids,
        "declared_evidence_ids": declared_ids,
        "exemption_reason": None,
        "errors": errors,
    }


def _env_bool(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Enforce Ready-for-review PR test-evidence anti-omission gate."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root directory.",
    )
    parser.add_argument(
        "--base-sha",
        default=os.environ.get("PR_BASE_SHA", ""),
        help="Base commit SHA or ref (defaults to PR_BASE_SHA env var).",
    )
    parser.add_argument(
        "--head-sha",
        default=os.environ.get("PR_HEAD_SHA", "HEAD") or "HEAD",
        help="Head commit SHA or ref (defaults to HEAD).",
    )
    draft_group = parser.add_mutually_exclusive_group()
    draft_group.add_argument("--is-draft", action="store_true", default=None)
    draft_group.add_argument("--not-draft", action="store_true", default=None)
    parser.add_argument(
        "--pr-body",
        default=None,
        help="PR description text (defaults to PR_BODY env var).",
    )
    parser.add_argument(
        "--pr-body-file",
        type=Path,
        default=None,
        help="Optional file containing PR description text.",
    )
    parser.add_argument(
        "--changed-file",
        action="append",
        default=None,
        help="Override changed file list (repeatable; useful for local testing).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    root = args.root.resolve()

    if args.is_draft:
        is_draft = True
    elif args.not_draft:
        is_draft = False
    else:
        is_draft = _env_bool("PR_IS_DRAFT")

    if args.pr_body_file is not None:
        pr_body = args.pr_body_file.read_text(encoding="utf-8")
    elif args.pr_body is not None:
        pr_body = args.pr_body
    else:
        pr_body = os.environ.get("PR_BODY", "")

    if args.changed_file is not None:
        changed = list(args.changed_file)
    else:
        if not args.base_sha:
            print(
                "PR_TEST_EVIDENCE_GATE_ERROR=missing --base-sha / PR_BASE_SHA",
                file=sys.stderr,
            )
            print("PR_TEST_EVIDENCE_GATE=FAIL")
            return 2
        try:
            changed = git_changed_files(root, args.base_sha, args.head_sha)
        except RuntimeError as error:
            print(f"PR_TEST_EVIDENCE_GATE_ERROR={error}", file=sys.stderr)
            print("PR_TEST_EVIDENCE_GATE=FAIL")
            return 2

    base_ledger_text = (
        _read_ledger_at_ref(root, args.base_sha, DEFAULT_LEDGER_RELATIVE)
        if args.base_sha
        else ""
    )
    head_ledger_path = root / DEFAULT_LEDGER_RELATIVE
    head_ledger_text = (
        head_ledger_path.read_text(encoding="utf-8")
        if head_ledger_path.is_file()
        else ""
    )

    result = evaluate_gate(
        root=root,
        changed_files=changed,
        is_draft=is_draft,
        pr_body=pr_body,
        base_ledger_text=base_ledger_text,
        head_ledger_text=head_ledger_text,
    )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    if result["errors"]:
        for error in result["errors"]:
            print(f"PR_TEST_EVIDENCE_GATE_ERROR={error}", file=sys.stderr)
        print(
            "HINT: run `python3 tools/record_test_evidence.py ...` and commit the entry, "
            "or add `TEST_EVIDENCE_EXEMPT=<concrete reason>` to the PR description.",
            file=sys.stderr,
        )
        print("PR_TEST_EVIDENCE_GATE=FAIL")
        return 1
    print("PR_TEST_EVIDENCE_GATE=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

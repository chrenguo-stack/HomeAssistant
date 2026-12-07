#!/usr/bin/env python3
"""Append a validated structured test evidence record to docs/test-evidence/index.jsonl.

Supports --dry-run, automatic Git metadata and sequential EV-YYYYMMDD-NNN ID
generation, optional detail markdown scaffolding, and fail-closed validation
before any file write.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence


SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


def _load_validator_module() -> Any:
    validator_path = Path(__file__).resolve().parent / "validate_test_evidence.py"
    spec = importlib.util.spec_from_file_location(
        "_record_test_evidence_validator", validator_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load validate_test_evidence.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_VALIDATOR = _load_validator_module()


def _git_output(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def next_evidence_id(ledger_path: Path, date_str: str) -> str:
    """Compute the next EV-YYYYMMDD-NNN ID for date_str based on existing rows."""
    compact_date = date_str.replace("-", "")
    prefix = f"EV-{compact_date}-"
    highest = 0
    if ledger_path.is_file():
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            ev_id = row.get("id") if isinstance(row, dict) else None
            if isinstance(ev_id, str) and ev_id.startswith(prefix):
                suffix = ev_id[len(prefix) :]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
    return f"{prefix}{highest + 1:03d}"


def _parse_kv_pairs(pairs: Sequence[str]) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for item in pairs:
        if "=" not in item:
            raise ValueError(f"artifact ref must use key=value syntax: {item!r}")
        key, raw_value = item.split("=", 1)
        key = key.strip()
        raw_value = raw_value.strip()
        if not key:
            raise ValueError(f"artifact ref key cannot be empty: {item!r}")
        if raw_value.isdigit():
            parsed[key] = int(raw_value)
        elif raw_value.lower() in {"true", "false"}:
            parsed[key] = raw_value.lower() == "true"
        else:
            parsed[key] = raw_value
    return parsed


def _render_detail_doc(record: dict[str, Any]) -> str:
    proven_lines = "\n".join(f"- {item}" for item in record["proven"])
    not_proven_lines = "\n".join(f"- {item}" for item in record["not_proven"])
    kf_text = ", ".join(record["kf_refs"]) if record["kf_refs"] else "None"
    artifact_json = json.dumps(
        record["artifact_refs"], ensure_ascii=False, indent=2, sort_keys=True
    )
    return (
        f"# {record['id']} — {record['track']} ({record['test_layer']} / {record['outcome']})\n\n"
        f"- Date: `{record['date']}`\n"
        f"- Task ID: `{record['task_id']}`\n"
        f"- PR: `{record['pr']}`\n"
        f"- Branch: `{record['branch']}`\n"
        f"- Commit SHA: `{record['commit_sha']}`\n"
        f"- Test Layer: `{record['test_layer']}`\n"
        f"- Outcome: `{record['outcome']}`\n"
        f"- Authorization: `{json.dumps(record['authorization'], ensure_ascii=False, sort_keys=True)}`\n"
        f"- Mutations: `{json.dumps(record['mutations'], ensure_ascii=False, sort_keys=True)}`\n"
        f"- Known Failure Refs: `{kf_text}`\n\n"
        f"## Summary\n\n"
        f"{record['summary']}\n\n"
        f"## Proven\n\n"
        f"{proven_lines}\n\n"
        f"## Not Proven\n\n"
        f"{not_proven_lines}\n\n"
        f"## Artifact & Provenance References\n\n"
        f"```json\n{artifact_json}\n```\n\n"
        f"## Details & Next Boundary\n\n"
        f"<!-- Add sanitized observations, root cause, and next safe boundary here. "
        f"Never include secrets, tokens, private IPs, MAC addresses, or local home paths. -->\n"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create and append a validated record to docs/test-evidence/index.jsonl."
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
        help="Optional ledger path (defaults to <root>/docs/test-evidence/index.jsonl).",
    )
    parser.add_argument("--id", dest="evidence_id", default=None, help="Explicit EV-YYYYMMDD-NNN ID.")
    parser.add_argument(
        "--date",
        default=None,
        help="Execution date YYYY-MM-DD (defaults to today UTC).",
    )
    parser.add_argument("--track", required=True, help="Workstream slug (e.g. t1-ota-v1.2).")
    parser.add_argument("--task-id", default="UNBOUND", help="Stage Execution Plan task ID.")
    parser.add_argument("--pr", type=int, default=None, help="PR number (if any).")
    parser.add_argument("--branch", default=None, help="Git branch (defaults to current branch).")
    parser.add_argument(
        "--commit-sha",
        default=None,
        help="Exact 40-char commit SHA (defaults to current git HEAD).",
    )
    parser.add_argument(
        "--test-layer",
        required=True,
        choices=sorted(_VALIDATOR.VALID_TEST_LAYERS),
        help="Test verification layer.",
    )
    parser.add_argument(
        "--outcome",
        required=True,
        choices=sorted(_VALIDATOR.VALID_OUTCOMES),
        help="Observed outcome.",
    )
    parser.add_argument(
        "--proven",
        action="append",
        required=True,
        help="Concrete fact proven by this run (repeatable).",
    )
    parser.add_argument(
        "--not-proven",
        action="append",
        required=True,
        help="Explicit scope NOT proven by this run (repeatable).",
    )
    parser.add_argument("--auth-id", default=None, help="Authorization ID (when applicable).")
    parser.add_argument(
        "--auth-state",
        default="none",
        choices=sorted(_VALIDATOR.VALID_AUTH_STATES),
        help="Authorization lifecycle state.",
    )
    parser.add_argument(
        "--replay-permitted",
        action="store_true",
        default=False,
        help="Mark authorization replay as permitted (forbidden for claimed/consumed).",
    )
    parser.add_argument("--mutated-t1", action="store_true", default=False)
    parser.add_argument("--mutated-usb", action="store_true", default=False)
    parser.add_argument("--mutated-board", action="store_true", default=False)
    parser.add_argument("--mutated-docker", action="store_true", default=False)
    parser.add_argument("--mutated-prod-authority", action="store_true", default=False)
    parser.add_argument(
        "--kf-ref",
        action="append",
        default=[],
        help="Related KF-xxx reference (repeatable).",
    )
    parser.add_argument(
        "--artifact-ref",
        action="append",
        default=[],
        help="Sanitized artifact/provenance ref in key=value form (repeatable).",
    )
    parser.add_argument("--summary", required=True, help="Concise 1-2 sentence takeaway.")
    parser.add_argument(
        "--detail-doc",
        default=None,
        help="Existing repo-relative markdown detail document path.",
    )
    parser.add_argument(
        "--create-detail-doc",
        default=None,
        help="Scaffold a new detail markdown page under docs/test-evidence/<track>/<YYYYMMDD>-<id>-<slug>.md.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Validate and print the JSON record without modifying any files.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.detail_doc and args.create_detail_doc:
        print(
            "TEST_EVIDENCE_RECORD_ERROR=cannot combine --detail-doc and --create-detail-doc",
            file=sys.stderr,
        )
        return 2

    root = args.root.resolve()
    ledger = (
        args.ledger.resolve()
        if args.ledger
        else root / _VALIDATOR.DEFAULT_LEDGER_RELATIVE
    )

    date_str = args.date or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    evidence_id = args.evidence_id or next_evidence_id(ledger, date_str)

    try:
        branch = args.branch or _git_output(root, "rev-parse", "--abbrev-ref", "HEAD")
        commit_sha = args.commit_sha or _git_output(root, "rev-parse", "HEAD")
        artifact_refs = _parse_kv_pairs(args.artifact_ref)
    except (subprocess.CalledProcessError, ValueError) as error:
        print(f"TEST_EVIDENCE_RECORD_ERROR={error}", file=sys.stderr)
        return 2

    detail_doc = args.detail_doc
    scaffold_path: Path | None = None
    if args.create_detail_doc:
        slug = args.create_detail_doc.strip().lower()
        if SLUG_RE.fullmatch(slug) is None:
            print(
                "TEST_EVIDENCE_RECORD_ERROR=--create-detail-doc slug must be lowercase alphanumeric/hyphen",
                file=sys.stderr,
            )
            return 2
        compact_date = date_str.replace("-", "")
        detail_doc = f"docs/test-evidence/{args.track}/{compact_date}-{evidence_id}-{slug}.md"
        scaffold_path = root / detail_doc

    record: dict[str, Any] = {
        "schema": _VALIDATOR.SCHEMA,
        "id": evidence_id,
        "date": date_str,
        "track": args.track,
        "task_id": args.task_id,
        "pr": args.pr,
        "branch": branch,
        "commit_sha": commit_sha,
        "test_layer": args.test_layer,
        "outcome": args.outcome,
        "proven": list(args.proven),
        "not_proven": list(args.not_proven),
        "authorization": {
            "id": args.auth_id,
            "state": args.auth_state,
            "replay_permitted": bool(args.replay_permitted),
        },
        "mutations": {
            "t1": bool(args.mutated_t1),
            "usb": bool(args.mutated_usb),
            "board": bool(args.mutated_board),
            "docker": bool(args.mutated_docker),
            "prod_authority": bool(args.mutated_prod_authority),
        },
        "kf_refs": list(args.kf_ref),
        "artifact_refs": artifact_refs,
        "summary": args.summary,
        "detail_doc": detail_doc,
    }

    # For --create-detail-doc, validate everything except file existence first.
    validation_root = None if scaffold_path is not None else root
    errors = _VALIDATOR.validate_record(record, root=validation_root)
    if errors:
        for error in errors:
            print(f"TEST_EVIDENCE_RECORD_ERROR={error}", file=sys.stderr)
        return 1

    # Reject duplicate IDs before mutating anything.
    if ledger.is_file():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                existing = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(existing, dict) and existing.get("id") == evidence_id:
                print(
                    f"TEST_EVIDENCE_RECORD_ERROR=duplicate evidence id {evidence_id!r}",
                    file=sys.stderr,
                )
                return 1

    serialized_line = json.dumps(
        record, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )

    if args.dry_run:
        print(serialized_line)
        return 0

    if scaffold_path is not None:
        if scaffold_path.exists():
            print(
                f"TEST_EVIDENCE_RECORD_ERROR=detail_doc already exists: {detail_doc}",
                file=sys.stderr,
            )
            return 1
        scaffold_path.parent.mkdir(parents=True, exist_ok=True)
        scaffold_path.write_text(_render_detail_doc(record), encoding="utf-8")

    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(serialized_line + "\n")

    post_check = _VALIDATOR.validate_ledger(ledger, root=root)
    if post_check["errors"]:
        for error in post_check["errors"]:
            print(f"TEST_EVIDENCE_RECORD_ERROR={error}", file=sys.stderr)
        return 1

    print(serialized_line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

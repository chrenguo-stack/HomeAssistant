#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

SCHEMA = "gh.n3w-t1-clean-reference-r2a-package/1"
PRODUCT_SOURCE_HEAD = "24382caae4a1f5d459297f86e8d18f10a848ca64"

# R2A is a historical reference package, not a consumer of current OTA changes.
FROZEN_PRODUCT_FILES = frozenset({
    "tools/n3w_t1_broker_authenticated_readiness.py",
    "tools/n3w_broker_certificate_lifecycle.py",
    "infra/n3w-t1/systemd/n3wfc4-broker-certificate-lifecycle.timer",
    "infra/n3w-t1/NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard",
})

PACKAGE_FILES = {
    "tools/n3w_t1_clean_reference_r2a.py": 0o755,
    "tools/n3w_t1_broker_authenticated_readiness.py": 0o755,
    "tools/n3w_broker_certificate_lifecycle.py": 0o755,
    "infra/n3w-t1/clean-reference/n3wfc4-broker-activation.service": 0o644,
    "infra/n3w-t1/clean-reference/n3wfc4-services-activation.service": 0o644,
    "infra/n3w-t1/clean-reference/n3wfc4-broker-certificate-lifecycle.service": 0o644,
    "infra/n3w-t1/systemd/n3wfc4-broker-certificate-lifecycle.timer": 0o644,
    "infra/n3w-t1/NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard": 0o755,
}


class R2APackageError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_package(
    repo_root: Path,
    destination: Path,
    control_plane_head: str,
) -> dict[str, object]:
    if re.fullmatch(r"[0-9a-f]{40}", control_plane_head) is None:
        raise R2APackageError("control_plane_head_invalid")
    if destination.exists() or destination.is_symlink():
        raise R2APackageError("destination_exists")
    destination.mkdir(parents=True, mode=0o700)
    records: list[dict[str, object]] = []
    try:
        for relative, mode in PACKAGE_FILES.items():
            source = repo_root / relative
            if source.is_symlink() or not source.is_file():
                raise R2APackageError(f"source_invalid:{relative}")
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if relative in FROZEN_PRODUCT_FILES:
                result = subprocess.run(
                    ("git", "--no-replace-objects", "cat-file", "blob", f"{PRODUCT_SOURCE_HEAD}:{relative}"),
                    cwd=repo_root, capture_output=True, check=False,
                )
                if result.returncode or not result.stdout:
                    raise R2APackageError(f"frozen_product_source_missing:{relative}")
                target.write_bytes(result.stdout)
            else:
                shutil.copyfile(source, target)
            os.chmod(target, mode)
            records.append(
                {
                    "path": relative,
                    "sha256": _sha256(target),
                    "size": target.stat().st_size,
                    "mode": mode,
                }
            )
        manifest = {
            "schema": SCHEMA,
            "product_source_head": PRODUCT_SOURCE_HEAD,
            "control_plane_head": control_plane_head,
            "files": sorted(records, key=lambda item: str(item["path"])),
            "production_service_start": False,
            "t1_access": False,
            "board_access": False,
        }
        manifest_path = destination / "package-manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        report = {
            "schema": SCHEMA,
            "status": "PASS",
            "product_source_head": PRODUCT_SOURCE_HEAD,
            "control_plane_head": control_plane_head,
            "file_count": len(records),
            "package_manifest_sha256": _sha256(manifest_path),
            "production_service_start": False,
            "t1_access": False,
            "board_access": False,
        }
        return report
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--destination", required=True)
    parser.add_argument("--control-plane-head", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = build_package(
            Path(os.path.abspath(args.repo_root)),
            Path(os.path.abspath(args.destination)),
            args.control_plane_head,
        )
    except (R2APackageError, OSError, ValueError) as error:
        print(
            json.dumps(
                {
                    "schema": SCHEMA,
                    "status": "STOP",
                    "reason": str(error)[:300],
                    "production_service_start": False,
                    "t1_access": False,
                    "board_access": False,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        return 2
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

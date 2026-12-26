"""Read-only offline updater inventory. A clean snapshot does not prove runtime quiescence."""

from __future__ import annotations

import argparse
import json
import os
import stat
from pathlib import Path

ROOTS = (
    "/opt/n3w-t1-core-updater",
    "/var/lib/n3w-t1-core-updater",
    "/var/lib/n3w-t1-maintenance",
    "/run/n3w/t1-ota",
    "/usr/lib/n3w-t1-ota-status",
)
UNITS = (
    "n3w-t1-ha-ota-ipc.service",
    "n3w-t1-ha-ota-ipc.socket",
    "n3w-t1-ha-recovery-startup.service",
    "n3w-t1-ha-recovery-retry.service",
    "n3w-t1-ha-recovery-retry.timer",
    "n3w-t1-updater-activate.service",
    "n3w-t1-updater-recovery.service",
    "n3w-t1-updater-recovery.timer",
    "n3w-t1-ota-status.service",
)
DROP_INS = (
    "n3wfc4-services-activation.service.d/ota-ha-recovery.conf",
    "n3wfc4-broker-activation.service.d/ota-broker-recovery.conf",
    "n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf",
    "n3wfc4-broker-certificate-lifecycle.service.d/10-runtime-status-evolution.conf",
)
UNIT_DIRS = ("/etc/systemd/system", "/run/systemd/system", "/usr/lib/systemd/system")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def audit(root: Path) -> dict:
    """Inspect names and metadata only, never following links below the supplied root."""
    found: set[str] = set()
    errors: dict[str, str] = {}

    targets = (
        set(ROOTS)
        | {f"{base}/{name}.d" for base in UNIT_DIRS for name in UNITS}
        | {f"{base}/{name}" for base in UNIT_DIRS for name in (*UNITS, *DROP_INS)}
    )

    def visit(parent: int, base: str, name: str, *, subtree: bool = False) -> None:
        path = f"{base}/{name}"
        managed = subtree or path in targets
        try:
            entry = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return
        except OSError as error:
            errors[path] = type(error).__name__
            return
        if managed:
            found.add(path)
        if not stat.S_ISDIR(entry.st_mode):
            if not managed:
                errors[path] = "unsafe_parent"
            return
        try:
            fd = os.open(name, DIR_FLAGS, dir_fd=parent)
            try:
                if not os.path.samestat(entry, os.fstat(fd)):
                    errors[path] = "directory_changed"
                    return
                if managed:
                    for child in os.listdir(fd):
                        visit(fd, path, child, subtree=True)
                else:
                    scan(fd, path)
            finally:
                os.close(fd)
        except OSError as error:
            errors[path] = type(error).__name__

    def scan(fd: int, base: str) -> None:
        prefix = base + "/"
        children = {
            path[len(prefix) :].split("/")[0]
            for path in targets
            if path.startswith(prefix)
        }
        for child in sorted(children):
            visit(fd, base, child)
        if base in UNIT_DIRS:
            for group in os.listdir(fd):
                if not group.endswith((".wants", ".requires")):
                    continue
                directory = f"{base}/{group}"
                try:
                    group_fd = os.open(group, DIR_FLAGS, dir_fd=fd)
                    try:
                        for unit in set(os.listdir(group_fd)).intersection(UNITS):
                            found.add(f"{directory}/{unit}")
                    finally:
                        os.close(group_fd)
                except OSError as error:
                    errors[directory] = type(error).__name__

    try:
        fd = os.open(root, DIR_FLAGS)
        try:
            scan(fd, "")
        finally:
            os.close(fd)
    except OSError as error:
        errors["/"] = type(error).__name__
    status = "RESIDUALS_FOUND" if found else "CLEAN"
    return {
        "status": "INDETERMINATE" if errors else status,
        "residuals": sorted(found),
        "errors": errors,
        "read_only": True,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, required=True, help="explicit offline filesystem snapshot"
    )
    result = audit(parser.parse_args(argv).root)
    print(json.dumps(result, sort_keys=True))
    return {"CLEAN": 0, "RESIDUALS_FOUND": 1, "INDETERMINATE": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())

"""Build the standalone T1 status page's Debian delivery package."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "host/greenhouse-manager/src"
PACKAGE = "n3w-t1-ota-status"
MODULES = ("t1_ota_ipc", "t1_ota_manager", "t1_ota_status_page")


def build(output: Path, source_head: str, source_date_epoch: str) -> None:
    if output.exists():
        raise ValueError("destination already exists")
    if re.fullmatch(r"[a-f0-9]{40}", source_head) is None or not source_date_epoch.isdecimal():
        raise ValueError("expected a Git commit and its numeric timestamp")

    with tempfile.TemporaryDirectory(prefix=PACKAGE) as temporary:
        root = Path(temporary)
        root.chmod(0o755)
        control = root / "DEBIAN"
        control.mkdir(mode=0o755)
        (control / "control").write_text(
            f"Package: {PACKAGE}\n"
            f"Version: 0.1.0+git{source_head[:12]}\n"
            "Architecture: all\n"
            "Maintainer: Greenhouse Monitoring System\n"
            "Depends: python3 (>= 3.11), util-linux, systemd\n"
            "Description: Independent read-only N3-W T1 OTA status page\n"
        )
        application = root / "usr/lib" / PACKAGE
        application.mkdir(mode=0o755, parents=True)
        with ZipFile(application / "status.pyz", "w") as archive:
            names = ["greenhouse_manager/__init__.py", "greenhouse_manager/runtime/__init__.py"]
            names.extend(f"greenhouse_manager/runtime/{module}.py" for module in MODULES)
            for name in names:
                archive.writestr(ZipInfo(name), (SRC / name).read_bytes(), compress_type=ZIP_DEFLATED)
            archive.writestr(
                ZipInfo("__main__.py"),
                "from greenhouse_manager.runtime.t1_ota_status_page import main\nraise SystemExit(main())\n",
                compress_type=ZIP_DEFLATED,
            )
        units = root / "lib/systemd/system"
        units.mkdir(mode=0o755, parents=True)
        unit = f"{PACKAGE}.service"
        shutil.copyfile(ROOT / "infra/n3w-t1/systemd" / unit, units / unit)
        for item in root.rglob("*"):
            item.chmod(0o755 if item.is_dir() else 0o644)
        subprocess.run(
            ["dpkg-deb", "--root-owner-group", "--build", str(root), str(output)],
            check=True, env={**os.environ, "SOURCE_DATE_EPOCH": source_date_epoch},
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source-head", required=True)
    parser.add_argument("--source-date-epoch", required=True)
    args = parser.parse_args()
    build(args.output, args.source_head, args.source_date_epoch)


if __name__ == "__main__":
    main()

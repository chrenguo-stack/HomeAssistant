#!/usr/bin/env bash
set -euo pipefail
umask 077

revision=${1:?pass the exact source commit}
mode=${2:?pass apply, status or rollback}
[[ "$revision" =~ ^[0-9a-f]{40}$ && ( "$mode" == apply || "$mode" == status || "$mode" == rollback ) ]]
test "$(git rev-parse "$revision^{commit}")" = "$revision"

py=$(command -v python3.12 || command -v python3)
test -n "$py"

stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT

git archive "$revision" -- \
  experiments/n3w_t1_updater/replace_spare_updater_bootstrap.py \
  tools/n3w_t1_core_updater_bootstrap.py \
  tools/n3w_t1_maintenance_transaction.py \
  infra/n3w-t1/systemd/n3w-t1-updater-recovery.service \
  infra/n3w-t1/systemd/n3w-t1-updater-recovery.timer |
  tar -x -C "$stage"

"$py" - "$stage" "$mode" > "$stage/replace.py" <<'PY'
import base64
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

stage = Path(sys.argv[1])
mode = sys.argv[2]

EXPECTED_SOURCE = "d9780d30e128bb0cfbd7258f1c3147d450fc92f3"
EXPECTED_ENTRY_SHA = "5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47"
EXPECTED_MANIFEST_SHA = "a352a356d7afb8f227f2e210b6a93d0689d0da86c439b870c779e81875dd8179"
EXPECTED_UNITS = {
    "n3w-t1-updater-recovery.service": "e7fb65249a61f28995fe920e60d9088af86d939892b6cbaaf2af6fd0ccbea0aa",
    "n3w-t1-updater-recovery.timer": "5227c20afc19dff89664d10bc01136d1a51d1770b919002cda264a06f8e2b4b4",
}

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as archive:
    info_main = zipfile.ZipInfo("__main__.py")
    info_main.create_system = 3
    info_main.external_attr = 0o600 << 16
    archive.writestr(info_main, (stage / "tools/n3w_t1_core_updater_bootstrap.py").read_bytes())
    info_tx = zipfile.ZipInfo("n3w_t1_maintenance_transaction.py")
    info_tx.create_system = 3
    info_tx.external_attr = 0o600 << 16
    archive.writestr(info_tx, (stage / "tools/n3w_t1_maintenance_transaction.py").read_bytes())
entry_bytes = buf.getvalue()
if sha(entry_bytes) != EXPECTED_ENTRY_SHA:
    raise SystemExit("rebuilt_entry_sha_mismatch")

files = {"ha-recovery.pyz": sha(entry_bytes)}
for name, expected in EXPECTED_UNITS.items():
    unit_bytes = (stage / "infra/n3w-t1/systemd" / name).read_bytes()
    actual = sha(unit_bytes)
    if actual != expected:
        raise SystemExit("recovery_unit_sha_mismatch")
    files[name] = actual

manifest_doc = {
    "schema": "gh.n3w-t1-updater-bootstrap-install/1",
    "source_head": EXPECTED_SOURCE,
    "files": files,
}
manifest_bytes = (json.dumps(manifest_doc, sort_keys=True, separators=(",", ":")) + "\n").encode()
if sha(manifest_bytes) != EXPECTED_MANIFEST_SHA:
    raise SystemExit("rebuilt_manifest_sha_mismatch")

module_src = (stage / "experiments/n3w_t1_updater/replace_spare_updater_bootstrap.py").read_bytes()
module_b64 = base64.b64encode(module_src).decode()
entry_b64 = base64.b64encode(entry_bytes).decode()
manifest_b64 = base64.b64encode(manifest_bytes).decode()

print("import base64, sys")
print("from types import ModuleType")
print("module = ModuleType('replace_spare_updater_bootstrap')")
print("sys.modules['replace_spare_updater_bootstrap'] = module")
print(f"exec(compile(base64.b64decode({module_b64!r}), 'replace_spare_updater_bootstrap.py', 'exec'), vars(module))")
print(f"raise SystemExit(module.main({entry_b64!r}, {manifest_b64!r}, {mode!r}, 'R9-05-SPARE-BOOTSTRAP-LOCK-REPAIR-REPLACE'))")
PY

printf 'R9-05 备用 T1 的已登记 SSH 目标或别名: '
IFS= read -r target
printf '%s\n' "$target" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'

ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 \
  -o ServerAliveInterval=15 -o ServerAliveCountMax=4 "$target" 'sudo -n /usr/bin/python3 -IB -' < "$stage/replace.py"

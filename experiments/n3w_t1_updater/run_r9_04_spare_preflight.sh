#!/usr/bin/env bash
set -euo pipefail
umask 077

revision=${1:?pass the exact source commit}
[[ "$revision" =~ ^[0-9a-f]{40}$ ]]
test "$(git rev-parse "$revision^{commit}")" = "$revision"
scripts='experiments/n3w_t1_updater'
inputs='docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing'

printf 'R9-04 备用 T1 的已登记 SSH 目标或别名: '
IFS= read -r target
printf '%s\n' "$target" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
git archive "$revision" "$scripts/inspect_spare_baseline.py" "$scripts/inspect_spare_signing_inputs.py" \
  "$scripts/inspect_r9_04_spare_preflight.py" "$inputs/manager-candidate-freeze.json" \
  "$inputs/replacement-manager-formal-signature-verification.json" | tar -x -C "$stage"

python3.12 - "$stage/$scripts" "$stage/$inputs" > "$stage/preflight.py" <<'PY'
import base64
import sys
from pathlib import Path

scripts, inputs = map(Path, sys.argv[1:])
print("import base64, json, sys\nfrom types import ModuleType")
for name in ("inspect_spare_baseline", "inspect_spare_signing_inputs", "inspect_r9_04_spare_preflight"):
    path = scripts / f"{name}.py"
    encoded = base64.b64encode(path.read_bytes()).decode()
    print(f"module = ModuleType({name!r})\nsys.modules[{name!r}] = module")
    print(f"exec(compile(base64.b64decode({encoded!r}), {path.name!r}, 'exec'), vars(module))")
names = ("manager-candidate-freeze.json", "replacement-manager-formal-signature-verification.json")
arguments = ", ".join(f"json.loads({(inputs / name).read_text()!r})" for name in names)
print(f"raise SystemExit(module.main({arguments}))")
PY
ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 "$target" \
  'sudo -n /usr/bin/python3 -IB -' < "$stage/preflight.py"

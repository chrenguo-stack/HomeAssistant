#!/usr/bin/env bash
set -euo pipefail
umask 077

revision=${1:?pass the exact source commit}
mode=${2:?pass prepare, status or diagnose}
[[ "$revision" =~ ^[0-9a-f]{40}$ && ( "$mode" == prepare || "$mode" == status || "$mode" == diagnose ) ]]
test "$(git rev-parse "$revision^{commit}")" = "$revision"
scripts='experiments/n3w_t1_updater'
inputs='docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing'

printf 'R9-05 备用 T1 的已登记 SSH 目标或别名: '
IFS= read -r target
printf '%s\n' "$target" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
git archive "$revision" -- "$scripts/inspect_spare_baseline.py" "$scripts/inspect_spare_signing_inputs.py" \
  "$scripts/inspect_r9_04_spare_preflight.py" "$scripts/apply_r9_03_spare_business_trust.py" \
  "$scripts/diagnose_r9_05_manager_ha_offer.py" \
  "$scripts/run_spare_r9_05_manager_trial.py" "$inputs/manager-candidate-freeze.json" \
  "$inputs/replacement-manager-formal-signature-verification.json" "$inputs/r9-04-spare-preflight-live.json" |
  tar -x -C "$stage"

python3.12 - "$stage/$scripts" "$stage/$inputs" "$mode" > "$stage/trial.py" <<'PY'
import base64
import sys
from pathlib import Path

scripts, inputs = map(Path, sys.argv[1:3])
print("import base64, json, sys\nfrom types import ModuleType")
for name in ("inspect_spare_baseline", "inspect_spare_signing_inputs", "inspect_r9_04_spare_preflight",
             "apply_r9_03_spare_business_trust", "diagnose_r9_05_manager_ha_offer", "run_spare_r9_05_manager_trial"):
    path = scripts / f"{name}.py"
    encoded = base64.b64encode(path.read_bytes()).decode()
    print(f"module = ModuleType({name!r})\nsys.modules[{name!r}] = module")
    print(f"exec(compile(base64.b64decode({encoded!r}), {path.name!r}, 'exec'), vars(module))")
names = ("manager-candidate-freeze.json", "replacement-manager-formal-signature-verification.json",
         "r9-04-spare-preflight-live.json")
arguments = ", ".join(f"json.loads({(inputs / name).read_text()!r})" for name in names)
print(f"raise SystemExit(module.main({arguments}, {sys.argv[3]!r}, 'R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK'))")
PY
ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 \
  -o ServerAliveInterval=15 -o ServerAliveCountMax=4 "$target" 'sudo -n /usr/bin/python3 -IB -' < "$stage/trial.py"

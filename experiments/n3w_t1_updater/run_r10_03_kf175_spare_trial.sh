#!/usr/bin/env bash
set -euo pipefail
umask 077

mode=${1:?pass sign, prepare, or status}
[[ "$mode" == sign || "$mode" == prepare || "$mode" == status ]]

repo_root=$(git rev-parse --show-toplevel)
scripts="$repo_root/experiments/n3w_t1_updater"
site_url='https://ota.hahub.top/host/s1-06-test'
key_dir="${N3W_R903_KEY_DIR:-$HOME/Desktop/HA_ESP32/OTA/ota_keys/n3w-s1-business-r903-20261206}"
out_dir="${N3W_KF175_OUT_DIR:-$HOME/Downloads/n3w-r10-03-kf175-manager-seq7}"

read_target() {
  if [[ -n "${N3W_T1_SSH_TARGET:-}" ]]; then
    target="$N3W_T1_SSH_TARGET"
  else
    printf 'R10-03 备用 T1 的已登记 SSH 目标或别名: '
    IFS= read -r target
  fi
  printf '%s\n' "$target" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
}

build_remote_payload() {
  local run_mode=$1
  local bundle_path=$2
  local dest=$3
  python3.12 - "$scripts" "$run_mode" "$bundle_path" > "$dest" <<'PY'
import base64
import json
import sys
from pathlib import Path

scripts = Path(sys.argv[1])
mode = sys.argv[2]
bundle_path = sys.argv[3]
print("import base64, json, sys\nfrom types import ModuleType")
for name in (
    "inspect_spare_baseline",
    "inspect_spare_signing_inputs",
    "apply_r9_03_spare_business_trust",
    "run_spare_r10_03_kf175_trial",
):
    path = scripts / f"{name}.py"
    encoded = base64.b64encode(path.read_bytes()).decode()
    print(f"module = ModuleType({name!r})\nsys.modules[{name!r}] = module")
    print(f"exec(compile(base64.b64decode({encoded!r}), {path.name!r}, 'exec'), vars(module))")
bundle_literal = "None" if not bundle_path else f"json.loads({Path(bundle_path).read_text(encoding='utf-8')!r})"
print(f"raise SystemExit(module.main({bundle_literal}, {mode!r}, 'R10-03-KF175-SPARE-MANAGER-SEQ7-ONE-CLICK'))")
PY
}

run_ssh() {
  local payload=$1
  ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 \
    -o ServerAliveInterval=15 -o ServerAliveCountMax=4 "$target" 'sudo -n /usr/bin/python3 -IB -' < "$payload"
}

stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT

if [[ "$mode" == sign ]]; then
  openssl3="$(brew --prefix openssl@3)/bin/openssl"
  "$openssl3" version | grep -q '^OpenSSL 3\.'
  test -f "$key_dir/signer.pem"
  test -f "$key_dir/signer-public.der"
  test ! -e "$out_dir" && test ! -L "$out_dir"
  read_target
  build_remote_payload sample "" "$stage/sample.py"
  run_ssh "$stage/sample.py" > "$stage/spare-readback.json"
  mkdir -p "$stage/current"
  curl --http1.1 -fsS --proto '=https' --max-time 30 "$site_url/index.json" -o "$stage/current/index.json"
  curl --http1.1 -fsS --proto '=https' --max-time 30 "$site_url/index.json.sig" -o "$stage/current/index.json.sig"
  gh api 'repos/chrenguo-stack/HomeAssistant/actions/artifacts/16026690159/zip' > "$stage/manager.zip"
  PYTHONPATH="$repo_root/tools:$scripts" python3.12 \
    "$scripts/build_r10_03_kf175_manager_channel.py" \
    --artifact "$stage/manager.zip" \
    --spare-receipt "$stage/spare-readback.json" \
    --private-key "$key_dir/signer.pem" \
    --public-key "$key_dir/signer-public.der" \
    --current-index-dir "$stage/current" \
    --openssl "$openssl3" \
    --output "$out_dir"
  printf 'UPLOAD_SITE_DIR=%s/site\n' "$out_dir"
  exit 0
fi

bundle_file="$out_dir/trial-bundle.json"
test -f "$bundle_file"

if [[ "$mode" == prepare ]]; then
  curl --http1.1 -fsS --proto '=https' --max-time 30 "$site_url/index.json" -o "$stage/live-index.json"
  python3.12 - "$bundle_file" "$stage/live-index.json" <<'PY'
import hashlib, json, sys
from pathlib import Path
bundle = json.loads(Path(sys.argv[1]).read_bytes())
live = Path(sys.argv[2]).read_bytes()
expected = bundle["freeze"]["index_sha256"]
actual = hashlib.sha256(live).hexdigest()
if actual != expected:
    raise SystemExit(f"STOP: live index.json sha256 mismatch (expected {expected[:12]}, got {actual[:12]}). Upload site/ first.")
print("LIVE_CHANNEL_SEQ7_INDEX_VERIFIED=PASS", file=sys.stderr)
PY
fi

read_target
build_remote_payload "$mode" "$bundle_file" "$stage/trial.py"
run_ssh "$stage/trial.py"

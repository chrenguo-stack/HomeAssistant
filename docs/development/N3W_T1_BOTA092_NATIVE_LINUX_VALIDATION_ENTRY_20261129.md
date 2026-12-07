# BOTA-09.2 native Linux validation entry (prepared, not executed)

Date: 2026-11-29. This records the replacement for the obsolete Docker python:3.11 invocation. It is not a test result, not a production executor, and has not been executed at handoff. Run from the local Anti Git checkout in Mac Terminal. The existing verified BOTA-09.1 bundle is required. If its private location differs, set BOTA091_BUNDLE before running. Do not use the original repository. No SSH to T1, no image pull, no product deployment.

```bash
(
set -e
SOURCE_HEAD=bd16b73e02b8252f4d5291a2a78af202da3b8b48
RED_HEAD=f860da6821398647670a7fc928044c61a0086bcb
REPO=$(git rev-parse --show-toplevel)
GIT_DIR_PATH=$(git rev-parse --path-format=absolute --git-common-dir)
OLD_BUNDLE="${BOTA091_BUNDLE:-$HOME/n3w-bota091-ngai7flt/bundle}"
WORKSPACE=$(mktemp -d "$HOME/n3w-bota092-native-XXXXXXXX")
case "$(git remote get-url origin)" in
  https://github.com/chrenguo-stack/HomeAssistant_Anti|https://github.com/chrenguo-stack/HomeAssistant_Anti.git|git@github.com:chrenguo-stack/HomeAssistant_Anti.git)
    ;;
  *)
    echo "STOP=WRONG_REPOSITORY"
    exit 2
    ;;
esac
git cat-file -e "$SOURCE_HEAD^{commit}"
git cat-file -e "$RED_HEAD^{commit}"
test "$(git rev-parse "$SOURCE_HEAD^")" = "$RED_HEAD"
test -f "$OLD_BUNDLE/manifest.json"
echo "WORKSPACE=$WORKSPACE"
echo "SOURCE_HEAD=$SOURCE_HEAD"
echo "PHASE=NATIVE_LINUX_TEST_ENVIRONMENT"
colima ssh -- bash -s -- "$REPO" "$GIT_DIR_PATH" "$WORKSPACE" "$OLD_BUNDLE" "$SOURCE_HEAD" "$RED_HEAD" <<'BASH'
set -euo pipefail
REPO="$1"
GIT_DIR_PATH="$2"
WORKSPACE="$3"
OLD_BUNDLE="$4"
SOURCE_HEAD="$5"
RED_HEAD="$6"
export SOURCE_HEAD WORKSPACE OLD_BUNDLE
test "$(id -u)" -ne 0
test -d "$GIT_DIR_PATH"
test -w "$WORKSPACE"
test -f "$OLD_BUNDLE/manifest.json"
python3 --version
python3 -c 'import pytest, pytest_asyncio, yaml, cryptography'
git --version
echo "NATIVE_LINUX_ENVIRONMENT=PASS"
LINUX_WORKSPACE=$(mktemp -d /tmp/n3w-bota092-XXXXXXXX)
echo "LINUX_WORKSPACE=$LINUX_WORKSPACE"
git init -q "$LINUX_WORKSPACE"
git -C "$LINUX_WORKSPACE" -c safe.directory="$REPO" -c safe.directory="$GIT_DIR_PATH" fetch --depth=2 "$GIT_DIR_PATH" "$SOURCE_HEAD"
cd "$LINUX_WORKSPACE"
git checkout --detach "$RED_HEAD"
echo "PHASE=RED_REGRESSION_REPRODUCTION"
if PYTHONPATH=tools python3 -m pytest -q tests/tools/test_n3w_t1_core_updater_broker_engine.py -k 'reboot_in_b7 and startup' > "$WORKSPACE/red-regression.log" 2>&1
then
  cat "$WORKSPACE/red-regression.log"
  echo "STOP=ORIGINAL_DEFECT_NOT_REPRODUCED"
  exit 2
else
  RC=$?
  cat "$WORKSPACE/red-regression.log"
  test "$RC" -eq 1
  grep -F 'assert [] == [True]' "$WORKSPACE/red-regression.log"
fi
echo "ORIGINAL_DEFECT_REPRODUCED=PASS"
git checkout --detach "$SOURCE_HEAD"
echo "PHASE=FOCUSED_REGRESSION"
PYTHONPATH=tools python3 -m pytest -q tests/tools/test_n3w_t1_core_updater_broker_engine.py -k 'bota092 or reboot_in_b7' | tee "$WORKSPACE/focused-regression.log"
echo "FOCUSED_REGRESSION=PASS"
echo "PHASE=FULL_UPDATER_REGRESSION"
PYTHONPATH=tools python3 -m pytest -q tests/tools/test_n3w_t1_core_updater*.py tests/tools/test_n3w_t1_broker*.py -k 'not test_u1_v2_exact_package_against_frozen_pre_u1_reference' | tee "$WORKSPACE/full-regression.log"
echo "UPDATER_REGRESSION=PASS"
echo "PHASE=SOURCE_SAFETY"
python3 tools/check_public_repository_safety.py
python3 -m unittest discover -s tools/tests
python3 -m py_compile tools/n3w_t1_core_updater*.py
echo "SOURCE_SAFETY=PASS"
echo "PHASE=EXACT_CANDIDATE_BUILD"
python3 tools/n3w_t1_core_updater_ha_recovery_deploy.py --source-head "$SOURCE_HEAD" --destination "$WORKSPACE/bundle-a"
python3 tools/n3w_t1_core_updater_ha_recovery_deploy.py --source-head "$SOURCE_HEAD" --destination "$WORKSPACE/bundle-b"
diff -qr "$WORKSPACE/bundle-a" "$WORKSPACE/bundle-b"
python3 - <<'PY'
from pathlib import Path
import hashlib
import json
import os
a = Path(os.environ["WORKSPACE"]) / "bundle-a"
old = Path(os.environ["OLD_BUNDLE"])
head = os.environ["SOURCE_HEAD"]
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
manifest = json.loads((a / "manifest.json").read_text())
assert manifest["source_head"] == head
assert len(manifest["files"]) == 13
assert {p.name for p in a.iterdir()} == set(manifest["files"]) | {"manifest.json"}
changed = []
for name, digest in sorted(manifest["files"].items()):
    assert sha(a / name) == digest
    if sha(a / name) != sha(old / name):
        changed.append(name)
        print("CHANGED_FILE=" + name)
    else:
        print("UNCHANGED_FILE=" + name)
assert changed == ["ha-recovery.pyz"], changed
print("SOURCE_HEAD=" + head)
print("PYZ_SHA256=" + sha(a / "ha-recovery.pyz"))
print("PYZ_SIZE=" + str((a / "ha-recovery.pyz").stat().st_size))
print("MANIFEST_SHA256=" + sha(a / "manifest.json"))
print("PAYLOAD_FILE_COUNT=13")
print("CHANGED_FILE_COUNT=1")
print("DETERMINISTIC_BUILD=PASS")
print("BUNDLE_INTEGRITY=PASS")
PY
python3 -I "$WORKSPACE/bundle-a/ha-recovery.pyz" --help
echo "CANDIDATE_CLI=PASS"
echo "T1_MUTATION=false"
echo "RESULT=BOTA092_LOCAL_VALIDATION_PASS"
BASH
echo "BUNDLE_DIR=$WORKSPACE/bundle-a"
echo "LOCAL_EVIDENCE_DIR=$WORKSPACE"
)
```

Interpretation: RED must fail for the expected dispatch assertion, not an import or environment failure. GREEN must pass, archive test counts and skips, confirm old bundle digest against BOTA-09.1 manifest, and keep the full logs privately. The U1 external package test is excluded as documented; Docker integration or CI-dependent skipped tests remain unverified. If Git safe-directory, shared mount, dependencies, or any other execution issue occurs, stop and diagnose. No automatic T1 deployment. This entry is a preserved unexecuted command, not an assurance that every check will pass.

# UOTA-06 · 备用 T1 独立签名试运行

2026-12-05（新加坡时间）。操作员已批准备用 T1 的冻结候选签名试运行，并授权按冻结架构确定独立签名身份。本次使用 Mac 上单独生成的 Ed25519 密钥，信任登记只用于迁移回执绑定的备用 T1。私钥是 Mac 上权限受保护的加密文件，SSH 只传独立公钥、冻结候选、签名和辅助工具。现场场景为正常签名试运行，故障注入及生产授权维持独立范围。 [实装前代及固定签名字段](20261205-UOTA-06-spare-first-migration-accepted.md) · [UOTA-01 冻结设计](../../development/N3W_T1_UPDATER_SELF_UPDATE_UOTA_01_DESIGN_20261204.md)

候选为 Actions 工件 `15860198124` 的内层原始 `recovery.zip`，版本 `0.2.0`，前代为实装的 `0.1.0`，字段按 `8dd31b…` 固定。Mac 生成限时清单并验证最终原始字节的 Ed25519 签名。宿主核对首次迁移记录、固定入口、前代和 R2 备份，并重查空闲与业务基线。它比较独立和现有业务公钥、先用受保护的暂存状态独立验签和验证坏签名拒绝，然后才登记独立公钥并落盘一次性试运行授权。现有不匹配的 Updater 信任及已有试运行授权导致停止。

签名清单有效期为一小时，本机技术授权最长十分钟，认领后独立底座按既有逻辑最多给试运行五分钟。正常路径调用原 `check-updater-release`、`arm-updater-trial`、`--check-updater-trial` 和 `--activate-updater-trial`。终态回读复核实装候选、版本水位、签名和授权摘要、实际 IPC 绑定及业务快照。认领后即使回退，版本水位和一次性授权也会保留。发生失败时，保留终态与暂存目录供独立恢复和诊断。

断网容器以归档 R2、迁移工件、冻结候选和真实 Unix IPC 实测了新辅助工具。共用公钥被拒绝，篡改签名被拒绝，独立测试签名完成正常认领与候选提交，读回 IPC 和业务基线匹配。编排测试使用 Mac 同构命令和 SSH 替身，确认传输的五个文件均为允许项，Mac 私钥保持加密且权限为 `0600`。宿主关键编排的 systemd 与业务镜像观测仍为隔离适配器，实机场景以操作员回执验收。

## 已批准的正常试运行命令

把备用 T1 已核验的 SSH 目标作为参数传入，从 Mac 执行。Mac 使用 OpenSSL 3 生成并签名，设置的口令只在本地输入。备用机独立公钥登记和候选试运行会写入现场 Updater 状态。成功时回传 `T1_STAGE` 至 `VERIFIED_COMMITTED` 及单元状态，失败时回传 `T1_STAGE` 之后的可见状态。

```bash
(
  set -euo pipefail
  umask 077
  work=$(mktemp -d)
  cd "$work"
  gh api repos/chrenguo-stack/HomeAssistant_Anti/actions/artifacts/15860198124/zip > actions-candidate.zip
  curl -fsS --proto '=https' --max-time 30 \
    'https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/76c8f6f9961cb3b9410cfa0053e8f24dad929df1/docs/test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-first-migration-accepted.md' > binding.md
  python3 -IB - <<'PY'
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import time
from zipfile import ZipFile

def checked(value, expected):
    if sha256(value).hexdigest() != expected:
        raise SystemExit("STOP: candidate or signing-input digest mismatch")

document = Path("binding.md").read_text(encoding="utf-8")
fields = json.loads(document.split("```json\n", 1)[1].split("\n```", 1)[0])
frozen_fields = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
checked(frozen_fields, "8dd31b01acd33fe3114f8d5d333f672e69dadd009eb6aa8666bfdd5af4b816fd")

transport = Path("actions-candidate.zip").read_bytes()
checked(transport, "1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce")
with ZipFile(BytesIO(transport)) as archive:
    recovery = archive.read("recovery.zip")
checked(recovery, fields["artifact_digest_sha256"])
if len(recovery) != fields["artifact_size_bytes"]:
    raise SystemExit("STOP: frozen recovery ZIP size mismatch")
with ZipFile(BytesIO(recovery)) as archive:
    binding = archive.read("manifest.json")
    checked(binding, fields["recovery_manifest_sha256"])
    manifest = json.loads(binding)
    expected_names = set(manifest["files"]) | {"manifest.json"}
    if len(archive.namelist()) != 14 or set(archive.namelist()) != expected_names:
        raise SystemExit("STOP: recovery ZIP members differ from the frozen payload")
    if manifest["source_head"] != fields["source_head"]:
        raise SystemExit("STOP: candidate source differs")
    for name, digest in manifest["files"].items():
        checked(archive.read(name), digest)
    checked(archive.read("ha-recovery.pyz"), fields["updater_pyz_sha256"])

fields["release_state"] = "APPROVED"
fields["expires_at_unix"] = int(time.time()) + 3600
unsigned = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
offer = Path("offer")
offer.mkdir(mode=0o700)
(offer / "recovery.zip").write_bytes(recovery)
(offer / "manifest.json").write_bytes(unsigned)
print(json.dumps({
    "status": "UNSIGNED_SIGNER_INPUT_READY", "offer_dir": str(offer.resolve()),
    "manifest_sha256": sha256(unsigned).hexdigest(), "expires_at_unix": fields["expires_at_unix"],
}, sort_keys=True))
PY
  t1=${1:?SSH target required}
  printf '%s\n' "$t1" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
  openssl_cli=''
  for candidate in "${UOTA06_OPENSSL:-}" /opt/homebrew/opt/openssl@3/bin/openssl \
    /usr/local/opt/openssl@3/bin/openssl "$(command -v openssl || true)"; do
    if [ -x "$candidate" ] && "$candidate" version | grep -Eq '^OpenSSL 3\.'; then
      openssl_cli=$candidate
      break
    fi
  done
  if [ -z "$openssl_cli" ]; then
    echo 'STOP: OpenSSL 3 with Ed25519 support is required on the Mac'
    exit 1
  fi

  helper_sha=36cfa9ad52722f2f0e5d1411bf1399d6a756614fff024f95cb84dd10a32273bc
  curl -fsS --proto '=https' --max-time 30 \
    'https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/9e4fe904e0f20e537bddd4eaf2d22cae5fb9b4c1/experiments/n3w_t1_updater/spare_trial_enrollment.py' \
    -o offer/spare_trial_enrollment.py
  printf '%s  %s\n' "$helper_sha" offer/spare_trial_enrollment.py | shasum -a 256 -c -

  printf '为备用 T1 专用签名私钥设置口令: '
  IFS= read -rs passphrase </dev/tty
  printf '\n再次输入口令: '
  IFS= read -rs repeat </dev/tty
  printf '\n'
  if [ -z "$passphrase" ] || [ "$passphrase" != "$repeat" ]; then
    echo 'STOP: passphrases did not match'
    exit 1
  fi
  unset repeat
  mkdir -m 0700 private
  "$openssl_cli" genpkey -algorithm ED25519 -aes-256-cbc -pass fd:3 \
    -out private/spare-updater.pem 3<<<"$passphrase"
  "$openssl_cli" pkey -in private/spare-updater.pem -passin fd:3 -pubout -outform DER \
    -out offer/updater-public.der 3<<<"$passphrase"
  "$openssl_cli" pkeyutl -sign -rawin -inkey private/spare-updater.pem -passin fd:3 \
    -in offer/manifest.json -out offer/manifest.sig 3<<<"$passphrase"
  unset passphrase
  "$openssl_cli" pkeyutl -verify -pubin -keyform DER -inkey offer/updater-public.der \
    -sigfile offer/manifest.sig -rawin -in offer/manifest.json
  test "$(wc -c < offer/manifest.sig | tr -d '[:space:]')" = 64
  public_sha=$(shasum -a 256 offer/updater-public.der | awk '{print $1}')
  manifest_sha=$(shasum -a 256 offer/manifest.json | awk '{print $1}')
  signature_sha=$(shasum -a 256 offer/manifest.sig | awk '{print $1}')
  printf 'MAC_PRIVATE_KEY=%s/private/spare-updater.pem\n' "$work"
  printf 'UPDATER_PUBLIC_SHA256=%s\nMANIFEST_SHA256=%s\n' "$public_sha" "$manifest_sha"

  remote=$(cat <<'T1'
set -euo pipefail
umask 077
test "$(id -u)" -eq 0
fingerprint=$(/usr/bin/ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256 | awk '{print $2}')
test "$fingerprint" = 'SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE'
stage=$(realpath "$(mktemp -d /var/tmp/n3w-uota06-trial.XXXXXXXX)")
echo "T1_STAGE=$stage"
cd "$stage"
tar --no-same-owner --no-same-permissions -xf - \
  manifest.json manifest.sig recovery.zip updater-public.der spare_trial_enrollment.py
printf '%s  %s\n' "$4" spare_trial_enrollment.py | sha256sum -c -
python=(/usr/bin/python3 -IB "$stage/spare_trial_enrollment.py")
launch=(/usr/bin/python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz)
"${python[@]}" prepare "$stage" "$1" "$2" "$3"
if "${launch[@]}" check-updater-release --package "$stage" --require-idle &&
   (umask 022; "${launch[@]}" arm-updater-trial --package "$stage") &&
   "${launch[@]}" --check-updater-trial &&
   "${launch[@]}" --activate-updater-trial; then
  "${python[@]}" audit "$stage"
  for unit in n3w-t1-ha-ota-ipc.service n3w-t1-ha-ota-ipc.socket n3w-t1-updater-recovery.timer; do
    printf '%s ' "$unit"
    systemctl is-active "$unit"
  done
else
  status=$?
  "${python[@]}" report "$stage" || true
  exit "$status"
fi
T1
)
  quoted=$(printf '%s' "$remote" | sed "s/'/'\\\\''/g")
  COPYFILE_DISABLE=1 tar -cf - -C offer \
    manifest.json manifest.sig recovery.zip updater-public.der spare_trial_enrollment.py |
    ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no "$t1" \
      "/bin/bash -c '$quoted' uota06 '$manifest_sha' '$signature_sha' '$public_sha' '$helper_sha'"
)
```

`TEST_EVIDENCE_IDS=EV-20261205-035`

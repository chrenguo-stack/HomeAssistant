# R9-03 · 备用 T1 的 S1 业务公钥重新登记准备

原 S1 业务私钥无可用备份。备用机目前信任的业务公钥指纹为 `a81ab2c446f9fd160c090f97e3c08af88e85e25d8302d29351c978facdfbb425`。最近的备用机只读回执核实了历史索引序号 `5` 的签名和原字节摘要，并核实了独立的 Updater 指纹。R9-03 的目标仍为 Manager 单组件，保留组合 `0.0.6` 的既有前代口径，候选组合为 `0.0.7`，首次拟发布新索引序号为 `6`。 [只读回执](artifacts/r9-03-signing/spare-readback.json) · [候选工件绑定](artifacts/r9-03-maintenance/manager-arm64-binding.json)

两份公开材料已回传并核对。当前进入原 Mac 离线签名步骤。 [现行交接](20261206-R9-03-replacement-manager-signing-handoff.md)

## 第一步，在原 Mac 上准备两份公开材料

这一步从备用 T1 只读导出已经登记的旧业务公钥，然后在 Mac 上生成一把受口令保护的新业务私钥。旧公钥用于验证历史序号 5 的索引，不需要旧私钥。新私钥和口令留在本地，回传文件只含公钥及其指纹。 [S1 登记流程](../../development/N3W_T1_OTA_HOST_SIGNER_ENROLLMENT.md)

```bash
(
  set -euo pipefail
  umask 077
  key_dir="$HOME/Desktop/HA_ESP32/OTA/ota_keys/n3w-s1-business-r903-20261206"
  openssl3="$(brew --prefix openssl@3)/bin/openssl"
  "$openssl3" version | grep -q '^OpenSSL 3\.'
  test -d "$(dirname "$key_dir")"
  test ! -e "$key_dir"
  prep_tmp=$(mktemp -d)
  trap 'rm -rf -- "$prep_tmp"' EXIT
  printf '原备用 T1 的 SSH 别名或用户@主机: '
  IFS= read -r t1_target
  printf '%s\n' "$t1_target" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
  ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 "$t1_target" \
    'sudo -n /usr/bin/python3 -IB -' > "$prep_tmp/previous.json" <<'PY'
import base64
import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path

identity = subprocess.check_output(
    ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"),
    text=True, timeout=10,
).split()
if len(identity) < 2 or identity[1] != "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE":
    raise SystemExit("STOP: spare T1 host fingerprint mismatch")
policy = Path("/var/lib/n3w-t1-core-updater/signed-releases/trust.json")
if policy.resolve(strict=True) != policy:
    raise SystemExit("STOP: trust policy path changed")
with os.fdopen(os.open(policy, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
    metadata = os.fstat(stream.fileno())
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or stat.S_IMODE(metadata.st_mode) != 0o600:
        raise SystemExit("STOP: trust policy ownership or permissions changed")
    raw = stream.read(4097)
if not raw or len(raw) > 4096:
    raise SystemExit("STOP: trust policy size invalid")
stored = json.loads(raw)
encoded = stored["public_key_der_base64"]
public = base64.b64decode(encoded, validate=True)
sha = hashlib.sha256(public).hexdigest()
if (stored["schema"] != "gh.n3w-t1-ota-release-trust/1"
        or stored["base_url"].rstrip("/") != "https://ota.hahub.top/host/s1-06-test"
        or stored["minimum_index_sequence"] != 5
        or sha != "a81ab2c446f9fd160c090f97e3c08af88e85e25d8302d29351c978facdfbb425"):
    raise SystemExit("STOP: spare T1 business trust changed")
print(json.dumps({"previous_public_key_der_base64": encoded, "previous_public_key_sha256": sha}))
PY
  mkdir -m 0700 "$key_dir"
  "$openssl3" genpkey -algorithm ED25519 -aes-256-cbc -out "$key_dir/signer.pem"
  "$openssl3" pkey -in "$key_dir/signer.pem" -pubout -outform DER -out "$key_dir/signer-public.der"
  python3.12 - "$prep_tmp/previous.json" "$key_dir/signer-public.der" "$key_dir/return-public-keys.json" <<'PY'
import base64
import hashlib
import json
import sys
from pathlib import Path

previous, replacement, output = map(Path, sys.argv[1:])
facts = json.loads(previous.read_bytes())
raw = replacement.read_bytes()
if len(raw) != 44 or raw[:12] != bytes.fromhex("302a300506032b6570032100"):
    raise SystemExit("STOP: replacement Ed25519 DER format invalid")
sha = hashlib.sha256(raw).hexdigest()
if sha in {facts["previous_public_key_sha256"],
           "90e381d5c5478adb02c18844576be430ddc143000cc1f8af7a72a156c3a72d24"}:
    raise SystemExit("STOP: replacement business key reuses an existing trust root")
facts.update(scope="SPARE_T1_MANAGER_S1_CHANNEL_ONLY", replacement_public_key_sha256=sha,
             replacement_public_key_der_base64=base64.b64encode(raw).decode("ascii"))
with output.open("x", encoding="ascii") as handle:
    json.dump(facts, handle, indent=2, sort_keys=True)
    handle.write("\n")
print("REPLACEMENT_PUBLIC_KEY_SHA256=" + sha)
print("RETURN_PUBLIC_KEYS=" + str(output))
PY
)
```

回传 `return-public-keys.json`。若 T1 只读导出遇到 SSH、sudo 或信任漂移错误，回传错误文字。脚本遇到已存在的目标目录时停止，保留目录内已有密钥。

## 后续切换草案

1. 独立核对两份 DER 和指纹。将新指纹、准确前代、冻结工件、原索引摘要、序号 6 和测试通道绑定成唯一待批准记录。签包工具以旧公钥重新验证历史索引 5，以新业务钥签发索引 6 和 Manager 发布清单。旧签名的过期状态继续保留。
2. 原 Mac 回传新签名公开材料后，独立复核序号、签名有效期、兼容性和完整原始 ARM64 工件。通过后再办理测试通道发布和备用机信任切换的授权。正式发起 Manager 升级走后续阶段门禁。
3. 现场切换前重读已接纳组合、三项镜像 ID、通道和已登记信任，在宿主现有产品 worker 锁和共享事务锁下再次核对 OTA 空闲。保留受限旧业务策略副本，以原子方式替换业务信任文件，将索引下限设为 `6`。独立的 Updater 签名信任属于另一个变更范围。复核新业务公钥可验证序号 6，序号低于门限时被拒绝。
4. 出现偏差时暂停候选放行。若需恢复旧业务策略，由批准的恢复方案保持当前序号高水位，并核对已接纳组合及发布历史，再决定如何恢复渠道。任何业务 OTA 的设备安装授权继续独立办理。

当前工作仅为上述准备和隔离验签。 [签名合同](../../development/N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md)

## 已验证的准备范围

冻结 Updater 合约和只读采样回归共 103 项通过。独立 GitHub Runner 使用精确 Manager ZIP、冻结 Updater 与两把临时 Ed25519 密钥走通换钥签包和完整镜像验签。错误旧公钥、改动批准范围、新索引被旧公钥验证以及序号 5 被新公钥策略拒绝。Mac 准备命令在隔离环境用 SSH 替身验证本地流程。不能读取旧公钥时停在生成之前，重复运行保护已有目录，返回 JSON 仅包含公钥字段。真机信任写入、发布和批准的正式签名仍待后续。 [演练作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47605090837/job/145941770384) · [绑定结果](artifacts/r9-03-signing/business-key-replacement-rehearsal.json)

`TEST_EVIDENCE_IDS=EV-20261206-012`

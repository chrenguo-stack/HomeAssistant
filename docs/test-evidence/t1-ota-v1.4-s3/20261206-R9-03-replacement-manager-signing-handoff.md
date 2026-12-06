# R9-03 · 新业务公钥的 Manager 签名交接

两份 Ed25519 DER 均已用冻结 Updater 的解析器核对格式并独立复算 SHA-256。旧公钥匹配备用 T1 的业务信任，新公钥匹配原 Mac 输出。两者与 Updater 公钥各自独立。归档仅保留公开材料。 [公开材料](artifacts/r9-03-signing/business-key-replacement-public.json) · [备用 T1 回执](artifacts/r9-03-signing/spare-readback.json)

| 项目 | 值 |
| --- | --- |
| 旧业务公钥 SHA-256 | `a81ab2c446f9fd160c090f97e3c08af88e85e25d8302d29351c978facdfbb425` |
| 新业务公钥 SHA-256 | `4cfe5eebd13a8c16e51d5bba8611e1b794ecbd8383408cd047631b444b9d417d` |
| 公开材料规范 JSON SHA-256 | `b97a12f419bf1df4b1df6a0dbc9a180498cc907e3880ce2770652572a877c0a7` |
| 签包范围规范 JSON SHA-256 | `598ab31cdc5b87385406e23ab91744d93e9a3ce90e7d50a4c9e40a1da5a7c969` |
| 候选 | Manager `fresh-dc1b3bde17ff`，原始 ARM64 工件 `15944516210`，组合 `0.0.7` |

签包范围文件绑定现行 S1 测试渠道、两个公钥指纹、历史索引 `5` 的原字节摘要、本轮索引 `6`、备用机实测前代和原始工件。冻结 Updater 已复算只升级 Manager 的计划。设备信任切换、通道发布及设备安装各自按后续授权办理。 [签包范围](artifacts/r9-03-signing/business-key-replacement-scope.json) · [双公钥演练](20261206-R9-03-business-key-replacement.md#已验证的准备范围)

## 在原 Mac 的 HomeAssistant_Anti 仓库目录执行

命令使用刚生成的本地加密私钥。命令在公钥、历史索引和工件校验通过后，才在本机提示输入一次新私钥口令。在同一次运行里，OpenSSL 使用它核对本机公钥并分别签署索引和清单。签包工具先用旧公钥核验现行序号 5 的索引签名和摘要，再用新私钥签发序号 6。云端工作区读取测试渠道仍遇到 403，因此以原 Mac 实际取回、经旧公钥验证的字节作为签包前证据。

```bash
(
  set -euo pipefail
  umask 077
  sign_repo='chrenguo-stack/HomeAssistant_Anti'
  sign_commit='fa4416936c272d3e54b9138b89ad6319fd389183'
  sign_site='https://ota.hahub.top/host/s1-06-test'
  sign_private="$HOME/Desktop/HA_ESP32/OTA/ota_keys/n3w-s1-business-r903-20261206/signer.pem"
  sign_output="$HOME/Downloads/n3w-r9-03-manager-seq6-replacement"
  sign_openssl="$(brew --prefix openssl@3)/bin/openssl"
  "$sign_openssl" version | grep -q '^OpenSSL 3\.'
  test -f "$sign_private"
  test ! -e "$sign_output" && test ! -L "$sign_output"
  sign_temp=$(mktemp -d)
  trap 'rm -rf -- "$sign_temp"' EXIT
  mkdir "$sign_temp/source" "$sign_temp/current"

  git fetch "https://github.com/$sign_repo.git" "$sign_commit"
  test "$(git rev-parse FETCH_HEAD)" = "$sign_commit"
  binding_dir='docs/test-evidence/t1-ota-v1.4-s3/artifacts'
  git archive "$sign_commit" tools \
    experiments/n3w_t1_updater/build_r9_03_manager_channel.py \
    "$binding_dir/r9-03-maintenance/manager-arm64-binding.json" \
    "$binding_dir/r9-03-signing/spare-readback.json" \
    "$binding_dir/r9-03-signing/business-key-replacement-public.json" \
    "$binding_dir/r9-03-signing/business-key-replacement-scope.json" |
    tar -x -C "$sign_temp/source"

  inputs="$sign_temp/source/$binding_dir/r9-03-signing"
  python3.12 - "$inputs/business-key-replacement-public.json" "$sign_temp" <<'PY'
import base64
import hashlib
import json
import sys
from pathlib import Path

facts_path, output = map(Path, sys.argv[1:])
facts = json.loads(facts_path.read_bytes())
for role in ("previous", "replacement"):
    raw = base64.b64decode(facts[f"{role}_public_key_der_base64"], validate=True)
    if hashlib.sha256(raw).hexdigest() != facts[f"{role}_public_key_sha256"]:
        raise SystemExit(f"{role} public key fingerprint mismatch")
    (output / f"{role}-public.der").write_bytes(raw)
PY

  curl -fsS --proto '=https' --max-time 30 "$sign_site/index.json" \
    -o "$sign_temp/current/index.json"
  curl -fsS --proto '=https' --max-time 30 "$sign_site/index.json.sig" \
    -o "$sign_temp/current/index.json.sig"
  gh api "repos/$sign_repo/actions/artifacts/15944516210/zip" \
    > "$sign_temp/manager.zip"

  PYTHONPATH="$sign_temp/source/tools" python3.12 \
    "$sign_temp/source/experiments/n3w_t1_updater/build_r9_03_manager_channel.py" \
    --artifact "$sign_temp/manager.zip" \
    --private-key "$sign_private" \
    --public-key "$sign_temp/replacement-public.der" \
    --previous-public-key "$sign_temp/previous-public.der" \
    --rotation-approval "$inputs/business-key-replacement-scope.json" \
    --current-index-dir "$sign_temp/current" \
    --openssl "$sign_openssl" \
    --output "$sign_output"
)
```

成功时终端输出 `MANAGER_CHANNEL_SIGNED_AND_VERIFIED`。请回传 `~/Downloads/n3w-r9-03-manager-seq6-replacement/return-for-verification.zip`。索引和清单有效期从签名时起算 24 小时。网站上传材料保存在同一个目录的 `site/`，待独立回验和后续发布授权。

原 Mac 首轮已通过本机公钥与历史索引校验，后续首次签名进程重新读取口令时返回 `bad decrypt`，停止在生成签名之前。改版的本地回归共 107 项通过，包含真实加密 Ed25519 钥的单次口令、两份验签、错误口令、错误公钥和无安全终端的拒绝。若收到 `STOP: signing_private_key_unlock_failed`，请先核对刚生成这把新业务私钥的口令，然后重跑同一命令。

隔离伪终端用隐藏输入验证，只出现一次口令提示，索引和清单签名均验过，捕获输出未包含口令。独立 GitHub Runner 使用原始 ARM64 ZIP、冻结 Updater 和临时加密 Ed25519 钥复跑同一流程。 [精确工件演练](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47624497475/job/146002777240) · [绑定结果](artifacts/r9-03-signing/single-prompt-signing-rehearsal.json)

## Mac 正式签名回执

原 Mac 已返回 `MANAGER_CHANNEL_SIGNED_AND_VERIFIED`。使用冻结 Updater、归档前代、精确工件、候选范围和回执有效期独立重建，序号 6 的索引原字节为 344 字节，发布清单为 3,099 字节，二者 SHA-256 与回执逐项相同。新旧公钥指纹、目标与前代 release ID、兼容性摘要和 TAR 摘要也匹配。回执的到期时间为 2026-12-07 15:55:14（新加坡时间）。

终端回执之后另行收到验证 ZIP，见下方独立验签。设备信任与发布仍按后续授权办理。 [终端回执与复算结果](artifacts/r9-03-signing/replacement-manager-mac-receipt.json)

## 正式回传 ZIP 的独立验签

收到原 Mac 的 2,709 字节验证 ZIP，SHA-256 为 `41e8c354a0dd00f1c669af5d5ce9e11b821a523b3e2dd48d5eb9c9babe8e29f0`。六项白名单文件的类型、大小和 ZIP CRC 校验通过。用归档中的新 Ed25519 公钥和从工件 `15860198124` 取得的冻结 Updater 校验器独立验证两份原始分离签名。索引序号为 `6`，候选组合为 `0.0.7`，实测前代为组合 `0.0.6`。签名中的 ARM64 TAR 长度和摘要与原工件独立回下载及冻结装载演练逐项一致。另复核兼容性原字节和回退边界。签名有效至 2026-12-07 15:55:14（新加坡时间）。 [验签报告](artifacts/r9-03-signing/replacement-manager-formal-signature-verification.json) · [原工件回下载](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47547493619/job/145759317465) · [冻结装载演练](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47624497475/job/146002777240)

上一现场回执显示备用 T1 仍登记旧业务信任。对正式序号 6 的索引用该旧公钥核对，校验器返回 `signed_release_signature_invalid`；在临时目录验证的新公钥信任策略接受同一索引。R9-03 的 Manager 签名门禁通过，正式冻结仍按设备信任和测试通道发布门禁推进。回传 ZIP 保留在操作员原 Mac 和会话附件，Git 只归档签名及原件摘要。

`TEST_EVIDENCE_IDS=EV-20261206-013,EV-20261206-014,EV-20261206-015,EV-20261206-016,EV-20261206-017`

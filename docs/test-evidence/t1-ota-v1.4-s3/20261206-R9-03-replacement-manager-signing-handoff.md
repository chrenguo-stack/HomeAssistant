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

命令使用刚生成的本地加密私钥。OpenSSL 可能多次提示同一口令。签包工具先用旧公钥核验现行序号 5 的索引签名和摘要，再用新私钥签发序号 6。云端工作区读取测试渠道仍遇到 403，因此以原 Mac 实际取回、经旧公钥验证的字节作为签包前证据。

```bash
(
  set -euo pipefail
  umask 077
  sign_repo='chrenguo-stack/HomeAssistant_Anti'
  sign_commit='d279baeb1fd9935b102a0ef0e6df1401f11c96ee'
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

  "$sign_openssl" pkey -in "$sign_private" -pubout -outform DER \
    -out "$sign_temp/local-public.der"
  cmp "$sign_temp/local-public.der" "$sign_temp/replacement-public.der"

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

隔离命令检查覆盖固定 Git 源码、精确工件 ID、公钥 DER 传递、批准范围传递和本地私钥指纹不匹配时提前停止。真实新私钥的正式签名和站点旧索引回验在原 Mac 完成。

`TEST_EVIDENCE_IDS=EV-20261206-013`

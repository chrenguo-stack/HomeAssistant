# R9-03 · Manager 单组件签名交接

已收到备用 T1 只读回执，采样时间为 2026-12-06 10:11:33（新加坡时间）。复算已接纳发布与宿主运行绑定，结果匹配。三个组件均为动态绑定，现行 Updater 为 `0.2.0`。环境输出中的 HTTPS 地址已从聊天链接还原为原网址，回执 SHA-256 按归档的规范 JSON 复算。 [备用 T1 回执](artifacts/r9-03-signing/spare-readback.json) · [冻结门禁](../../development/N3W_T1_OTA_V1_4_1_R9_03_FREEZE_CHECKLIST_20261205.md)

| 绑定项 | 本轮值 |
| --- | --- |
| 迁移范围 | Manager `fresh-051ee767a901` → `fresh-dc1b3bde17ff`，组合 `0.0.6` → `0.0.7` |
| 站点索引 | 现行高水位 `5`，同摘要签名有效且索引已过期。签名包拟用序号 `6` 和从签名时起 24 小时有效期，沿用 S1 测试口径 |
| 实测前代运行绑定 | `c02ebafb652a7d8ba57810bfd545dcffcd96bf64d2a4380da7e7ac53d7d0aaf7` |
| 目标 release ID | `14e9aef6b781c7545bafec9b4e5db720da2d0c34fb834a9e7fdab05b48baae72` |
| 候选工件 | GitHub Actions ZIP `15944516210`，见本轮精确 ARM64 构建及回验 |

签名输入保留 HA、Broker 和 Compose 运行合同。源码差异复核覆盖本轮状态与用户提示，对比实机前代源码没有数据库或生产 Compose 模板变更。S2 已接纳的 Updater 作为前置底座。隔离 Runner 使用原始 ZIP、冻结 Updater、临时 Ed25519 签名及替身序号 5 索引走完回验，错误公钥和索引变化均在调用候选私钥操作前拒绝。 [工件绑定](artifacts/r9-03-maintenance/manager-arm64-binding.json) · [验签演练](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47597994119/job/145919405871) · [演练结果](artifacts/r9-03-signing/rehearsal.json)

原 S1 业务私钥无可用备份，以下命令作为历史交接保留。当前现场先准备公钥重新登记。 [现行步骤](20261206-R9-03-business-key-replacement.md)

## 在原 S1 签名 Mac 上执行一次

命令使用原来已登录 GitHub 的 `gh`、Python 3.12、OpenSSL 3，以及原 S1 业务签名公钥 DER 和私钥。按提示输入两个文件的绝对路径。OpenSSL 如需口令会在本机提示。命令先获取并重核仍在站点上的序号 5 索引和原始 ARM64 ZIP，再生成本地签名包。

```bash
(
  set -euo pipefail
  umask 077
  sign_repo='chrenguo-stack/HomeAssistant_Anti'
  sign_commit='f244460d8850a082f77bf0b556c0851a64495811'
  sign_site='https://ota.hahub.top/host/s1-06-test'
  sign_output="$HOME/Downloads/n3w-r9-03-manager-seq6"
  sign_temp=$(mktemp -d)
  trap 'rm -rf -- "$sign_temp"' EXIT
  mkdir "$sign_temp/source" "$sign_temp/current"
  git fetch "https://github.com/$sign_repo.git" "$sign_commit"
  test "$(git rev-parse FETCH_HEAD)" = "$sign_commit"
  git archive "$sign_commit" tools \
    experiments/n3w_t1_updater/build_r9_03_manager_channel.py \
    docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing/spare-readback.json \
    docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-maintenance/manager-arm64-binding.json |
    tar -x -C "$sign_temp/source"
  gh api "repos/$sign_repo/actions/artifacts/15944516210/zip" > "$sign_temp/manager.zip"
  curl -fsS --proto '=https' --max-time 30 "$sign_site/index.json" -o "$sign_temp/current/index.json"
  curl -fsS --proto '=https' --max-time 30 "$sign_site/index.json.sig" -o "$sign_temp/current/index.json.sig"
  sign_openssl="$(command -v openssl)"
  if command -v brew >/dev/null; then
    sign_brew_openssl="$(brew --prefix openssl@3)/bin/openssl"
    if [ -x "$sign_brew_openssl" ]; then sign_openssl="$sign_brew_openssl"; fi
  fi
  printf '原 S1 业务公钥 DER 的绝对路径: '
  IFS= read -r sign_public
  printf '原 S1 业务私钥 PEM 的绝对路径: '
  IFS= read -r sign_private
  PYTHONPATH="$sign_temp/source/tools" python3.12 \
    "$sign_temp/source/experiments/n3w_t1_updater/build_r9_03_manager_channel.py" \
    --artifact "$sign_temp/manager.zip" --public-key "$sign_public" --private-key "$sign_private" \
    --current-index-dir "$sign_temp/current" --openssl "$sign_openssl" --output "$sign_output"
)
```

成功后终端输出 `MANAGER_CHANNEL_SIGNED_AND_VERIFIED`。请回传 `Downloads/n3w-r9-03-manager-seq6/return-for-verification.zip`。这个小文件只包含索引、清单、两份签名、兼容性资料和公钥。对外发布文件保存在同一目录的 `site/`，等待独立回验及后续阶段。若终端提示索引已变化，请回传错误，由工程侧更新前代和序号。

本轮停止在正式签名回件之前。收件后使用冻结验证器、本轮 Manager 原件及设备登记的公钥指纹独立回验，核对序号、有效期、资源路径、签名和工件绑定，然后按门禁完成 R9-03。 [取件与回验合同](../../development/N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md)

`TEST_EVIDENCE_IDS=EV-20261206-010,EV-20261206-011`

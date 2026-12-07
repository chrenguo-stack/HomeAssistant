# UOTA-06 · 备用 T1 只读预检

2026-12-05（新加坡时间）。UOTA-05 冻结候选为 `80e45af247bf260c2bd54e51acb7689a93d7bdeb`，候选 ZIP 为 `15860198124`。接续提交 `6b3f10729b8263443c6dbf1941d0591bb9100aac`。当前云实例没有配置 VPN 或目标私网 TCP 放行，也没有可复用的备用机 SSH 会话。S1-06 的同一备用机历史基线来自操作员回传。本次实机尚未连接。 [候选验收](20261205-UOTA-05-exact-candidate-review.md) · [S1-06 实机基线](../t1-ota-v1.4-s1/20261204-S1-06-spare-t1-https-readonly.md)

## 现场执行一次

在之前用于备用 T1 的已认证终端中执行。命令从 GitHub 读取固定提交中的采集脚本，在内存校验 SHA-256 后运行。脚本先核对备用机的已登记 SSH 主机身份，然后读取实装 PYZ、能力、OTA 服务与现有业务账本。请回传最后一行 JSON。 [采集源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a7be162f0f2fac614c7c8ebd5b7752cbc503ae90/experiments/n3w_t1_updater/inspect_spare_baseline.py)

```bash
(
  set -euo pipefail
  curl -fsS --proto '=https' --max-time 30 \
    'https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/a7be162f0f2fac614c7c8ebd5b7752cbc503ae90/experiments/n3w_t1_updater/inspect_spare_baseline.py' |
    sudo /usr/bin/python3 -IB -c '
import hashlib
import sys

source = sys.stdin.buffer.read(65537)
expected = "0d2b952a36eb09caa1964e3911cb4e6efd5ad71a9030735dc2f5536ac8a29eb5"
if len(source) > 65536 or hashlib.sha256(source).hexdigest() != expected:
    raise SystemExit("UOTA-06 collector SHA-256 mismatch")
exec(compile(source, "uota06_spare_baseline", "exec"), {"__name__": "__main__"})
'
)
```

如果备用机无法访问 GitHub，可在原 Mac 下载并校验，再通过已有 SSH 路径把脚本送入标准输入。此方式需要现场已有权限可非交互运行 `sudo`。

```bash
(
  set -euo pipefail
  printf '备用 T1 的已登记 SSH 目标或别名: '
  IFS= read -r t1_target
  printf '%s\n' "$t1_target" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
  probe_file=$(mktemp)
  trap 'rm -f "$probe_file"' EXIT
  curl -fsS --proto '=https' --max-time 30 \
    'https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/a7be162f0f2fac614c7c8ebd5b7752cbc503ae90/experiments/n3w_t1_updater/inspect_spare_baseline.py' -o "$probe_file"
  printf '%s  %s\n' '0d2b952a36eb09caa1964e3911cb4e6efd5ad71a9030735dc2f5536ac8a29eb5' "$probe_file" | shasum -a 256 -c - >&2
  ssh -o StrictHostKeyChecking=yes -o UpdateHostKeys=no "$t1_target" \
    'sudo -n /usr/bin/python3 -IB -' <"$probe_file"
)
```

## 回执判定

- `R2_MIGRATION_REQUIRED` 时保留现行 Updater，先准备与实装前代绑定的受控迁移及其授权。历史 R2 缺少试运行准备入口和 Manager 目标验收能力。
- `BASELINE_OBSERVED` 时继续核对实际 IPC 进程、业务活动事务、排队意图、已登记维护记录和安装前代。该回执用于判断准入，实机写入另需授权。
- `STOP` 时回传原 JSON。未知 Updater 摘要阻止执行其命令。主机身份不符时停止在读取 Updater 之前。

已用原构建器重建的 R2 PYZ 在本地复测实参。正确身份夹具得到 `R2_MIGRATION_REQUIRED`，错误身份在读取 Updater 前停止，未知摘要未执行。设备身份与服务的测试输入为夹具，现场服务、运行镜像、活动账本及高水位等待实机回执。

`TEST_EVIDENCE_IDS=EV-20261205-010,EV-20261205-011`

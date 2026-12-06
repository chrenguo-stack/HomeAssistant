# R9-03 · 备用 T1 签名前只读回执

在 2026-12-06（新加坡时间）准备了现场入口。使用同一台 S1/S2 备用 T1、原 Mac SSH 入口和 S1 测试下载通道。本次采样为 R9-03 签名前取数。候选正式冻结后再执行 R9-04。 [当前冻结门禁](../../development/N3W_T1_OTA_V1_4_1_R9_03_FREEZE_CHECKLIST_20261205.md)

## 在原 Mac 的终端执行一次

输入原来用于备用 T1 的 SSH 别名或 `用户@主机`。命令在 Mac 下载并校验两份固定源码，通过已有 SSH 会话配置将源码送到 T1 的标准输入。现有 `sudo` 授权需要允许该只读命令使用 `-n`。回传最后一行 JSON 即可。 [采样器源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/ed67802cc05086ccaa0726449aecfeaedec357bb/experiments/n3w_t1_updater/inspect_spare_signing_inputs.py)

```bash
(
  set -euo pipefail
  printf '备用 T1 的已登记 SSH 目标或别名: '
  IFS= read -r t1_target
  printf '%s\n' "$t1_target" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
  probe_dir=$(mktemp -d)
  trap 'rm -rf -- "$probe_dir"' EXIT
  probe_base='https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/ed67802cc05086ccaa0726449aecfeaedec357bb/experiments/n3w_t1_updater'
  curl -fsS --proto '=https' --max-time 30 "$probe_base/inspect_spare_baseline.py" -o "$probe_dir/baseline.py"
  curl -fsS --proto '=https' --max-time 30 "$probe_base/inspect_spare_signing_inputs.py" -o "$probe_dir/collector.py"
  (
    cd "$probe_dir"
    printf '%s  %s\n' '31660c97c17207f448921ba4a89eecffe070f5bdf04a1ea2563101564e62f52d' baseline.py |
      shasum -a 256 -c - >&2
    printf '%s  %s\n' 'b845daf480c91c0648401b40a5b7764d1e3ea75b2e04f2f340d552e49b516103' collector.py |
      shasum -a 256 -c - >&2
  )
  {
    printf "baseline_encoded = b'%s'\n" "$(base64 < "$probe_dir/baseline.py" | tr -d '\r\n')"
    printf "collector_encoded = b'%s'\n" "$(base64 < "$probe_dir/collector.py" | tr -d '\r\n')"
    cat <<'PY'
from base64 import b64decode
from types import ModuleType
import sys

baseline = ModuleType("inspect_spare_baseline")
sys.modules[baseline.__name__] = baseline
exec(compile(b64decode(baseline_encoded), "inspect_spare_baseline.py", "exec"), vars(baseline))
exec(compile(b64decode(collector_encoded), "inspect_spare_signing_inputs.py", "exec"),
     {"__name__": "__main__"})
PY
  } | ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 "$t1_target" \
      'sudo -n /usr/bin/python3 -IB -'
)
```

采样器先核对备用机已登记的 SSH 主机身份和冻结 Updater 槽位。它在相同的空闲业务窗口两次观察已接纳 Stack release、三组件实测 Docker 镜像、Compose 和绑定模式、信任指纹、本地序号和签名缓存。设备上只获取测试下载站点的索引及签名。冻结验签器的临时公开材料放在内存文件系统并清理。采样过程无安装、服务重启、USB 操作或发布。

## 回执怎么用

- `BASELINE_OBSERVED` 表示两次本地采样一致，且站点索引签名可核对。过期索引可用于确认已使用的序号。是否能用作签名输入仍须核对前代、组件范围、期限及通道序号。
- `CHANNEL_CHECK_PENDING` 表示本地快照已通过，站点索引签名还需在原渠道查明。回传该 JSON 后继续核对。设备策略的序号下限、已提交索引记录和保护缓存分别列出，历史数值用于对照。
- `STOP` 表示设备身份、Updater、活动事务或签名输入存在阻断。回传该 JSON，由工程侧根据原因核对。SSH 或 sudo 在 JSON 输出前拦截时，回传终端错误即可。

## 隔离验证

冻结 Updater PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` 的真实签名与前代合同通过本地测试。新采样器与现有发布合同共 103 项通过。验证覆盖过期但签名正确的站点索引、伪签名、活动事务、运行身份漂移、两次采样之间发生变动、错误备用机身份以及夹具文件逐字节保持。Cloud 从相同站点访问索引和签名被 HTTP 403 拦截，且无可用备用 T1 SSH 会话。操作命令以隔离 SSH 替身复核，正确源码字节到达标准输入，摘要篡改时在调用 SSH 前停止。本次暂待真实回执，正式签名与冻结所需输入仍未收齐。

`TEST_EVIDENCE_IDS=EV-20261206-009`

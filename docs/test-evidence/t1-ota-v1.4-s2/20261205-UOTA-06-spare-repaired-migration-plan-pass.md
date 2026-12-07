# UOTA-06 · 备用 T1 新版预检与首次迁移绑定

2026-12-05（新加坡时间）。操作员使用 Mac 校验修复迁移原件 `15907502860`、执行器、内层 ZIP 和清单。通过既有 SSH 连接向同一备用机传输并在暂存目录再次校验两个执行输入。完整 `plan` 返回新版清单下的授权输入。此回执确认只读预检通过。 [修复精确源与独立回归](20261205-UOTA-06-migration-probe-startup-repair.md)

| 授权绑定 | 现场 `plan` 回执 |
| --- | --- |
| 设备 SHA-256 | `d61b09527d29a3a32f2ce635c9fdcb911326675015bf06c1370c5f34e8454ede` |
| 开机 SHA-256 | `d800205efd9f05c30534b8f2e9e4168748d8fcbbfba803df370f8eba4c1bdc20` |
| 现场基线 SHA-256 | `5e24448e7f3c453ba0103af7c2471a3144f89e58be825ef33cabd743f8048677` |
| 新迁移清单 SHA-256 | `73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c` |
| 规范化回执 SHA-256 | `8d3f6913d28994a77811a02a51d1df1a8148bd690ffda57acd47f77dc58061d1` |

沿用操作员已批准的首次迁移范围。下面命令会改变备用 T1 的 Updater 固定入口和 OTA IPC 绑定。它先重新校验暂存工件并执行完整计划。设备、开机标记、现场基线、新清单与上表完全一致时，生成仅限本次执行的 10 分钟授权。应用入口在共享锁内再次检查并认领。签名试运行使用独立授权。

从 Mac 执行，向脚本传入已确认的 SSH 目标和本次 `T1_STAGE`。失败时保留现场暂存与持久记录，回传诊断结果再判断恢复路径。成功回执应包含 `COMMITTED`、三件文件的摘要复算、旧 IPC 与新定时器状态，以及已安装记录。已用隔离文件夹验证授权生成器在基线漂移时停止、文件模式为 `0600`，且第二次打开授权文件时拒绝覆盖。

```bash
(
  set -euo pipefail
  t1=${1:?SSH target required}
  stage=${2:?T1_STAGE required}
  printf '%s\n' "$t1" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
  printf '%s\n' "$stage" | LC_ALL=C grep -Eq '^/var/tmp/n3w-uota06\.[A-Za-z0-9]{8}$'
  ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no "$t1" "/bin/bash -s -- '$stage'" <<'T1'
set -euo pipefail
umask 077
cd "$1"
stage=$(pwd -P)
test "$stage" = "$1"
echo "T1_STAGE=$stage"

sha256sum -c <<'SHA'
77d2a55556f080685d4df24f0f0adce044474be39577c90b2ae88df16de6c697  migration.pyz
c4f6ee067c7b16d0fbb8c092ece2c545364e9d24283dee0b39478c7874967b12  migration.zip
SHA
run=(/usr/bin/python3 -I "$stage/migration.pyz"
     --package "$stage/migration.zip"
     --manifest-sha256 73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c)
"${run[@]}" plan | tee plan.apply.json

/usr/bin/python3 -IB - <<'PY'
import json
import time

expected = {
    "schema": "gh.n3w-t1-updater-first-migration-authorization/1",
    "device_sha256": "d61b09527d29a3a32f2ce635c9fdcb911326675015bf06c1370c5f34e8454ede",
    "boot_sha256": "d800205efd9f05c30534b8f2e9e4168748d8fcbbfba803df370f8eba4c1bdc20",
    "baseline_sha256": "5e24448e7f3c453ba0103af7c2471a3144f89e58be825ef33cabd743f8048677",
    "manifest_sha256": "73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c",
}
with open("plan.apply.json", encoding="utf-8") as file:
    observed = json.load(file)
if observed != expected:
    raise SystemExit("STOP: fresh plan differs from the accepted spare T1 receipt")
expected["expires_at_unix"] = int(time.time()) + 600
with open("migration-authorization.json", "x", encoding="utf-8") as file:
    json.dump(expected, file, sort_keys=True, separators=(",", ":"))
PY

journal=/var/lib/n3w-t1-core-updater/updater-migration.json
if (umask 022; "${run[@]}" apply --authorization "$stage/migration-authorization.json") | tee apply.json; then
  cat "$journal"
else
  status=$?
  if [ -f "$journal" ]; then cat "$journal"; fi
  exit "$status"
fi

sha256sum -c <<'SHA'
5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26  /opt/n3w-t1-core-updater/ha-recovery.pyz
4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c  /opt/n3w-t1-core-updater/releases/0.1.0/ha-recovery.pyz
5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28  /opt/n3w-t1-core-updater/r2-original/ha-recovery.pyz
SHA

for unit in n3w-t1-ha-ota-ipc.service n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer n3w-t1-updater-recovery.timer; do
  printf '%s ' "$unit"
  systemctl is-active "$unit"
done
for unit in n3w-t1-updater-recovery.service n3w-t1-updater-recovery.timer; do
  printf '%s ' "$unit"
  systemctl is-enabled "$unit"
done
cat /var/lib/n3w-t1-core-updater/updater-installed.json
T1
)
```

`TEST_EVIDENCE_IDS=EV-20261205-032`

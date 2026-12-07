# UOTA-06 · 备用 T1 R2 实装回执与迁移门禁

2026-12-05 00:47:17（新加坡时间），操作员从备用 T1 回传只读 JSON。原输出按有序键、紧凑 JSON 和 UTF-8 计算 SHA-256 为 `1a59c893856eec218daeca19fe0d84149a3bc347a6efca40550f47a362f92fe8`。采集器源提交 `a7be162f0f2fac614c7c8ebd5b7752cbc503ae90`。已冻结的 UOTA-05 候选源提交 `80e45af247bf260c2bd54e51acb7689a93d7bdeb`，候选 ZIP `15860198124`。 [原采样入口](20261205-UOTA-06-spare-readonly-entry.md) · [候选验收](20261205-UOTA-05-exact-candidate-review.md)

## 现场回执

| 观察项 | 结果 |
| --- | --- |
| 备用机身份与开机标记 | `MATCH`，boot ID SHA-256 `d800205efd9f05c30534b8f2e9e4168748d8fcbbfba803df370f8eba4c1bdc20`。 |
| 实装 Updater 与 IPC | 固定入口及实际 IPC 运行槽均绑定归档 R2，PYZ SHA-256 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。IPC service 和 socket 为 active，旧恢复 retry timer 为 active。 |
| 自更新前置 | Manager 恢复能力存在，Manager 目标验收能力与试运行准备均不可用。自更新四个登记文件均未安装，独立恢复 service/timer 均为 `not-found`。 |
| 事务 | 活动账本为空，无产品排队意图，无额外已登记维护记录。Manager V2、Broker 均为 `COMMITTED`，旧 Manager 账本为空，HA 账本保留 `ROLLED_BACK`。 |
| 三组件 | 均运行 `linux/arm64`。Manager `fresh-051ee767a901`，HA `2026.10.4-5881590f`，Broker `2.1.2-3184566d`。三个实测镜像 ID 与 S1-06 终态记录完全相同。 [S1-06 现场终态](../t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md#ha-一键升级及终态) |

当前结论为 `R2_MIGRATION_REQUIRED`。实测空闲是回执采样时的状态。UOTA-05 候选的实际试运行、故障回退、受控中断及业务回读仍待现场验收。

## 迁移路径与下一项只读核对

2026-12-05 01:02:25（新加坡时间）的现场补充采样已完成，12 个文件全部匹配。后续以最新回执确定首次迁移范围。 [最新现场回执](20261205-UOTA-06-spare-payload-match-and-migration-scope.md)

- 用 R2 自己的构建器重建 `0a70f10298f5ed333744d45dabfc0615bba74db7`。归档 R2、已验证的实验前代 `a69df434ad706eabfb69784292d391d8ff76eb8f` 和冻结候选的 12 个非 PYZ 文件逐字节一致。8 个是 systemd 单元和守卫，4 个是 Compose 与 HA 监控配套文件。现场文件须另行核对。
- 直接把 R2 作为自动试运行前代会卡在回退门禁。隔离执行最终启动器的原健康检查，R2 的 Manager 恢复能力通过，随后在目标验收能力请求上失败。恢复检查也使用同一能力门禁，因此 R2 作为首次迁移的独立保全点，自动试运行则必须使用另行核验的兼容前代。
- 首次迁移先绑定同一设备、当前前代、已验证兼容前代、独立底座、单次授权及回退材料。先持久化 R2 原件和可逆恢复路径，再安装兼容前代与固定引导层，复核实际 IPC、旧业务及三组件身份后才接续签名试运行。首次迁移失败时恢复已保全的 R2。进入签名试运行后，故障回到已验证兼容前代。
- `a69df434` 的通过范围是隔离验证。现场兼容前代还须绑定最终采用的准备入口，且重验当前的持久化及信任门禁。UOTA-05 的实验签名用途限定在隔离验证，备用 T1 的签名与授权另行登记。现有工具的普通恢复安装入口会拒绝不同的已装文件，首次迁移写入方案须单独审阅。

下一步在已核实的备用 T1 终端再次只读采样，回传 `non_pyz_payload` 字段及同一行 JSON。`MATCH` 同时要求原字节和与安装校验相同的文件权限。任一 `DIFFERENT`、`MISSING` 或 `UNVERIFIED` 都需先核对，确认现场与归档吻合后再限定迁移的写入范围。

```bash
(
  set -euo pipefail
  curl -fsS --proto '=https' --max-time 30 \
    'https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/940c22e4ce6945eb06e47f5ccd04e058f0af77ae/experiments/n3w_t1_updater/inspect_spare_baseline.py' |
    sudo /usr/bin/python3 -IB -c '
import hashlib
import sys

source = sys.stdin.buffer.read(65537)
if hashlib.sha256(source).hexdigest() != "31660c97c17207f448921ba4a89eecffe070f5bdf04a1ea2563101564e62f52d":
    raise SystemExit("UOTA-06 collector SHA-256 mismatch")
exec(compile(source, "uota06_spare_baseline", "exec"), {"__name__": "__main__"})
'
)
```

用冻结候选原件在断网容器中构造 12 个文件，验证完全匹配、文件权限漂移、字节差异、文件缺失和符号链接分别得到预期结果。备用机的 12 个文件仍待现场回执。 [采样源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/940c22e4ce6945eb06e47f5ccd04e058f0af77ae/experiments/n3w_t1_updater/inspect_spare_baseline.py)

`TEST_EVIDENCE_IDS=EV-20261205-012,EV-20261205-013`

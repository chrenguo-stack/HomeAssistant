# UOTA-06 · 备用 T1 首次迁移提交与试运行绑定

2026-12-05（新加坡时间）。操作员从 Mac 在同一备用 T1 执行已批准的首次迁移。修复执行器源为 `b56285dc6229dc8a8e21b10326e2c68db9e85e04`，Actions 工件 `15907502860`。重新运行的 `plan` 与已归档的新版现场回执完全一致。规范化迁移回执 SHA-256 为 `258f1b4ebc8dcdf0fe02ff35211c08ca256b675bb0834207f807ab7d467d5dff`。 [现场预检与批准范围](20261205-UOTA-06-spare-repaired-migration-plan-pass.md)

| 首次迁移判据 | 现场结果 |
| --- | --- |
| 终态和一次性授权 | `apply` 返回 `COMMITTED`，持久迁移日志为同一终态。授权 SHA-256 `20b57bc2c2881910a2835dbcb0e704509d7e7aca3e0a99e8a0a60e28170d7fe6` 已消费。 |
| 设备、开机和业务基线 | 设备 `d61b09527d29a3a32f2ce635c9fdcb911326675015bf06c1370c5f34e8454ede`，开机 `d800205efd9f05c30534b8f2e9e4168748d8fcbbfba803df370f8eba4c1bdc20`，业务基线 `5e24448e7f3c453ba0103af7c2471a3144f89e58be825ef33cabd743f8048677`，均与本次 `plan` 一致。精确执行器在提交前重验业务快照，其中包含四份账本文件的摘要和三组件运行镜像绑定。 |
| 迁移清单 | `73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c`。 |
| 固定入口、前代槽位和 R2 保全 | 三项摘要均为 `OK`。固定入口 `5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26`，槽位 `0.1.0` 为 `4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c`，保全 R2 为 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。 |
| OTA IPC 和恢复调度 | 原 IPC service/socket 与遗留 retry timer 均为 `active`。独立 Updater 恢复 service/timer 均为 `enabled`，独立 timer 为 `active`。精确执行器在提交前核对实际 IPC 进程、其继承的监听 FD、Manager UID 状态回执及三个启动守卫。 |
| 已安装记录 | `updater_version=0.1.0`，`highest_accepted_version=0.1.0`，已安装摘要与槽位匹配。 |

首次迁移已通过备用 T1 现场验收。首次迁移的实际受控中断和冻结候选的回退目前有断网隔离证据。UOTA-06 仍需冻结候选的实机签名试运行验收。

## 冻结候选签名输入

冻结候选使用 UOTA-05 的原始工件 `15860198124`，其内层 `recovery.zip` 为 989,597 字节。此次离线回验复算原始 ZIP 和清单、核对候选 PYZ及 checker 摘要，并重新验证历史实验签名。13 个候选载荷均通过验证，12 个普通配套文件与已验收的兼容前代包逐字节一致。签名时的前代绑定采用本次实机已接受的 `0.1.0` 和对应 PYZ 摘要。 [UOTA-05 原件与历史验签](20261205-UOTA-05-exact-candidate-review.md)

以下是固定字段。规范化 JSON SHA-256 为 `8dd31b01acd33fe3114f8d5d333f672e69dadd009eb6aa8666bfdd5af4b816fd`。获准的独立 Updater 签名方需赋予本次限时 `expires_at_unix`，设置 `release_state=APPROVED`，并对最终 `manifest.json` 原始字节生成 64 字节独立 Ed25519 签名 `manifest.sig`。实机验签使用经批准的 Updater 公钥，公钥须与业务 OTA 签名域分开。历史实验签名的用途保持为隔离证据。

```json
{
  "artifact_digest_sha256": "a68b2f6a572b8287a07318e18fb69a3633ed70e66528c40bc5d6975aa2820f1b",
  "artifact_id": 15860198124,
  "artifact_name": "n3w-t1-updater-lab",
  "artifact_size_bytes": 989597,
  "capabilities": [
    "HA_IMAGE_UPGRADE_V1",
    "MANAGER_RECOVERY_GUARD_V2",
    "MANAGER_TARGET_ACCEPTANCE_V1",
    "SINGLE_COMPONENT_RELEASE_V1",
    "STACK_RELEASE_V1",
    "STACK_ROLLBACK_V1"
  ],
  "checker_sha256": "bb67e82034af25f75be2e220298d909ed0167dbe33b5a781d9bd4c68058fe010",
  "checker_version": "0.1.0",
  "predecessor": {
    "updater_pyz_sha256": "4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c",
    "updater_version": "0.1.0"
  },
  "recovery_manifest_sha256": "814cdeb50697cb488f3b47bb3e4903d3729bf9b05e7d36c5440b98754f31d6cf",
  "schema": "gh.n3w-t1-core-updater-release/1",
  "source_head": "80e45af247bf260c2bd54e51acb7689a93d7bdeb",
  "supported_stack_release_schemas": [
    "gh.n3w-t1-core-stack-release/1"
  ],
  "supported_target_schemas": [
    "gh.n3w-t1-core-updater-manager-target/1",
    "gh.n3w-t1-core-updater-target/2",
    "gh.n3w-t1-ota-approved-manifest/1"
  ],
  "supported_transaction_schemas": [
    "gh.n3w-t1-core-updater-broker-transaction/1",
    "gh.n3w-t1-core-updater-homeassistant-usb-transaction/1",
    "gh.n3w-t1-core-updater-transaction/1",
    "gh.n3w-t1-core-updater-transaction/2"
  ],
  "updater_pyz_sha256": "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05",
  "updater_version": "0.2.0"
}
```

签名后的 `manifest.json`、`manifest.sig` 与原始 `recovery.zip` 组成离线试运行包。现场信任登记及试运行授权分别按获准范围执行。试运行授权绑定最终清单摘要、已实装前代摘要和时限。正式认领将为 `0.2.0` 抬升水位，失败回退仍保留水位与授权认领。选择实机场景时按该不可重放边界安排。

`TEST_EVIDENCE_IDS=EV-20261205-033,EV-20261205-034`

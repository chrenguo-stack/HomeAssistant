# UOTA-06 · 备用 T1 签名试运行验收

2026-12-05（新加坡时间），操作员在 Mac 验证独立 Ed25519 签名后，通过 SSH 在同一备用 T1 执行已批准的正常试运行。首次迁移与试运行分别授权。现场最终回执为 `VERIFIED_COMMITTED`。 [首次迁移](20261205-UOTA-06-spare-first-migration-accepted.md) · [批准范围与精确命令](20261205-UOTA-06-authorized-spare-signed-trial.md)

| 判据 | 现场回执 |
| --- | --- |
| 独立签名与坏签名拒绝 | Mac 验签通过，登记的 Updater 公钥 DER 摘要为 `90e381d5c5478adb02c18844576be430ddc143000cc1f8af7a72a156c3a72d24`。宿主坏签名探测返回 `REJECTED`，随后使用原签名完成只读检查。 |
| 冻结工件与限时清单 | `check=PASS`，维护空闲。来源为 `80e45af247bf260c2bd54e51acb7689a93d7bdeb`，原始 Actions 工件 `15860198124`，内层恢复 ZIP 摘要 `a68b2f6a572b8287a07318e18fb69a3633ed70e66528c40bc5d6975aa2820f1b`。本次签名清单摘要 `448ae132ae3ff6f36f25b6a29e21b3347cd346c1b351d1ea5b962da8b53580ff` 与登记、检查和终态记录相同。 |
| 一次性授权 | 准备记录与已提交激活事务均绑定 `7615e63531d8287137ff6ca0b2836f2120bb0c7bb0ed061a480c735dd76501d7`。现场完成 `TRIAL_ARMED`、`TRIAL`、`COMMITTED`，授权已消费。 |
| 已接受和实际装载 | 终态读回的已接受记录、候选槽位、已安装记录和实际 IPC 均绑定 `0.2.0`，PYZ 摘要 `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05`。最高已接受版本为 `0.2.0`，`recovery_required=false`。 |
| 业务基线与服务 | 开机摘要和业务基线与首次迁移回执一致。最终审计在共享业务锁内核对四份业务账本及三个运行镜像绑定，并复核实际 IPC 进程身份；业务基线和 IPC 均为 `MATCH`。旧 IPC service/socket 与独立 Updater 恢复 timer 均为 `active`。 |

本条实机证据覆盖正常签名试运行和坏签名拒绝。中断、候选无法启动及回退仍由精确隔离证据覆盖。实机断电、主动触发实际回退和生产放行继续保留待验。签名清单、分离签名及公钥原件已补归档并独立复验。 [原件复验 EV-20261205-038](20261205-UOTA-06-spare-field-signature-verification.md)

以下为去除现场路径的操作员回执。以键排序、紧凑分隔符及一个末尾换行序列化，SHA-256 为 `21462e72150a3edc6e14d5c174c2e4d3b0b0cde6d079997589830455751bdd8c`。

```json
{
  "mac_signature_verification": "Signature Verified Successfully",
  "helper_transfer_verification": "OK",
  "preparation": {
    "authorization_sha256": "7615e63531d8287137ff6ca0b2836f2120bb0c7bb0ed061a480c735dd76501d7",
    "bad_signature": "REJECTED",
    "baseline_sha256": "5e24448e7f3c453ba0103af7c2471a3144f89e58be825ef33cabd743f8048677",
    "boot_sha256": "d800205efd9f05c30534b8f2e9e4168748d8fcbbfba803df370f8eba4c1bdc20",
    "manifest_sha256": "448ae132ae3ff6f36f25b6a29e21b3347cd346c1b351d1ea5b962da8b53580ff",
    "phase": "TRIAL_PREPARED",
    "updater_key_sha256": "90e381d5c5478adb02c18844576be430ddc143000cc1f8af7a72a156c3a72d24"
  },
  "check": {
    "artifact_digest_sha256": "a68b2f6a572b8287a07318e18fb69a3633ed70e66528c40bc5d6975aa2820f1b",
    "artifact_id": 15860198124,
    "checker_version": "0.1.0",
    "maintenance_idle": true,
    "manifest_sha256": "448ae132ae3ff6f36f25b6a29e21b3347cd346c1b351d1ea5b962da8b53580ff",
    "source_head": "80e45af247bf260c2bd54e51acb7689a93d7bdeb",
    "status": "PASS",
    "updater_pyz_sha256": "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05",
    "updater_version": "0.2.0"
  },
  "arm": {
    "status": "TRIAL_ARMED",
    "updater_version": "0.2.0"
  },
  "trial": {
    "phase": "TRIAL",
    "updater_pyz_sha256": "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05",
    "updater_version": "0.2.0"
  },
  "commit": {
    "phase": "COMMITTED",
    "recovery_required": false
  },
  "inspection": {
    "activation": {
      "accepted": {
        "pyz_sha256": "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05",
        "version": "0.2.0"
      },
      "phase": "COMMITTED",
      "schema": "gh.n3w-t1-core-updater-activation/1",
      "transaction": {
        "authorization_sha256": "7615e63531d8287137ff6ca0b2836f2120bb0c7bb0ed061a480c735dd76501d7",
        "boot_sha256": "d800205efd9f05c30534b8f2e9e4168748d8fcbbfba803df370f8eba4c1bdc20",
        "candidate": {
          "pyz_sha256": "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05",
          "version": "0.2.0"
        },
        "deadline_monotonic": 163240,
        "manifest_sha256": "448ae132ae3ff6f36f25b6a29e21b3347cd346c1b351d1ea5b962da8b53580ff"
      }
    },
    "installed": {
      "highest_accepted_version": "0.2.0",
      "schema": "gh.n3w-t1-core-updater-installed/1",
      "updater_pyz_sha256": "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05",
      "updater_version": "0.2.0"
    },
    "preparation": {
      "authorization_sha256": "7615e63531d8287137ff6ca0b2836f2120bb0c7bb0ed061a480c735dd76501d7",
      "bad_signature": "REJECTED",
      "baseline_sha256": "5e24448e7f3c453ba0103af7c2471a3144f89e58be825ef33cabd743f8048677",
      "boot_sha256": "d800205efd9f05c30534b8f2e9e4168748d8fcbbfba803df370f8eba4c1bdc20",
      "manifest_sha256": "448ae132ae3ff6f36f25b6a29e21b3347cd346c1b351d1ea5b962da8b53580ff",
      "phase": "TRIAL_PREPARED",
      "updater_key_sha256": "90e381d5c5478adb02c18844576be430ddc143000cc1f8af7a72a156c3a72d24"
    }
  },
  "audit": {
    "business_baseline": "MATCH",
    "ipc": "MATCH",
    "phase": "VERIFIED_COMMITTED"
  },
  "units": {
    "n3w-t1-ha-ota-ipc.service": "active",
    "n3w-t1-ha-ota-ipc.socket": "active",
    "n3w-t1-updater-recovery.timer": "active"
  }
}
```

`TEST_EVIDENCE_IDS=EV-20261205-036`

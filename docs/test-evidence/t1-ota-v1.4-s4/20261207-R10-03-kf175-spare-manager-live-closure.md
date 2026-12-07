# R10-03 · 备用 T1 实机 Manager `0.0.7 → 0.0.8` 升级与 `KF-175` 现场闭环报告

2026-12-07（新加坡时间）。在用户明确授权下，使用正式主仓 `chrenguo-stack/HomeAssistant` `main`（`2574a367174126c79046ae30d078fdb2a92c6fea`）原生 ARM64 产出的 Manager 候选工件 `16026690159`（内置 `c4d1ba1` 单笔事务状态隔离修复），通过 S1 测试通道序号 `7` 在备用 T1 上经真实 Home Assistant 设备页完成一次一键升级（`0.0.7 → 0.0.8`），实机验证 **`R10_03_KF175_COMMITTED_HEALTHY`**，正式关闭 **`KF-175`（OPEN → GUARDED）**。

## 1. 现场用户界面与实机验收结论

- **HA「系统更新状态」实际页面显示（操作员现场确认）**：
  `Manager 升级成功（当前运行 fresh-2574a3671741）`
- **关键 UX 验收点**：彻底**不再掺杂**历史 Home Assistant 失败记录、Broker 历史记录与 `USB 可安全拔除` 提示；同时实机验证了新版 Manager 与备用机现存 Updater `0.2.0`（`/4` 协议）向下兼容回退链路。
- **同伴组件与业务健康**：Home Assistant（`2026.10.4-5881590f`）与 Broker（`2.1.2-3184566d`）运行镜像 ID 全程零漂移；`mqtt_authenticated={homeassistant: true, manager: true}`，`homeassistant_http_status=401`。

## 2. 精确工件与备机新基线绑定

| 项目 | 精确值 |
| --- | --- |
| 备用 T1 身份 | `SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`（`spare_identity: MATCH`，`boot_id_sha256: d800205e...`） |
| 授权 ID 与状态 | `R10-03-KF175-SPARE-MANAGER-SEQ7-ONE-CLICK`（**已消费，不可重放**） |
| 正式主仓源提交与工件 | `2574a367174126c79046ae30d078fdb2a92c6fea` · Artifact `16026690159`（ZIP SHA-256 `7aefb075...`） |
| 测试渠道与索引序号 | `https://ota.hahub.top/host/s1-06-test/` · 序号 `7`（`index_sha256: 8452cee5...`，`manifest_sha256: 120d8b76...`） |
| 新已接纳组合 | `stack_version: 0.0.8`，`accepted_release_id: f136c5f9b263e19b93abc9f6e855ab2f32349069ffc92a8f69ae9f1c6a8e078e` |
| 新运行绑定摘要 | `runtime_binding_sha256: dd5cdbfb722ccaa866a3bb500b37acf961ca8f6b2e8d64be7f8a46bcf9043642` |
| 运行中 Manager | `local/greenhouse-manager:fresh-2574a3671741`（`sha256:79b3778e20dfc6449ba6f4d787736840ef235498ec69f0b75351a083233a6905`） |
| 运行中 Home Assistant | `local/n3w-homeassistant:2026.10.4-5881590f`（`sha256:31bc185b...`，零漂移） |
| 运行中 Broker | `local/n3w-mosquitto:2.1.2-3184566d`（`sha256:df265f1e...`，零漂移） |
| 固定启动器与 Updater 槽位 | 固定入口 `5d021fdcde...`；槽位 `0.2.0`（`3f3d275d...`，`COMMITTED`） |
| 脱敏原始回执 | [r10-03-kf175-spare-manager-seq7-live.json](artifacts/r10-03-kf175-spare-manager-seq7-live.json) |

## 3. 边界与下一步

- 本次实机升级严格限定于备用 T1 与 S1 测试渠道，未改动生产权威清单 `infra/n3w-t1/production/t1-core-stack-current.json`，未触碰生产 T1。
- 现已满足全部前置条件，可进入 **`R10-04`（生产权威清单与发布包准备）**。

`TEST_EVIDENCE_IDS=EV-20261207-010`

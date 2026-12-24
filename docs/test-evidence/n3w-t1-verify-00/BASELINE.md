# N3-W T1-VERIFY-00　整改候选与验收证据审计

REVIEW_ONLY · 非生产审阅 · 以 GitHub 2026-12-23 的提交和 Actions 快照为准。仅核对仓库、版本、差异、台账和 Actions。未执行产品测试、部署、合并、设备访问或授权变更。

**结论**　四批均有可追溯成果。0 是必要前置，A/B/C 涉及实现，D 仅汇总。13 项均登记，其中 11 项有对应代码路径，2 项列作契约或限制。独立签收数为 0。可以固定版本开展分项复核，暂缓合并及交付。下表全部开放、未合并。#848/#849 为平行草稿，不得拼入 AGY 候选。

## 1　可复核的版本链

整改前 main 为 [b9df0c826b0b2c2c2d3ec55d7a71637b874a510b](https://github.com/chrenguo-stack/HomeAssistant/commit/b9df0c826b0b2c2c2d3ec55d7a71637b874a510b)（#847）。[V2.0 原稿](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/REMEDIATION.md) 所在提交 [03bd06e131bcfe7e6270e4e8ef41e971c0316b42](https://github.com/chrenguo-stack/HomeAssistant/commit/03bd06e131bcfe7e6270e4e8ef41e971c0316b42) 在 main 上只增加文档和台账。与 #850 首提交 [fffb5a18263047e8f9051c8ccee6dda96066e42d](https://github.com/chrenguo-stack/HomeAssistant/commit/fffb5a18263047e8f9051c8ccee6dda96066e42d) 同父、不同提交，两边 13 个改动文件的 blob SHA 逐一相等。原稿不在 AGY 的直接祖先链中。main 到 D 前进 21 个提交、净变更 63 个路径，其中 49 个位于 docs 外。C 到 D 只改问题表、台账和交接报告。代码复核固定 C，档案固定 D。涉及 SHA、打包或配置的证明单独核验。

|PR|批次|分支|目标|HEAD|提交数 / 文件数|
|---|---|---|---|---|---|
|[#848](https://github.com/chrenguo-stack/HomeAssistant/pull/848) | 旧草稿 | fix/n3w-t1-fix-a-03bd06e1 | main | [9f1d240b6f0023ef4ba208bcf1c0d8c4a2350566](https://github.com/chrenguo-stack/HomeAssistant/commit/9f1d240b6f0023ef4ba208bcf1c0d8c4a2350566) | 16 / 43|
|[#849](https://github.com/chrenguo-stack/HomeAssistant/pull/849) | 旧草稿 | fix/n3w-t1-fix-b-9f1d240b | fix/n3w-t1-fix-a-03bd06e1 | [a2e90cdb902a138b977a706bccdbf1a1e96b875d](https://github.com/chrenguo-stack/HomeAssistant/commit/a2e90cdb902a138b977a706bccdbf1a1e96b875d) | 9 / 19|
|[#850](https://github.com/chrenguo-stack/HomeAssistant/pull/850) | 0 | feat/n3w-t1-fix-0-prereqs | main | [76e427da7e81840eda5c46d64dc38310a6f42e7d](https://github.com/chrenguo-stack/HomeAssistant/commit/76e427da7e81840eda5c46d64dc38310a6f42e7d) | 4 / 21|
|[#851](https://github.com/chrenguo-stack/HomeAssistant/pull/851) | A | feat/n3w-t1-fix-a-slim | feat/n3w-t1-fix-0-prereqs | [dfd3b01983e6fac7d0f7302d2886302993c11b9a](https://github.com/chrenguo-stack/HomeAssistant/commit/dfd3b01983e6fac7d0f7302d2886302993c11b9a) | 4 / 22|
|[#852](https://github.com/chrenguo-stack/HomeAssistant/pull/852) | B | feat/n3w-t1-fix-b | feat/n3w-t1-fix-a-slim | [561962e4c3e55f5cb4ea9b1240efc69b05721f9f](https://github.com/chrenguo-stack/HomeAssistant/commit/561962e4c3e55f5cb4ea9b1240efc69b05721f9f) | 6 / 12|
|[#853](https://github.com/chrenguo-stack/HomeAssistant/pull/853) | C | feat/n3w-t1-fix-c | feat/n3w-t1-fix-b | [ded732f921ac992e6a3686ae464fba1df9fb4acf](https://github.com/chrenguo-stack/HomeAssistant/commit/ded732f921ac992e6a3686ae464fba1df9fb4acf) | 6 / 12|
|[#854](https://github.com/chrenguo-stack/HomeAssistant/pull/854) | D | feat/n3w-t1-fix-d | feat/n3w-t1-fix-c | [8969e5998e52eb9b57f78d044e8c5fd7403b32d5](https://github.com/chrenguo-stack/HomeAssistant/commit/8969e5998e52eb9b57f78d044e8c5fd7403b32d5) | 1 / 3|

#850 目标为 main，其余 AGY PR 的 base SHA 逐一等于上一行 AGY HEAD。已核对五个远端分支尖端。若改目标、合并、重排或重新打包，重新核对差异和 CI。零份 GitHub 正式 review 记录，不能推断仓库外审批状态。

## 2　台账与实跑证据

[原登记](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md) · [原台账](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/index.jsonl) · [D 登记](https://github.com/chrenguo-stack/HomeAssistant/blob/8969e5998e52eb9b57f78d044e8c5fd7403b32d5/docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md) · [D 台账](https://github.com/chrenguo-stack/HomeAssistant/blob/8969e5998e52eb9b57f78d044e8c5fd7403b32d5/docs/test-evidence/index.jsonl) · [AGY 验收及交接](https://github.com/chrenguo-stack/HomeAssistant/blob/8969e5998e52eb9b57f78d044e8c5fd7403b32d5/docs/test-evidence/n3w-t1-fix-d/ACCEPTANCE_AND_LIVE_HANDOFF.md)

D 的 422 行以原稿 417 行原文开头。十份原报告均含 AGY 意见。T1 旧 KF-188 → KF-201，EV-20261222-011/012/013 → 053/054/055。原号归 N3-L。014–055 共 42 条仅供复现，早期测试来源跨多个版本，不能视为同一 main 的失败对照。

以下 EV 前缀均为 EV-20261223-。五条记录层级均为 contract，pr 字段为空。按分支、提交和追加差异定位。计数来自执行方摘要，未见逐例原始输出与完整环境锁定，批间重叠不相加。

|批次|EV|实际登记的被测提交|记录结果|至该 PR HEAD 的变化|
|---|---|---|---|---|
0 | 002 | [3114a78e3603a66ef1a5df17b871cc97ee8392ef](https://github.com/chrenguo-stack/HomeAssistant/commit/3114a78e3603a66ef1a5df17b871cc97ee8392ef) | 175 通过，含冻结输入 e8b2669d | 台账
A | 003 | [b5010a80c771a8539cec9865b8ffd5182c8fd9f2](https://github.com/chrenguo-stack/HomeAssistant/commit/b5010a80c771a8539cec9865b8ffd5182c8fd9f2) | 208 通过，1 跳过 | 台账
B | 004 | [b8c662d2e1f1eda204414620d00753fbc4d906b4](https://github.com/chrenguo-stack/HomeAssistant/commit/b8c662d2e1f1eda204414620d00753fbc4d906b4) | 413 通过 | 台账和 R2A 工作流
C | 005 | [6c2387c5fb9c6270703f7ad5ca4ee0dbcb790b05](https://github.com/chrenguo-stack/HomeAssistant/commit/6c2387c5fb9c6270703f7ad5ca4ee0dbcb790b05) | 211 通过 | 台账和测试换行
D | 006 | [ded732f921ac992e6a3686ae464fba1df9fb4acf](https://github.com/chrenguo-stack/HomeAssistant/commit/ded732f921ac992e6a3686ae464fba1df9fb4acf) | Manager 156 + Tools 586，1 跳过，另报 ruff、安全与台账通过 | 三份文档/记录

A、D 跳过 T1_BROKER_LAB。D 报告称 11 + 15 套，未列完整命令及用例列表。未见新旧同输入逐项对照、对应的运行镜像与配置摘要、各故障前后状态和回退结果。执行方汇总与下列 Actions 分开计证。

### Actions 实际状态

按五个 HEAD 查询 pull_request 事件，共 95 个运行，按最新尝试的作业结论统计，成功数含 scope。详见附录。未取得分支保护配置，不据此判定 required checks 齐备。

|PR|运行数|作业成功|失败|跳过|
|---|---|---|---|---|
|[#850](https://github.com/chrenguo-stack/HomeAssistant/pull/850) | 17 | 17 | 0 | 19|
|[#851](https://github.com/chrenguo-stack/HomeAssistant/pull/851) | 29 | 49 | 0 | 5|
|[#852](https://github.com/chrenguo-stack/HomeAssistant/pull/852) | 19 | 20 | 0 | 19|
|[#853](https://github.com/chrenguo-stack/HomeAssistant/pull/853) | 19 | 31 | 1 | 6|
|[#854](https://github.com/chrenguo-stack/HomeAssistant/pull/854) | 11 | 11 | 0 | 14|

- #853 的 [51361568209](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568209) 仍失败。[作业 158685508622](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568209/job/158685508622) 步骤 7–10 完成 Manager ARM64 构建、构造检查、组装和上传，步骤 11 使用刚上传的 17675267617，报 “None of the provided artifact IDs were found”。步骤 12–18 和下游验证跳过，缺外部镜像、Broker TLS、部署身份、HA MQTT、三镜像清单和回读证明。两份同名上传摘要不同，不能按名称选择，也不能据此判定内容损坏或归因偶发网络。#851 的 [51345754227](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754227) 完成三镜像及回读，源码较早。C 的 bootstrap payload 成功也不能补足此项。
- #853 的 Manager [51361568197](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568197) 日志含 681 passed, 2 skipped。另核实隔离 Broker 矩阵 [51361568180](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568180)、DynSec [51361568233](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568233)、真实 Mosquitto 与 HA 容器退役 [51361568272](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568272) 作业执行成功。通用集成不足以证明特定 OTA 回执重发、默认 ACL 全矩阵或 HA 离线六实体样本。#854 的 11 个成功运行中 Manager test、退役、DynSec、私有 Mosquitto 均跳过。
- 工作流有实质变化。#850 将冻结 S20 与后继输入隔离，历史 payload 限手动触发。保护旧授权具有合理性。#851 引入 N3W_T1_FACTORY_PUBLIC_POLICY 变量，正式值和覆盖范围待核。#852 将 R2A 旧源一致性步骤及控制包改为手动，[51357055947](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055947) 仅 source-test 通过。旧草稿 EV-038 曾报失败。应核对现候选的等效控制包验证，不能把跳过记作恢复。未触发历史生产流程。HA exact-binding 在 0/A/B/C 所见作业均跳过，需按 manifest 和目标版本判断适用性。

### 平行证据冲突

[#849 台账](https://github.com/chrenguo-stack/HomeAssistant/blob/a2e90cdb902a138b977a706bccdbf1a1e96b875d/docs/test-evidence/index.jsonl) 002–039 与 AGY 的 002–006 存在五个同号异义记录。引用必须带仓库提交和轨道，禁止直接拼接。旧 A 独立分支 review/n3w-t1-fix-a-evidence-f77ef95b 的 [691df15a 报告](https://github.com/chrenguo-stack/HomeAssistant/blob/691df15a4062e144ab9600f76675d484ea2bf28a/docs/test-evidence/n3w-t1-fix-a/ACCEPTANCE.md)、review/n3w-t1-fix-a-compat-9f1d240b 的 [76b65d81 兼容复核](https://github.com/chrenguo-stack/HomeAssistant/blob/76b65d811d4c292a1ba73ec1142b1c8a69c88e43/docs/test-evidence/n3w-t1-fix-a/ACCEPTANCE.md) 仅供历史对照。

旧 B 的 EV-031 绑定 602bc82a6018a6ad46192f33e66c6a55a3ed4c9e，最终探锁后、execv 前杀死激活进程仍观察到候选运行。[旧探针](https://github.com/chrenguo-stack/HomeAssistant/blob/a2e90cdb902a138b977a706bccdbf1a1e96b875d/docs/test-evidence/n3w-t1-fix-b/check_exec_gap.py) 依赖的 test_ipc_switch_process_output 未出现在 C 对应测试文件。现有新增 KF-199 测试模拟 SWITCHING 且恢复者持锁，断言选择前代。两个场景不同。旧 FAIL 不能直接判给新实现，当前也无充分反证，列为优先阻断项。

## 3　逐项覆盖和缺口

统一暂列 ⚪ 证据不足，尚未进行分项独立复验。表中是候选改动定位及必须补核的条件，不作产品缺陷定性。

|KF|批次|代码或决策入口|尚需证明|
|---|---|---|---|
|201|0/A|[n3w_t1_core_updater_ha_recovery_deploy.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/tools/n3w_t1_core_updater_ha_recovery_deploy.py)、[n3w_t1_f4_activation_host.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/tools/n3w_t1_f4_activation_host.py)|无旧卷、双程序错位和缺件拒绝、冷启三项读回、登记中断重试、迁移保留身份|
|190|A|[service_identity_plan.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/host/greenhouse-manager/src/greenhouse_manager/runtime/service_identity_plan.py)、[fresh_broker.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/host/greenhouse-manager/src/greenhouse_manager/bootstrap/fresh_broker.py)|默认角色逐主题收发和清理、拒绝越权与保留命令、丢回执重发只执行一次、失败撤权|
|199|B|[n3w_t1_core_updater_bootstrap.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/tools/n3w_t1_core_updater_bootstrap.py)|fork、探锁前后、VERIFYING 后及 exec 前终止，实测进程标记，错误执行 0 次、正常 1 次|
|200|B|[n3w_t1_core_updater_v2_state.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/tools/n3w_t1_core_updater_v2_state.py)、启动器|常驻与新 IPC、缺失/不可读/漂移均无授权消费，补回后只接纳一次，旧机兼容|
|189|B|[90-n3wfc4-broker-ingress-guard](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/infra/n3w-t1/NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard)、重试单元|真实 systemd 和 NetworkManager，维护结束无新事件、人工取消、认证延迟、重复故障|
|191|B|[n3w_broker_certificate_lifecycle.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/tools/n3w_broker_certificate_lifecycle.py)|150 秒及 45 秒预留与 180 秒服务上限，慢回退、过期旧证书、OTA 互斥|
|192|C|[mqtt_service.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/host/greenhouse-manager/src/greenhouse_manager/runtime/mqtt_service.py)、[n3w_simplified_isolated_mqtt_service.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/host/greenhouse-manager/src/greenhouse_manager/runtime/n3w_simplified_isolated_mqtt_service.py)|暂停在途发布、重连重启、跨节点与重配，在线 6→0 且无复活或误删|
|193|C|尽力交付契约，未见专项闭环|受理后退出、断线、队满可观测，下一周期刷新、拒绝旧值，不波及告警、控制、OTA、历史|
|194|C|[n3w_canonical_ingress.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/host/greenhouse-manager/src/greenhouse_manager/runtime/n3w_canonical_ingress.py)|直连中继、游标损坏、跨启动、迁移降版、异常退出、独立乱序语义和 WAL 峰值|
|195|C|HA 原生清理，未见专项闭环|原样本离线退役重连、设备归属与历史、重配、无需手删及待确认提示，残留须单独审议|
|196|C|[ha_update.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/host/greenhouse-manager/src/greenhouse_manager/runtime/ha_update.py)|版本矩阵、旧按钮、重连、宿主队列及 128 条上限提示|
|197|C|[n3w_t1_core_updater_ha_backup.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/tools/n3w_t1_core_updater_ha_backup.py)|受控配置与实际挂载、子挂载、外置引用、WAL、隔离恢复完整性和历史读回，不能只看文本扫描|
|198|C|[n3w_t1_core_updater_ha_usb_state.py](https://github.com/chrenguo-stack/HomeAssistant/blob/ded732f921ac992e6a3686ae464fba1df9fb4acf/tools/n3w_t1_core_updater_ha_usb_state.py)|32 补全、33 拒绝之外，介质更换、字段不匹配、中断重入零改账|

AGY 将 193/195 写为“评审接受限制”。V2.0 支持周期遥测尽力交付，仍规定异常验证。离线残留另需实际影响与接受决定。现有材料不足以代为接受。暂不增加持久队列或特权清理代理。

## 4　后续执行方案

1. VERIFY-01 用 main、0、A、C 分离前置影响并检查最终兼容。先核云端 Linux .venv、项目依赖、Docker Compose、隔离 Mosquitto DynSec、HA 及 ARM64 Buildx，采用临时卷与测试身份。保留历史输入，记录命令、版本、工件和正反例。
2. VERIFY-02 用 A→B→C，Linux 真实子进程和文件锁、隔离 TLS、服务故障模拟。优先重建执行窗口探针。模拟与真实服务分列。
3. VERIFY-03 用 B→C，独立 SQLite 和 WAL 副本、隔离 HA 与 Broker、模拟介质。复核 N3-L 双库停写、回退保护及共用 MQTT 行为。
4. VERIFY-04 用 C 对 D 台账，逐项核对全链路及独立回归。补齐三镜像摘要、回读、同源配置、目录交换、存量迁移中断续办、各组件回退和 Updater 自更新证据。空白安装与存量迁移分开签收。
5. VERIFY-05 汇总新增风险及交付意见。备用机冷启、真实 USB、物理断电、24–72 小时稳态和回退空间峰值均无本候选充分证据。按文件系统分列 WAL、日志、解包、快照、余量、inode、CPU、内存、重启与恢复时间。实际设备和生产操作未获授权。每批单独归档后等待确认。

## 附录 A　AGY 全部提交（各 PR 从旧到新）

### [#850](https://github.com/chrenguo-stack/HomeAssistant/pull/850)

- [fffb5a18263047e8f9051c8ccee6dda96066e42d](https://github.com/chrenguo-stack/HomeAssistant/commit/fffb5a18263047e8f9051c8ccee6dda96066e42d)　docs(review): finalize N3-W T1 remediation V2.0 and reconcile historical review IDs
- [0d50e90676ff40c397441c834822b48597499f07](https://github.com/chrenguo-stack/HomeAssistant/commit/0d50e90676ff40c397441c834822b48597499f07)　KF-201: separate successor ARM64 state audit from frozen S20 production authority
- [3114a78e3603a66ef1a5df17b871cc97ee8392ef](https://github.com/chrenguo-stack/HomeAssistant/commit/3114a78e3603a66ef1a5df17b871cc97ee8392ef)　KF-201: bind optional N3-L data to Manager recovery and Broker observation scope
- [76e427da7e81840eda5c46d64dc38310a6f42e7d](https://github.com/chrenguo-stack/HomeAssistant/commit/76e427da7e81840eda5c46d64dc38310a6f42e7d)　docs(evidence): record EV-20261223-002 for T1-FIX-0 prereq split verification

### [#851](https://github.com/chrenguo-stack/HomeAssistant/pull/851)

- [b24c3507ea8c7fee93582c50d2a41cc6a62c5c6e](https://github.com/chrenguo-stack/HomeAssistant/commit/b24c3507ea8c7fee93582c50d2a41cc6a62c5c6e)　KF-190: default exact OTA ACLs, MQTT5 retainAsPublished, and one-shot idempotent role sync
- [1185f7d3064893bfd449dfd884133447a3e8962a](https://github.com/chrenguo-stack/HomeAssistant/commit/1185f7d3064893bfd449dfd884133447a3e8962a)　KF-201: distinct factory PYZ packaging, F4/F5 OTA assembly, and reboot verification
- [b5010a80c771a8539cec9865b8ffd5182c8fd9f2](https://github.com/chrenguo-stack/HomeAssistant/commit/b5010a80c771a8539cec9865b8ffd5182c8fd9f2)　test(t1-fix-a): align mock reason_code, SubscribeOptions.QoS, and DynSec FakeTransport
- [dfd3b01983e6fac7d0f7302d2886302993c11b9a](https://github.com/chrenguo-stack/HomeAssistant/commit/dfd3b01983e6fac7d0f7302d2886302993c11b9a)　docs(evidence): record EV-20261223-003 for slimmed T1-FIX-A verification

### [#852](https://github.com/chrenguo-stack/HomeAssistant/pull/852)

- [b1e807633ad0d62cf0fa9b5b19e9fa10aa5b0a6c](https://github.com/chrenguo-stack/HomeAssistant/commit/b1e807633ad0d62cf0fa9b5b19e9fa10aa5b0a6c)　KF-199, KF-200: add dedicated updater-switch.lock and verify accepted slot availability
- [54701839d96e909853c228a22335dbc51ca311ed](https://github.com/chrenguo-stack/HomeAssistant/commit/54701839d96e909853c228a22335dbc51ca311ed)　KF-189: recover guard-stopped application services via /run marker and existing systemd gates
- [cc637b37b26bbecb8b3c1217bf03c492f7175057](https://github.com/chrenguo-stack/HomeAssistant/commit/cc637b37b26bbecb8b3c1217bf03c492f7175057)　KF-191: add bounded monotonic TLS readiness wait to broker certificate renewal and rollback
- [b8c662d2e1f1eda204414620d00753fbc4d906b4](https://github.com/chrenguo-stack/HomeAssistant/commit/b8c662d2e1f1eda204414620d00753fbc4d906b4)　test(t1-fix-b): fix ready_switch 6-tuple unpacking in KF-199/KF-200 tests
- [0eb2fe3ac29195455ab40a63dc38fd577de04b8a](https://github.com/chrenguo-stack/HomeAssistant/commit/0eb2fe3ac29195455ab40a63dc38fd577de04b8a)　docs(evidence): record EV-20261223-004 for Stage 3 T1-FIX-B verification
- [561962e4c3e55f5cb4ea9b1240efc69b05721f9f](https://github.com/chrenguo-stack/HomeAssistant/commit/561962e4c3e55f5cb4ea9b1240efc69b05721f9f)　ci(t1-fix-b): isolate historical S0-exact R2A control check to workflow_dispatch

### [#853](https://github.com/chrenguo-stack/HomeAssistant/pull/853)

- [86aa88ced310f9e1540683ceb8ef20f8e8b7e32e](https://github.com/chrenguo-stack/HomeAssistant/commit/86aa88ced310f9e1540683ceb8ef20f8e8b7e32e)　KF-192: serialize per-node telemetry/discovery publishing with retirement cleanup
- [7bab40e6ab6f961ae1196b66a914370016b7eb15](https://github.com/chrenguo-stack/HomeAssistant/commit/7bab40e6ab6f961ae1196b66a914370016b7eb15)　KF-194: trim n3w_replay_seen per node to recent 64-sequence window inside canonical ingress
- [ab65fcb860b059df044a207653adce574268c3ba](https://github.com/chrenguo-stack/HomeAssistant/commit/ab65fcb860b059df044a207653adce574268c3ba)　KF-196, KF-197, KF-198: gate install button on update_available, tighten HA backup fail-closed checks, and fix 32nd USB capacity completion
- [6c2387c5fb9c6270703f7ad5ca4ee0dbcb790b05](https://github.com/chrenguo-stack/HomeAssistant/commit/6c2387c5fb9c6270703f7ad5ca4ee0dbcb790b05)　test(t1-fix-c): fix Path import, class name, new_transaction call, and revoke step in new tests
- [0c6b44a790b4d1289c60aa429b4f56f60477d000](https://github.com/chrenguo-stack/HomeAssistant/commit/0c6b44a790b4d1289c60aa429b4f56f60477d000)　docs(evidence): record EV-20261223-005 for Stage 4 T1-FIX-C verification
- [ded732f921ac992e6a3686ae464fba1df9fb4acf](https://github.com/chrenguo-stack/HomeAssistant/commit/ded732f921ac992e6a3686ae464fba1df9fb4acf)　style(t1-fix-c): wrap long lines in KF-194 canonical ingress test

### [#854](https://github.com/chrenguo-stack/HomeAssistant/pull/854)

- [8969e5998e52eb9b57f78d044e8c5fd7403b32d5](https://github.com/chrenguo-stack/HomeAssistant/commit/8969e5998e52eb9b57f78d044e8c5fd7403b32d5)　docs(t1-fix-d): add consolidated cloud acceptance, KF status sync and spare T1 handoff

## 附录 B　原始报告及 AGY 审议

- [docs/test-evidence/n3w-t1-review/20261222-t1-02-startup-recovery.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-02-startup-recovery.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-03-broker.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-03-broker.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-04-manager.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-04-manager.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-05-home-assistant.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-05-home-assistant.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-06-ota.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-06-ota.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-07-ha-usb.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-07-ha-usb.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-08-updater.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-08-updater.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-09-cross.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-09-cross.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-10-delivery.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-10-delivery.md)
- [docs/test-evidence/n3w-t1-review/20261222-t1-software-ota-review.md](https://github.com/chrenguo-stack/HomeAssistant/blob/03bd06e131bcfe7e6270e4e8ef41e971c0316b42/docs/test-evidence/n3w-t1-review/20261222-t1-software-ota-review.md)

## 附录 C　抽查的交付工件元数据

GitHub 返回的归档摘要，未下载或验证内部字节。短期制品可能过期。

|运行|工件 ID|名称|SHA-256|
|---|---|---|---|
|[51345754227](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754227) | 17668556768 | n3w-t1-manager-ota-candidate-dfd3b01983e6fac7d0f7302d2886302993c11b9a | sha256:347327c89f5acd2d62b4364b4d3d9bcb834b54dd39bccbfcdf2d899c5139ebce|
|[51345754227](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754227) | 17667118513 | n3w-t1-fresh-exact-arm64-dfd3b01983e6fac7d0f7302d2886302993c11b9a | sha256:aa8ff52c3f0adffb62d21c2586ba3ac2ba782c86d52b70bd800b5a0c7f66e318|
|[51345754239](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754239) | 17666449026 | n3w-t1-f4-control-package-dfd3b01983e6fac7d0f7302d2886302993c11b9a | sha256:e1d7a240a032b3f4ec919287cf5d4da7a2b8f5a69bca8c5031d4e2c5939ac732|
|[51345754239](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754239) | 17665934775 | n3w-t1-f4-reboot-successor-control-dfd3b01983e6fac7d0f7302d2886302993c11b9a | sha256:2d8c113854abd1824a01069f6e090495acc5b4845ae6e69473005da78dcabca6|
|[51345754187](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754187) | 17668114020 | n3w-t1-fresh-bootstrap-deployable-dfd3b01983e6fac7d0f7302d2886302993c11b9a | sha256:87663382a76c26cf3e3e6ee687c6b68b63fc68aa5ccecd096c356039f6f272a9|
|[51357055944](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055944) | 17673595295 | n3w-t1-f4-control-package-561962e4c3e55f5cb4ea9b1240efc69b05721f9f | sha256:699674061e7ae61b67295f46a83757859399b5a1c9ed80109d9bbb778f92637c|
|[51357055944](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055944) | 17671408976 | n3w-t1-f4-reboot-successor-control-561962e4c3e55f5cb4ea9b1240efc69b05721f9f | sha256:fdc29899f6c21836f469d0e19498c244022ecf72495ffc61dccf4d6612178c8b|
|[51357055957](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055957) | 17672679165 | n3w-t1-fresh-bootstrap-deployable-561962e4c3e55f5cb4ea9b1240efc69b05721f9f | sha256:e64021383cb3acf4887e82dcf03257ff8dc05aa32f48a19155f1c30a5bde8b44|
|[51361568209](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568209) | 17675267617 | n3w-t1-manager-ota-candidate-ded732f921ac992e6a3686ae464fba1df9fb4acf | sha256:5cc3fc97a68a7dbb7ebf34d4bba250f4ec6e1f611fb80ff932277ea192093a49|
|[51361568209](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568209) | 17674842896 | n3w-t1-manager-ota-candidate-ded732f921ac992e6a3686ae464fba1df9fb4acf | sha256:84823ae5f6e003c6473565c1ebb22211cbf75cd86ca6f1a30a96c7a9208291c1|
|[51361568247](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568247) | 17673679545 | n3w-t1-fresh-bootstrap-deployable-ded732f921ac992e6a3686ae464fba1df9fb4acf | sha256:5807247a29a858fbb9ccaaac040112bd03e6b9271fe92ac204ae75a8c09befca|

## 附录 D　运行与作业快照

### [#850](https://github.com/chrenguo-stack/HomeAssistant/pull/850)

|运行|工作流|成功作业|跳过作业|失败作业|
|---|---|---|---|---|
|[51343299962](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299962) | N3W T1 Core Updater Manager A-to-B CI | source | exact-manager-slice, pre-u1-v2-simulation, kf144-manager-successor-package | —|
|[51343299731](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299731) | N3W T1 HA bootstrap isolated CI | isolated-runtime | — | —|
|[51343299652](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299652) | M2 node auth board lab CI | scope | esp32-c6-board-targets, validate | —|
|[51343299874](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299874) | H3 N2 Stage2B3 Pairing Runtime CI | scope | isolated-runtime | —|
|[51343299678](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299678) | M2 node auth native board lab CI | scope | native-board-lab | —|
|[51343299710](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299710) | N3W CI fast source and exact closure contract | contract | — | —|
|[51343299788](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299788) | M2 manager runtime secret ownership CI | scope | ownership-gate | —|
|[51343299601](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299601) | greenhouse-manager CI | scope | test, n3w-phase3-cross-language | —|
|[51343299949](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299949) | M0 vertical slice CI | scope | simulator-unit, compose-integration | —|
|[51343299873](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299873) | C-07 node retirement CI | scope | isolated-retirement | —|
|[51343299741](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299741) | M2 private Mosquitto CI | scope | private-mosquitto | —|
|[51343299813](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299813) | N3W T1 production stack staging payload CI | successor-isolation | payload | —|
|[51343299975](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299975) | Public repository safety CI | tracked-content-safety | — | —|
|[51343299690](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299690) | M2 Dynamic Security CI | scope | fresh-bootstrap-contract, dynsec-integration | —|
|[51343299723](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299723) | M2 node auth isolated lab CI | scope | isolated-broker-matrix | —|
|[51343299759](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299759) | N3W T1 production Manager state binding CI | contract | — | —|
|[51343299760](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51343299760) | N3W T1 Core Updater Home Assistant 2026.10.4 target binding CI | source | exact-binding | —|

### [#851](https://github.com/chrenguo-stack/HomeAssistant/pull/851)

|运行|工作流|成功作业|跳过作业|失败作业|
|---|---|---|---|---|
|[51345754302](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754302) | N3W T1 Core Updater Home Assistant 2026.10.4 target binding CI | source | exact-binding | —|
|[51345754399](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754399) | C-07 node retirement CI | scope, isolated-retirement | — | —|
|[51345754227](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754227) | N3W T1 fresh install exact ARM64 CI | exact-three-image, verify-uploaded-artifact | — | —|
|[51345754295](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754295) | H0 H1 initialization and portable restore CI | focused-contract | — | —|
|[51345754270](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754270) | N3W T1 F4 activation source CI | f4-source-contract | — | —|
|[51345754379](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754379) | N3W T1 S20 real service handoff CI | volume-lifecycle, tls-readiness, source | — | —|
|[51345754398](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754398) | N3W T1 F5 V2 source CI | r3-source, r2-source, r1-foundations, mqtt-nondisruptive-regression | — | —|
|[51345754387](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754387) | M2 private Mosquitto CI | scope, private-mosquitto | — | —|
|[51345754258](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754258) | N3W T1 Core Updater Manager A-to-B CI | source | exact-manager-slice, kf144-manager-successor-package, pre-u1-v2-simulation | —|
|[51345754220](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754220) | Public repository safety CI | tracked-content-safety | — | —|
|[51345754183](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754183) | C-06 history replay host-only CI | host-only | — | —|
|[51345754288](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754288) | Project roadmap V0.7 and C-07 identity semantics | focused-contract | — | —|
|[51345754349](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754349) | N3W T1 golden master source CI | source-contract | — | —|
|[51345754307](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754307) | N3W T1 fresh install host-only CI | full-fresh-host-model | — | —|
|[51345754239](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754239) | N3W T1 F4 exact control package | exact-f4-reboot-successor-control, exact-f4-package | — | —|
|[51345754329](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754329) | N3W T1 Core Stack current authority CI | authority-consistency | — | —|
|[51345754197](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754197) | N3W R10 E03 Manager successor refresh live source CI | live-executor-source | — | —|
|[51345754405](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754405) | N3W CI fast source and exact closure contract | contract | — | —|
|[51345754418](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754418) | H3 N2 Stage2B3 Pairing Runtime CI | scope, isolated-runtime | — | —|
|[51345754265](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754265) | N3W T1 production Manager state binding CI | contract | — | —|
|[51345754277](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754277) | M2 manager runtime secret ownership CI | scope, ownership-gate | — | —|
|[51345754208](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754208) | M2 node auth isolated lab CI | scope, isolated-broker-matrix | — | —|
|[51345754234](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754234) | M0 vertical slice CI | scope, compose-integration, simulator-unit | — | —|
|[51345754214](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754214) | M2 Dynamic Security CI | scope, dynsec-integration, fresh-bootstrap-contract | — | —|
|[51345754244](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754244) | M2 node auth native board lab CI | scope, native-board-lab | — | —|
|[51345754165](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754165) | greenhouse-manager CI | scope, test | n3w-phase3-cross-language | —|
|[51345754202](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754202) | N3W T1 HA bootstrap isolated CI | isolated-runtime | — | —|
|[51345754192](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754192) | M2 node auth board lab CI | scope, validate, esp32-c6-board-targets | — | —|
|[51345754187](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754187) | N3W T1 fresh bootstrap deployable payload CI | deployable-payload | — | —|

### [#852](https://github.com/chrenguo-stack/HomeAssistant/pull/852)

|运行|工作流|成功作业|跳过作业|失败作业|
|---|---|---|---|---|
|[51357056222](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357056222) | N3W T1 Core Updater Home Assistant 2026.10.4 target binding CI | source | exact-binding | —|
|[51357055803](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055803) | N3W T1 Core Updater Manager A-to-B CI | source | exact-manager-slice, kf144-manager-successor-package, pre-u1-v2-simulation | —|
|[51357055873](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055873) | N3W T1 HA bootstrap isolated CI | isolated-runtime | — | —|
|[51357056042](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357056042) | N3W Broker ingress guard CI | test | — | —|
|[51357056251](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357056251) | M2 manager runtime secret ownership CI | scope | ownership-gate | —|
|[51357055944](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055944) | N3W T1 F4 exact control package | exact-f4-package, exact-f4-reboot-successor-control | — | —|
|[51357056381](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357056381) | M2 Dynamic Security CI | scope | fresh-bootstrap-contract, dynsec-integration | —|
|[51357055947](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055947) | N3W T1 Clean Reference R2A activation CI | source-test | build-control-package | —|
|[51357055782](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055782) | M2 private Mosquitto CI | scope | private-mosquitto | —|
|[51357056032](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357056032) | Public repository safety CI | tracked-content-safety | — | —|
|[51357055800](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055800) | N3W T1 F4 activation source CI | f4-source-contract | — | —|
|[51357056286](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357056286) | C-07 node retirement CI | scope | isolated-retirement | —|
|[51357055779](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055779) | M2 node auth isolated lab CI | scope | isolated-broker-matrix | —|
|[51357055983](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055983) | M0 vertical slice CI | scope | compose-integration, simulator-unit | —|
|[51357055963](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055963) | H3 N2 Stage2B3 Pairing Runtime CI | scope | isolated-runtime | —|
|[51357055868](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055868) | M2 node auth native board lab CI | scope | native-board-lab | —|
|[51357055817](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055817) | greenhouse-manager CI | scope | test, n3w-phase3-cross-language | —|
|[51357056172](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357056172) | M2 node auth board lab CI | scope | validate, esp32-c6-board-targets | —|
|[51357055957](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055957) | N3W T1 fresh bootstrap deployable payload CI | deployable-payload | — | —|

### [#853](https://github.com/chrenguo-stack/HomeAssistant/pull/853)

|运行|工作流|成功作业|跳过作业|失败作业|
|---|---|---|---|---|
|[51361568402](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568402) | Public repository safety CI | tracked-content-safety | — | —|
|[51361568286](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568286) | H0 H1 initialization and portable restore CI | focused-contract | — | —|
|[51361568438](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568438) | C-06 history replay host-only CI | host-only | — | —|
|[51361568389](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568389) | M2 private Mosquitto CI | scope, private-mosquitto | — | —|
|[51361568229](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568229) | M2 node auth native board lab CI | scope, native-board-lab | — | —|
|[51361568166](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568166) | H3 N2 Stage2B3 Pairing Runtime CI | scope, isolated-runtime | — | —|
|[51361568180](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568180) | M2 node auth isolated lab CI | scope, isolated-broker-matrix | — | —|
|[51361568316](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568316) | M0 vertical slice CI | scope, simulator-unit, compose-integration | — | —|
|[51361568270](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568270) | N3W T1 Core Updater Home Assistant 2026.10.4 target binding CI | source | exact-binding | —|
|[51361568375](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568375) | M2 manager runtime secret ownership CI | scope, ownership-gate | — | —|
|[51361568206](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568206) | Project roadmap V0.7 and C-07 identity semantics | focused-contract | — | —|
|[51361568418](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568418) | N3W T1 Core Updater Manager A-to-B CI | source | exact-manager-slice, kf144-manager-successor-package, pre-u1-v2-simulation | —|
|[51361568233](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568233) | M2 Dynamic Security CI | scope, dynsec-integration, fresh-bootstrap-contract | — | —|
|[51361568330](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568330) | N3W T1 HA bootstrap isolated CI | isolated-runtime | — | —|
|[51361568272](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568272) | C-07 node retirement CI | scope, isolated-retirement | — | —|
|[51361568197](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568197) | greenhouse-manager CI | scope, test | n3w-phase3-cross-language | —|
|[51361568209](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568209) | N3W T1 fresh install exact ARM64 CI | — | verify-uploaded-artifact | exact-three-image|
|[51361568592](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568592) | M2 node auth board lab CI | scope, esp32-c6-board-targets, validate | — | —|
|[51361568247](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568247) | N3W T1 fresh bootstrap deployable payload CI | deployable-payload | — | —|

### [#854](https://github.com/chrenguo-stack/HomeAssistant/pull/854)

|运行|工作流|成功作业|跳过作业|失败作业|
|---|---|---|---|---|
|[51362391213](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362391213) | M2 manager runtime secret ownership CI | scope | ownership-gate | —|
|[51362390896](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390896) | M2 node auth isolated lab CI | scope | isolated-broker-matrix | —|
|[51362390656](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390656) | C-07 node retirement CI | scope | isolated-retirement | —|
|[51362390626](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390626) | M0 vertical slice CI | scope | compose-integration, simulator-unit | —|
|[51362390718](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390718) | M2 Dynamic Security CI | scope | fresh-bootstrap-contract, dynsec-integration | —|
|[51362390685](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390685) | M2 private Mosquitto CI | scope | private-mosquitto | —|
|[51362390945](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390945) | M2 node auth native board lab CI | scope | native-board-lab | —|
|[51362390822](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390822) | H3 N2 Stage2B3 Pairing Runtime CI | scope | isolated-runtime | —|
|[51362390614](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390614) | M2 node auth board lab CI | scope | esp32-c6-board-targets, validate | —|
|[51362390690](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390690) | Public repository safety CI | tracked-content-safety | — | —|
|[51362390595](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51362390595) | greenhouse-manager CI | scope | test, n3w-phase3-cross-language | —|

## 归档边界

本次云端预置 work 为 9974f3375098108eb032a5eda3ce6ccfd1ad33b2（#835），工作树干净，未用作审计基线。x86_64，仓库 .venv/bin/python 缺失，Docker Server 29.9.2、Compose 2.40.3、Buildx 0.31.0 可查询。尚未核验 ARM64 执行能力。下批先单独检出指定版本并初始化依赖。

仅新增本报告。按 AGENTS.md、仓库开发效率技能、任务拆分、归档及团队协作规范执行。GitHub 连接器直接归档，无本地产品工作树提交。CI 策略 N3W_CI_POLICY_V1_20261026。无私密材料，无新增测试或产品变更。

    TEST_EVIDENCE_IDS=NONE_REQUIRED(版本与既有证据审计，无新增测试执行)
    KNOWN_FAILURES_UPDATED=not-required
    PRIVATE_RAW_EVIDENCE_PRESENT=false
    PRIVATE_RAW_EVIDENCE_PUBLICLY_EXPOSED=false
    PRIVATE_EVIDENCE_BINDING_ARCHIVED=not-required
    IMPORTANT_ENVIRONMENT_FACTS_ARCHIVED=true
    REGRESSION_GUARD_ARCHIVED=not-required
    UNTRACKED_CRITICAL_ARTIFACTS=0
    NEXT_SAFE_ENTRY_POINT=等待用户确认 T1-VERIFY-01

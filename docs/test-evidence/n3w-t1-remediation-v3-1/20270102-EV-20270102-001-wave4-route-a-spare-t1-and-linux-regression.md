# Wave 4 路线 A 备用 ARM64 T1 实机验收与 Phase 2 Linux 非 root Pytest 回归报告（EV-20270102-001 / EV-20270102-002）

- **日期**：`2027-01-02`
- **轨道**：`n3w-t1-remediation-v3-1`
- **范围与门禁**：`SPARE_TEST_ONLY`（`production_authority=false`、九项生产门禁全部 `false`、`board_access=false`、`secret_values_included=false`；未触碰 `main`，未创建 PR）
- **实机授权号**：`SPARE_TEST_WAVE4_ROUTE_A_20270101_01`（`state=consumed`，`replay_permitted=false`）
- **分支**：`wave4/fix-factory-portable-manager-id`
- **双代码锚点**：
  1. **路线 A 备用 T1 实机演练锚点**：`d7c53f7c8f78dfd155edfd335cc9799a0d17ea1d`（含 `699b03db9` 便携工厂包 Manager 跨存储本机 ARM64 镜像摘要绑定与 `d7c53f7c8` `_sync_factory_roles` 内联脚本换行修复；树哈希 `44ccabe098f579bdfda90297f5d50b12ecdc2da2`）
  2. **Linux 非 root pytest 回归补丁与全绿复测锚点**：`0c05cec9aeb03ac8c401072c26ef16b7a8f9f141`（树哈希 `0aba2f326ba89526043475c3c97b821c9cd23328`，`Wave 4: skip guard lock when stale boot guard marker is absent`）
     - 说明：该补丁仅在 `_discard_stale_boot_guard_marker()` 与 `_resume_guard_stopped_services()` 进入 `_guard_lock()` 前补充 `os.lstat()` 无标记快速退出（不修改 `_guard_lock()` 语义，不跳过悬空符号链接），仅影响无护栏标记时的启动/定时器检查路径，不触及已闭环的路线 A 热态用例；将在 Phase 3 重打包并由 Phase 4 路线 B 冷启动与 `KF-189` 实机验收覆盖。
- **备用 T1 实机运行环境（已脱敏）**：Armbian `26.05.0` ARM64 / eMMC / Docker `29.1.3` (`overlayfs`) / Mosquitto `2.1.2` / HA Core `2026.10.0`。

---

## 1. 基线与预变更快照锚点

- **预变更全量快照**：`/root/r4b-backups/pre-wave4-routeA-8a425558-20270102T021657Z.tar.gz`
  - 大小：`3,237,318 B`（`94` 项）
  - SHA-256：`db6bb56f1f972562ee8510e6b6ecd384a447253877ada1d71f7cc557c9e9337e`
- **便携工厂包策略 SHA-256**：`70c768ab611a782882dd847af0dbfb68a5353a8422411a19d0639d7f09538eb5`
- **基线不变性与连续性**：
  - `8/8` 预变更基线指纹全程零漂移（`BASELINE_INVARIANCE_8_OF_8=PASS`）。
  - `n3wfc4-broker-1` 自 `2026-12-31T06:06:36.672556066Z` 全程零中断（`BROKER_UNINTERRUPTED=PASS`）。
  - 全量 Broker ACL 精确还原至基线 SHA-256：`0e94331a95579db74aa7262a3d2189f767a768e8d5f796a7eb47ea4e6b5533ef`。

---

## 2. 路线 A 备用 T1 实机验收明细（锚点 `d7c53f7c8`）

### 2.1 组 1（`KF-201` + `KF-190`）— PASS
- 跨存储 `overlay2 -> overlayfs` 本机 ARM64 镜像摘要解析通过；旧版 `fresh-8a425558e8a8` 精确拒收 `factory_manager_binding_invalid`。
- `d7c53f7c8` `recovery.pyz factory-install` 返回 `REGISTERED_RUNTIME_VERIFIED`，`BASELINE_INVARIANCE_8_OF_8=PASS`。
- 真实 Broker DynSec ACL 完成 `31 -> 30 -> 31 -> 30` 角色同步、监控失败自动回退、`factory_role_external_drift`（`missing_added=1`）精准拦截与补齐重入闭环；演练结束后全量 ACL 还原至基线 SHA-256 `0e94331a95579db74aa7262a3d2189f767a768e8d5f796a7eb47ea4e6b5533ef`。

### 2.2 组 2 + Stage 4B-2 剩余（`KF-196` + `KF-197`）— PASS
- **`KF-196` 跨版本宿主 IPC 协商**：
  - 运行中 v2 Manager 对接现网 v1 `1.0.13` 宿主 `ha-ota.sock`：状态查询返回 `gh.n3w-t1-ota-status/5`（PASS）。
  - 请求 `offers_with_reasons` 被 v1 宿主拒收（`product_intent_fields_invalid`）后，自动降级至 `offers` 并成功返回 `gh.n3w-t1-ota-product-intent/1`（PASS）。
- **`KF-197` 真实 eMMC `home-assistant_v2.db` 备份与完整性/加解密实测**：
  - 只读预检：`KF197_LIVE_T1_READONLY_PRECHECK=PASS`。
  - 经 `systemctl stop n3wfc4-services-activation.service` 合法静默后，对真实 `267 MB`（`279,187,456 B`，`sidecars_present=[]`）数据库实测：
    - `PRAGMA quick_check`：`ok=True`，耗时 `15.858s`（冷页缓存）
    - `PRAGMA integrity_check`：`ok=True`，耗时 `5.035s`（热页缓存）
    - `measure_archive_size()`：`16,310,911 B`，耗时 `18.692s`
    - `create()`：耗时 `25.691s`，`archive_sha256=d7cea49e7bea21687d9db5fae350c81073573188a16ce74bd1bcf177f3befd53`，`manifest_sha256=cff70e7e50eebdc7672e6a7a44079d4ca74fbcf99501247a7eb3536148337946`，全部完整性与加密标志为 `true`
    - `verify()`：`PASS`，耗时 `3.081s`，`work_root_leftovers=[]`，`ZERO_TEMP_RESIDUAL=PASS`，`BROKER_UNINTERRUPTED=PASS`

### 2.3 Stage 4B-4A & 4B-4B（`KF-192` + `KF-194` + `KF-195`）— PASS
- **`KF-194` 64 窗裁剪**：真机 eMMC `replay.sqlite3` 接收 `N1`（`gh-n1-4b4a01`）`seq=1..80` 后 `quick_check=ok`、`seen_count=64`（`min_seq=17, max_seq=80`）、`cursor_seq=80`。
- **`KF-194` 畸形帧与异常节点单节点隔离**：畸形帧拒收不推进游标；注入 `N_BAD`（`gh-n1-4b4b03`）游标超前 `500` 后，新帧 `seq=501` 触发单节点隔离（`canonical_cursor_seq_ahead_of_replay`，`quarantined_count=1`），保留明细 `[1, 2]` 与高水位 `500`，健康兄弟 `N_OK`（`gh-n1-4b4b04`）正常推进 `[1, 2, 3, 4]`，热态零重启。
- **`KF-192` 撤权拒收**：真实 `node_retirement_cli revoke-credentials` 后，`N1` 原凭证重连真 Broker 立即被拒（`is_failure=True, reason=Not authorized`）。
- **`KF-195` 在线退役与同位置重配**：
  - Broker 5 条 retained 消息全清零（`{}`），HA 实体 `6 -> 0`（总 MQTT `8 -> 2`）。
  - CLI 默认回报 `"设备已停用，界面清理待确认"`，`--ha-ui-cleanup-verified` 回报 `"设备已停用"`。
  - 复用旧 `gh-n1-4b4a01` 抛出 `permanently reserved`；替换硬件 `HW2` 在相同 `logical_location_id`（`gh-zone-4b4a`）重配 `N2`（`gh-n1-4b4a02`），`registration_node_history` 保留双条归属、`HW1` 保持 `REVOKED`，HA 落盘 `N2` 全新 6 实体且无 `N1` 复活。
- **`KF-195` 离线退役与重启复核**：
  - HA 离线静默期间退役并撤权 `N2`（`retirement_id=4`），Broker 零保留，CLI 回报 `"设备已停用，界面清理待确认"`。
  - 还原 DB 快照并重启 HA Core `2026.10.0`（对 `.storage` 零写入），实测残留 6 个不可用占位实体（`n2_placeholder_count=6`，符合已签收上游边界）。
  - DynSec 精确恢复至 4 基线客户端 / 10 基线角色，8/8 基线全绿。

---

## 3. Phase 2 Linux 非 root Pytest 回归与根因修复（锚点 `0c05cec9a`）

### 3.1 暴露并修复的真实非 root Linux 回归缺陷
在 Colima Ubuntu Linux VM（`Linux 6.8.0-117-generic x86_64`，非 root `uid=501`，`umask 0022`，Python `3.12.3` / `pytest 8.4.2` / `paho-mqtt 2.2.0`）上复测 `d7c53f7c8` 时，`tests/tools/test_n3w_t1_core_updater_ha_usb_r2.py` 暴露 20 项 `PermissionError` 失败：
- **根因**：Wave 2 `KF-189`（`0f106954`）在 `tools/n3w_t1_core_updater_ha_recovery_startup.py` 的 `_discard_stale_boot_guard_marker()`（15 项 `main()` 失败）与 `_resume_guard_stopped_services()`（5 项 `main(pending_only=True)` / `cli(["--resume-pending"])` 失败）中，未先检查 `/run/n3wfc4-guard-stopped-services` 是否存在即调用 `_guard_lock(target)` 尝试在只读 `/run` 下创建 `.lock` 文件。
- **最小修复（Commit `0c05cec9aeb03ac8c401072c26ef16b7a8f9f141`）**：
  - 在 `_discard_stale_boot_guard_marker()` 与 `_resume_guard_stopped_services()` 调用 `_guard_lock()` 之前增加 `os.lstat()` 无标记快速退出（`FileNotFoundError` 分别直接返回 `False` 与 `"NO_MARKER"`）；禁用 `.exists()` 以保留悬空符号链接检测，不改动 `_guard_lock()` 语义。
  - 在 `tests/tools/test_n3w_broker_ingress_guard_lifecycle.py` 新增只读父目录（`0o555`）无标记回归单测 `test_discard_stale_boot_guard_marker_skips_lock_when_absent_in_readonly_dir`。

### 3.2 Linux 回归精确汇总（`umask 0022`，显式 `PYTHONPATH`）

| 回归套件 | 测试锚点 | 结果 | 耗时 |
| --- | --- | --- | --- |
| `tests/tools/test_n3w_t1_core_updater_ha_usb_r2.py` | `0c05cec9a` | **127 passed**, 0 failed | 83.26s |
| `tests/tools/test_n3w_broker_ingress_guard_lifecycle.py` | `0c05cec9a` | **19 passed**, 0 failed | 3.90s |
| **Suite 1**（`test_n3w_t1_core_updater_ha_recovery_deploy.py`、`test_n3w_t1_portable_image_identity.py`、`test_n3w_t1_f5_v2_release_builder.py`、`test_n3w_t1_f5_v2_release_inputs_builder.py`、`test_n3w_t1_production_v2_executor.py`） | `0c05cec9a` | **268 passed**, 0 failed | 85.42s |
| `KF-197` 其余 5 套（`a2`、`ha_data_evidence`、`ha_usb_r1`、`dynamic_usb_capacity`、`broker_state_and_backup`） | `d7c53f7c8` | **185 passed**, 0 failed | 28.40s |
| `KF-196` 2 套（`test_ha_update.py`、`test_t1_ota_ipc.py`） | `d7c53f7c8` | **74 passed**, 0 failed | 1.07s |
| `KF-192` / `KF-195` 8 套（`test_node_retirement_cli.py`、`test_node_retirement_runtime.py`、`test_registration.py`、`test_registration_cli.py`、`test_credential_lifecycle.py`、`test_ha_discovery.py`、`test_n3l_m7a_02_registration_retirement.py`、`test_n3w_simplified_discovery.py`） | `d7c53f7c8` | **126 passed**, 8 skipped | 9.40s |
| `KF-194` 2 套（`test_n3w_canonical_ingress.py`、`test_replay_registry.py`） | `d7c53f7c8` | **28 passed**, 0 failed | 3.75s |
| `tools/tests` unittest（证据账本 / PR 门禁 / 安全扫描） | `d7c53f7c8` & `0c05cec9a` | **30 passed**, 0 failed | 0.041s |
| 全量 `host/greenhouse-manager/tests`（214 文件） | `d7c53f7c8` | **1,737 passed**, 9 skipped（1 项环境依赖：`test_n3l_cross_lang_e2e.py` 因 Colima VM 缺 `g++` 未编译） | 72.66s |

---

## 4. 非阻断观测项（OBSERVATION）与未证边界

1. **v1 宿主机激活单元停服耗时 OBSERVATION（非阻断）**：v1 `n3wfc4-services-activation.service` 执行 `systemctl stop` 耗时 `12s`（10s SIGTERM 宽限期触发 Compose 退出码非零进入 `failed`），恢复启动正常；因 v1 单元受 F4 哈希锁保护，不作硬改。
2. **`KF-195` 离线退役占位实体边界**：HA 离线退役并重启 HA Core `2026.10.0`（`.storage` 零写入）后残留 `6` 个不可用占位实体（`n2_placeholder_count=6`），符合已签收上游已知边界；凭据已撤销且 Broker 零保留。
3. **Colima VM 缺 `g++` 环境注记**：全量 `host/greenhouse-manager/tests` 1,737/1,737 纯 Python 用例全绿，仅 `tests/runtime/test_n3l_cross_lang_e2e.py::test_full_stack_cpp_node_dual_gateway_to_python_t1_e2e` 因 Colima VM 未安装 `g++` 报 `FileNotFoundError`，属纯环境依赖而非代码缺陷。
4. **后续待证范围**：`0c05cec9a` 将在 Phase 3 重打包，并由 Phase 4 路线 B 备用 T1 冷启动激活、`KF-189` 实机护栏恢复、物理断电重入与长稳浸泡测试覆盖；生产授权与九项生产门禁保持 `false`。

Executed-by: Antigravity

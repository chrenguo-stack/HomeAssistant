# R9-05 · 单笔 OTA 事务状态隔离修复

2026-12-07（新加坡时间），R9-05 首轮 Manager 正常一键升级（`0.0.6 → 0.0.7`）实机通过后，用户反馈 HA「系统更新状态」同时拼接了其他组件的历史账本（如 HA 12-03 历史回滚与「USB 可安全拔除」、Broker 历史提交），与单次单笔 OTA 事务架构不符且极易误导用户。用户要求立即修复。 [修复提交](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/c4d1ba1023da54dcc8e342f50536119d628e4ad9)

## 修改范围

1. **Manager 状态展示隔离**（`ha_update.py`、`t1_ota_manager.py`、`t1_ota_ipc.py`）：
   - `HomeAssistantUpdateSurface._product_message` 改为按单笔事务优先级选出**至多一个**焦点组件（活动事务 → 进行中意图 → 当前意图结果 → 宿主 `latest_component` → 旧宿主仅单组件有账本时），**绝不再拼接**无关组件的历史状态；当旧宿主（`/1`～`/4`）同时存在多个历史终态且无意图指向时，返回空由 HA 显示「有可用更新」或「暂无可安装的更新」，三组件完整原始状态仍保留在实体属性 `product_ota_status.components` 中供排查。
   - HA 传感器 `value_template` 将「USB 可安全拔除」严格限定在焦点消息属于 `Home Assistant ` 时附加，Manager 和 Broker 升级不再混入 USB 拔除提示。
2. **宿主只读状态协议 `/5` 扩展**（`n3w_t1_core_updater_product_status.py`、`n3w_t1_core_updater_ha_ipc.py`）：
   - 新增向后兼容的 `gh.n3w-t1-ota-status/5`，按现行账本时间戳（`updated_at_unix` / `started_at_unix` / `created_at_unix`）返回唯一最新组件 `latest_component`（时间戳缺失或并列时 fail-closed 返回 `null`）。
   - Manager IPC 客户端优先协商 `/5`，对现场冻结 `0.2.0` Updater 自动回退 `/4`～`/1`，零破坏性。

## L1 验证结果

- `host/greenhouse-manager/tests` 全量 + `tests/tools/test_n3w_t1_core_updater_ha_ipc.py` + `tests/tools/test_n3w_t1_core_updater_bootstrap.py`：**1712 passed, 2 skipped**；
- 真实 Jinja2 3.1.6 `SandboxedEnvironment` 渲染验证 6 组场景全部精确命中：
  - Manager 处理中 → `Manager 正在处理`
  - Manager 已提交（含意图与 `/5` 过期后）→ `Manager 升级成功（当前运行 fresh-dc1b3bde17ff）`
  - Broker 已提交 → `Broker 升级成功（当前运行 2.1.2-3184566d）`
  - Home Assistant 回滚且已安全弹出 → `Home Assistant 升级失败，已恢复升级前的版本（当前运行 2026.10.4-5881590f） · USB 可安全拔除`
  - 旧 `/4` 宿主多历史终态且无当前意图 → `暂无可安装的更新`
- `ruff` 检查与 `tools/check_public_repository_safety.py` 全部通过。
- **未覆盖范围**：尚未重新构建 ARM64 Manager/Updater 镜像或部署到备用 T1，备用机当前仍运行 `fresh-dc1b3bde17ff` 与冻结 Updater `0.2.0`。

`TEST_EVIDENCE_IDS=EV-20261207-005`

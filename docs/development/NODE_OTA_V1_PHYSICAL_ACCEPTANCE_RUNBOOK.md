# 节点 OTA V1 备机 T1 与实板 ESP32-C6 验收清单

- 适用范围：仅限 **备机 T1** 与 **台架 ESP32-C6 节点**（严禁接触生产 T1 或生产凭据）
- 前提条件：阶段 1（PR #832）、阶段 2（PR #833）、阶段 3（PR 3）均已合并且 CI 全绿

---

## 1. 离线签发测试密钥与测试发布渠道（在你的 Mac 上执行）

```bash
# 1) 生成独立测试用 Ed25519 节点签名密钥（私钥加密保存在本地，切勿入库）
greenhouse-manager-node-ota-release keygen \
  --output-dir ~/gh-node-ota-lab/keys \
  --base-url https://ota.hahub.top/node

# 查看用于固件配置的 64 位十六进制公钥（node_ota_public_key_hex）：
cat ~/gh-node-ota-lab/keys/node_ota_public_key.inc
```

## 2. 编译两版测试固件（`seq=3` 旧版与 `seq=4` 新版）

1. 在本地临时覆盖 `node_ota_public_key_hex`（使用上面生成的 64 位 hex 公钥）编译 `greenhouse_c6_node.yml`：
   - **基线版**：`project_version="F1.0-RC2-N3W-TARGET-0.3"`, `n3w_fw_build_seq="3"` → 通过 USB 烧录到台架 ESP32-C6；
   - **目标版**：`project_version="F1.0-RC2-N3W-TARGET-0.4"`, `n3w_fw_build_seq="4"` → 取编译产出的 `firmware.ota.bin`（ESP-IDF app 镜像，首字节 `0xE9`）。
2. 用离线签名工具签发测试渠道目录：

```bash
greenhouse-manager-node-ota-release sign \
  --trust ~/gh-node-ota-lab/keys/trust.json \
  --private-key ~/gh-node-ota-lab/keys/node-ota-signer.pem \
  --firmware-bin ~/gh-node-ota-lab/firmware-0.4.ota.bin \
  --output-dir ~/gh-node-ota-lab/channel \
  --hardware-model greenhouse-wifi-c6 \
  --fw-version F1.0-RC2-N3W-TARGET-0.4 \
  --fw-build-seq 4 \
  --minimum-from-seq 2 \
  --source-commit-sha "$(git rev-parse HEAD)" \
  --release-notes "Lab verification 0.3 -> 0.4" \
  --sequence 1

greenhouse-manager-node-ota-release verify \
  --trust ~/gh-node-ota-lab/keys/trust.json \
  --channel-dir ~/gh-node-ota-lab/channel
```

---

## 3. 备机 T1 方案 A（有 T1 主机）实机验收项

在备机 T1 上将 `trust.json` 挂载至 `GH_NODE_OTA_TRUST_PATH`，配置：
- `GH_NODE_OTA_ENABLED=true`
- `GH_NODE_OTA_TLS_CERT_FILE` / `GH_NODE_OTA_TLS_KEY_FILE`（由备机系统 CA 签发的 TLS 证书）
- `GH_NODE_OTA_ADVERTISED_HOST=<SPARE_T1_LAN_IP_OR_HOST>`

| 编号 | 验收项 | 预期结果 |
| --- | --- | --- |
| A-1 | HA `update` 实体发现 | 备机 HA 节点设备页出现「节点固件」`update` 实体，显示当前 `0.3`、可更新至 `0.4` |
| A-2 | 单次点击全自动升级 | 在 HA 点击「安装」一次，节点自动经局域网 HTTPS 拉取、验签、写备用分区、重启并在连回 MQTT 后上报 `SUCCEEDED` |
| A-3 | 防重复安装 | 升级完成后再次触发同版本更新，Manager/节点返回 `ALREADY_INSTALLED`，不擦写 Flash |
| A-4 | 分批 + 单并发滚动 | 同时点击 2 台节点升级，第 1 台 `DISPATCHED`、第 2 台 `QUEUED`，第 1 台完成后自动启动第 2 台 |
| A-5 | 中继子节点保护 | 仅通过 ESP-NOW 中继上报的节点在 HA 不提供安装按钮，属性提示「需直连 Wi-Fi 升级」 |
| A-6 | 低电拒绝与硬件安全 | 刷写前绿灯熄灭、RS485 断电高阻；电池供电且电压 `< 3.40V` 时节点拒绝刷写并回报 `low_battery` |
| A-7 | 自动回滚验证 | 故意刷入不连 MQTT 的故障测试固件，等待 120s 后 Bootloader 自动回滚回 `0.3` 并向 T1 上报 `ROLLED_BACK` |

---

## 4. 方案 B（无 T1 单机 / 脱离 T1 离线维护）实机验收项

| 编号 | 验收项 | 预期结果 |
| --- | --- | --- |
| B-1 | 未注册节点 `47113` 门户 | 连 Wi-Fi 后 LCD 第 5 页扫码打开页面，同时可见「联机注册」与「固件更新」；在线检查或本地上传签名三件套均可升级成功 |
| B-2 | 篡改包拒绝 | 修改本地 `firmware.ota.bin` 或 `release.json` 任意 1 字节后上传，节点立刻拒收且不重启 |
| B-3 | 已注册节点脱离 T1 离线维护 | 断开备机 T1 / MQTT（保持节点连 Wi-Fi），等待 ≥ 60 秒后 LCD 第 5 页切换为「离线维护 / 扫码升级」二维码；扫码页禁止修改注册与读取凭据（`/api/v1/register/start` 返回 `403 maintenance_only_mode`），仅允许官方签名固件升级；恢复 T1 连接后二维码与 `47113` 门户自动关闭 |

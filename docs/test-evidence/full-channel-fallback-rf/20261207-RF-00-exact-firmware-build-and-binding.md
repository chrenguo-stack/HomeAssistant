# Full-Channel Fallback 双 AP 物理 RF 验收 — RF-00 统一固件构建与绑定记录

- 日期：2026-12-07
- 证据编号：`EV-20261207-013`
- 验收分支：`test/n3w-full-channel-fallback-dual-ap-rf-acceptance-20261207`
- 基准源码（`main`）：`fbf035544c55dec75ce83a24535c0f955f5946cf`

## 1. 权威源码绑定与实验边界标记

```text
REPOSITORY=chrenguo-stack/HomeAssistant
SOURCE_HEAD=fbf035544c55dec75ce83a24535c0f955f5946cf
SOURCE_TREE=41d79081811e71bbd325417d6f0d7f40c4e55e97
FIRMWARE_ESPHOME_RC_TREE=c2f77509f8f896346566de4f6d1fe7002ee69ad7
TARGET_CONFIG=firmware/esphome_rc/f1_0_rc2/f1_0_rc2_n3w_target.yml
TARGET_BLOB_SHA=6b37be9e3f281b8abcdf4443103ccb65f7920cd2

BATTERY_LOW_THRESHOLD=-1.00V
PRODUCTION_ELIGIBLE=false
TARGET_SCOPE=3_BOARD_DUAL_AP_NON_1_6_11_FULL_CHANNEL_FALLBACK_PHYSICAL_RF_ACCEPTANCE_F0_TO_F7
```

说明：当前 [`f1_0_rc2_n3w_target.yml`](../../../firmware/esphome_rc/f1_0_rc2/f1_0_rc2_n3w_target.yml) 仍保留 `battery_low_threshold: "-1.00"`（USB 裸板 bench 测专用临时绕过）。本构建产物仅用于 3 板（F0–F7）双 AP 非 1/6/11 信道物理 RF 验收，不可直接作为正式生产固件发布；正式发布前须另行恢复 `3.00V` 并重新构建绑定。

## 2. 本轮全新 GitHub Actions 构建与制品元数据

```text
WORKFLOW_PATH=.github/workflows/n3w-r3-sensorless-first-registration-firmware-artifact-ci.yml
WORKFLOW_EVENT=workflow_dispatch
WORKFLOW_REF=main
WORKFLOW_RUN_ID=47821125880
WORKFLOW_RUN_URL=https://github.com/chrenguo-stack/HomeAssistant/actions/runs/47821125880
JOB_ID=146635615766
JOB_NAME=build-exact-firmware
JOB_STATUS=completed
JOB_CONCLUSION=success

ARTIFACT_ID=16061525800
ARTIFACT_NAME=n3w-r3-sensorless-first-registration-firmware-fbf035544c55dec75ce83a24535c0f955f5946cf
ARTIFACT_OUTER_ZIP_DIGEST=sha256:378333db8426812f022c4c94985ad54531c0b6e8c8f7fb925b539b81940b01c9
ARTIFACT_SIZE_BYTES=1857375
ARTIFACT_CREATED_AT=2026-12-07T12:38:01Z
ARTIFACT_EXPIRES_AT=2026-12-21T12:38:00Z
```

Run `47821125880` 已执行完成：`Validate exact N3-W target`、`Compile exact N3-W target`（pinned `esphome==2026.4.3`）、`Package and independently verify factory image`（内部生成并回验 `artifact-manifest.json`、`firmware.factory.bin`、`firmware.ota.bin` 摘要及大小）与 `Upload exact firmware artifact` 全部 `success`。

## 3. 本地合约测试与零差异 CI 溯源

### 3.1 云端 VM 实跑验证

在本轮对精确 `main` (`fbf03554`) 运行全部 4 组生产固件源码契约测试，结果 `50 passed in 0.39s`：

- `tests/n3w_production/test_relay_discovery_full_channel_fallback_v1_contract.py`
- `tests/n3w_production/test_multi_relay_gateway_selection_v1_contract.py`
- `tests/n3w_production/test_current_main_product_source_convergence_r3_contract.py`
- `tests/n3w_production/test_current_main_product_deharness_r4_contract.py`

### 3.2 零差异历史 CI 溯源

经精确 Git 比对与 GitHub API 核验：

- **Full-channel fallback 与 Multi-Relay C++ 主机行为测试**：`092c9fca70df4212110b4ad07eb8fba9e8c9ef9e` 至 `fbf035544c55dec75ce83a24535c0f955f5946cf` 之间，所有 `greenhouse_n3w_core` 关键 C++ 源码及 `tests/n3w_production/` 差异为空；该基线上 `main` CI Run `41457505480`（Full-channel fallback V1 CI）与 `41457505344`（Multi-Relay Gateway Selection V1 CI）均 `success`。
- **R4 四层生产去桩检查**：`414ff0290db37e89a0e137d30f491e6c17cba2b0` 上的 `firmware/esphome_rc` 目录树哈希为 `c2f77509f8f896346566de4f6d1fe7002ee69ad7`，与当前 `main` (`fbf03554`) **完全一致**；该提交上的 Run `41575961139`（`N3W Board_D R4 production de-harness CI`）已 `success`。

## 4. 沙箱边界与待实机验证项（`NOT_PROVEN`）

1. **云端 VM 外联限制**：云端 VM 沙箱仅放行 `github.com` / `api.github.com`，阻断了指向 `productionresultssa11.blob.core.windows.net`（artifact ZIP 下载）与 `results-receiver.actions.githubusercontent.com`（原始日志下载）及 Ubuntu apt 镜像的出站请求。
   - 因此，本 VM 未能直接解包读取 ZIP 内的 `artifact-manifest.json`、`firmware.factory.bin` / `firmware.ota.bin` 内部 SHA-256 及本地二进制去桩字符串扫描；
   - 本地 C++ 主机行为重编译因 VM 缺少 `libmbedtls-dev` 头文件且离线 apt 无法安装而跳过（改由 3.2 节零差异 CI 溯源覆盖）。
   - **烧录前置门禁**：用户侧 Mac 在执行 `gh run download 47821125880` 后、USB 写入 3 块 ESP32-C6 前，必须先运行本地预检命令核对 `artifact-manifest.json`（`source_head == fbf03554...`、`esphome_version == 2026.4.3`）、`firmware.factory.bin` SHA-256 与体积（`< 0x790000`），并完成 12 个禁用 lab 桩字符串 `0/12` 与生产正例标记 `4/4` 扫描。
2. **尚未执行的阶段**：3 块 ESP32-C6 USB 擦写与验证、备用 T1 配对注册、双 AP（非 1/6/11 独立 SSID 固定信道）`F0–F7` 物理 RF 验收、以及生产发布前的 `3.00V` 低电阈值恢复与重编译。

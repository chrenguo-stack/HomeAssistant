# 备用 T1 离线测试材料

仅用于 Fresh Install + 方案 C。输出只证明软件包契约。没有设备授权、试用票、生产信任或部署动作。
`KF_199=OPEN`、`PHYSICAL_USE_READY=false`、`MERGE_ALLOWED=false`、`PRODUCTION_AUTHORITY=false`。

## 离线构建

在仓库根使用干净、已固定的 PR #856 检出和已安装 Manager 依赖的 Python 3.11+ 环境。
需要 Git、本地提交完整文件和支持 Ed25519 的 /usr/bin/openssl。生成器仅通过本地 Git 读取 HEAD。
预先核对 `git rev-parse HEAD` 与 `git rev-parse 'HEAD^{tree}'`，记录两者及工具版本。
输出目录必须尚不存在，放在工作树外的私有测试目录中。

以下是一次性构建示例。MANAGER_IMAGE_ID 来自同一提交的测试三镜像绑定，格式为
`sha256:` 加 64 位小写十六进制。ARTIFACT_ID 为唯一正整数测试制品编号，记录其来源。
EXPIRES 为明确指定的未来 Unix 秒，按演练窗口取短有效期。示例版本仅供测试。

```sh
python tools/n3w_t1_spare_release.py kit \
  --manager-image-id "$MANAGER_IMAGE_ID" --predecessor-version 1.0.0 \
  --target-version 1.0.1 --artifact-id "$ARTIFACT_ID" --expires-at-unix "$EXPIRES" \
  --output "$WORK/kit"
```

- 先用 `build_factory` 生成 `ota-factory/`。原始变量输入是 `factory-public-policy.json`，
  带清单 SHA 和源提交的文件是 `ota-factory-policy.json`。仅供测试装配，禁止覆盖仓库变量。
- `candidate/` 仅含 `manifest.json`、`manifest.sig`、`recovery.zip`。签名中的 APPROVED 为
  原验签契约所需字段。仅本次测试信任可验证，业务源固定为不可分发的 `spare-test.invalid`。
  `SPARE_TEST_ONLY.json` 在包外，记录前任、来源、摘要及非生产边界。验签使用临时模拟
  installed 记录及实际前任 PYZ，调用产品 `check_updater_release`。不执行 PYZ，不产生本机授权。
- 同一 HEAD 的两个版本可含相同程序。回执 `same_pyz=true` 只适合格式、版本及验签检查。
  需要证明换槽、撤权或故障恢复时，必须用不同真实程序摘要的前任与候选，并复核全部 12 个配套文件。
  禁止修改 ZIP 注释来模拟程序差异。

## 独立候选及复现

`factory` 子命令使用上述出厂参数，省略 target、artifact 和 expires。
`candidate` 接受 `--factory` 指向已有的测试出厂目录，必须提供 `--predecessor-version` 和
`--predecessor-sha256`（实际 recovery/recovery.pyz），以及 target、artifact、expires、output。
使用原验签 CLI 时给 `tools/n3w_t1_core_updater.py check-updater-release` 传
`--package`、`--state-root`（隔离的测试信任与 installed）和 `--installed-pyz`。

默认 kit 在内存生成一次性随机材料，进程结束即失效。需要独立构建时，测试驱动在同一会话
用 `os.urandom(32)` 取得一次性熵，对 factory 和 candidate 两次调用都加 `--test-seed-pipe`，
通过 Python `subprocess.run(argv, input=entropy, check=True)` 的匿名管道传递同一份熵。
工具按用途独立派生两把临时 Ed25519 密钥。禁止使用已有密钥、生产策略或可预测输入。
熵和私钥不进文件、参数、环境变量、日志或 Git。会话结束后不可复用原授权。
相同提交、前任、测试材料、版本、制品编号和截止时间生成逐字节一致的候选目录。
若候选源码变化，使用另一份已核准的完整检出运行 candidate，保留出厂包原件。
输入不一致、过期、配套漂移、验签失败或输出已存在时停止。

## 从 PR 组装备用机测试交付物

1. 按 `.github/workflows/n3w-t1-fresh-install-exact-arm64-ci.yml` 的三镜像绑定规则核对
   Manager、Broker、HA 的 ARM64 平台、归档摘要和制品来源。不得复用历史锁文件。
2. 在独立的测试构建环境按 `.github/workflows/n3w-t1-fresh-bootstrap-deployable-payload-ci.yml`
   构建 F3，给构建器的本地 `N3W_T1_FACTORY_PUBLIC_POLICY` 输入上述测试公钥 JSON。
   必须在形成载荷清单和容量契约之前装配。核对嵌套 `runtime-source/opt/HomeAssistant/` 下
   的两套 PYZ、清单、出厂策略与 kit 完全匹配。缺策略或 REVIEW_ONLY 时停止，禁止改包补件。
3. 按 `.github/workflows/n3w-t1-f4-exact-control-package.yml` 用相同 HEAD 的
   `tools/n3w_t1_f4_package_builder.py` 及 `tools/n3w_t1_f4_reboot_successor_package_builder.py`
   构建两个控制包。按 `tools/n3w_t1_f5_v2_release_inputs_builder.py` 中
   F3_FILES、F4_FILES、REBOOT_FILES 分别准备三个精确输入目录。缺任何镜像、摘要或构建报告即停止。
4. 在上述输入均已离线就绪后执行下列本地组装，保留标准输出中的源、树、摘要和
   `production_authority=false`。测试标识与候选包单独归档，不能加入 F5 精确文件集。

```sh
set -eu
HEAD_SHA=$(git rev-parse HEAD)
TREE_SHA=$(git rev-parse 'HEAD^{tree}')
python tools/n3w_t1_f5_v2_release_inputs_builder.py build \
  --profile infra/n3w-t1/production/f5-v2-release-profile.json \
  --f3-dir "$WORK/f3" --f4-dir "$WORK/f4" --reboot-dir "$WORK/reboot" \
  --source-head "$HEAD_SHA" --source-tree "$TREE_SHA" --destination "$WORK/inputs"
python tools/n3w_t1_f5_v2_release_inputs_builder.py verify --destination "$WORK/inputs"
python tools/n3w_t1_f5_v2_release_builder.py build --inputs-json "$WORK/inputs/release-inputs.json" \
  --source-head "$HEAD_SHA" --source-tree "$TREE_SHA" --destination "$WORK/spare-release"
python tools/n3w_t1_f5_v2_release_builder.py verify --destination "$WORK/spare-release"
```

本步骤不调用生产发布工作流，不传生产授权参数。正式发布继续受 merged-main 门禁约束。
镜像构建、整包实测、业务分发、主机部署、试用及断电均须另行核验或授权。

## 新装前只读盘点

对离线文件系统快照运行 `python -B tools/n3w_t1_fresh_updater_audit.py --root "$SNAPSHOT"`。
仅列目录项和元数据，不读取凭据内容，不调用服务管理器，不修复残留。
检查固定入口、槽位、台账、维护目录、IPC、独立状态页及 systemd 的配置、运行期和供应商目录。
包括九个 Updater/OTA 单元及各自 override、启用链接、三个业务 OTA 守卫和一个证书重启守卫。
JSON 的 residuals 使用设备绝对路径，公开归档前需脱敏。

|退出码|状态|下一步|
|---|---|---|
|0|CLEAN|继续核对 F5/F3 对应时点的资格和实际运行态|
|1|RESIDUALS_FOUND|停止并逐项确认归属|
|2|INDETERMINATE|根无效、父路径不安全或读取失败，停止并补齐可信快照|

必须核对快照覆盖预期文件系统及运行目录。离线 CLEAN 无法证明内存中没有进程、监听或排队作业，
也不替代 SSH、网络、基础服务与恢复保障核对。若已进入 F4 装配阶段，受管文件本应存在，
此检查仅供新装前使用。

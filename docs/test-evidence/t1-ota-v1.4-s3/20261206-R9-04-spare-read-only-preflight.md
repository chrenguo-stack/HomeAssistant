# R9-04 · 备用 T1 只读预检

2026-12-06（新加坡时间），R9-03 按用户确认冻结 Manager 的 `0.0.6 → 0.0.7` 迁移。精确工件为 `15944516210`，通道为 S1 测试序号 `6`。冻结输入复用了已有正式签名和备用机完整 HTTPS 回读。签名有效至 **2026-12-07 15:55:14（新加坡时间）**。 [冻结输入](artifacts/r9-03-signing/manager-candidate-freeze.json) · [R9-03 全量回读](20261206-R9-03-s1-publication-and-spare-trust-cutover.md#现场完成回执)

已确认允许进入备用 T1 只读预检。入口核对已登记的主机身份和冻结 Updater，观察两个一致的空闲事务快照、三组件实际运行身份及 Compose 绑定，并以设备实有业务公钥重新验证线上序号 `6` 的五个元数据文件。镜像只检查当前 URL 可读，完整 209,013,760 字节的 SHA-256 复用 R9-03 现场回读。当前 HTTPS 读取经 Cloud 代理返回 403，真机结果待原 Mac 使用既有 SSH 入口。 [只读检查源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/61ee242f9b49068027b26466f5f76f4b9daa91ec/experiments/n3w_t1_updater/inspect_r9_04_spare_preflight.py)

## 从原 Mac 执行

在原 Mac 的 `HomeAssistant_Anti` 仓库中粘贴整段命令。按提示填写已登记的备用机 SSH 目标或别名。命令固定到同一提交，将检查脚本送入备用机的标准输入。 [固定执行入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/61ee242f9b49068027b26466f5f76f4b9daa91ec/experiments/n3w_t1_updater/run_r9_04_spare_preflight.sh)

上一版命令中，Mac 的 zsh 将 `$pin:experiments/…` 里的 `:e` 解析为变量修饰符，传给 Git 的路径变成 `xperiments/…`。该次运行在连接备用机之前停止。下方命令将 Git 提交号和文件路径作为两个参数传入。

```bash
(
  set -euo pipefail
  pin='61ee242f9b49068027b26466f5f76f4b9daa91ec'
  runner='experiments/n3w_t1_updater/run_r9_04_spare_preflight.sh'
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git fetch 'https://github.com/chrenguo-stack/HomeAssistant_Anti.git' "$pin"
  test "$(git rev-parse FETCH_HEAD)" = "$pin"
  git archive "$pin" -- "$runner" | tar -x -C "$stage"
  bash "$stage/$runner" "$pin"
)
```

`R9_04_SPARE_PREFLIGHT_PASSED` 表示现场只读检查通过。`STOP` 表示任一项核对未通过。回传最后一行 JSON 便于归档和核对。R9-05 的安装与故障验收走独立实机授权。

## 隔离验证与下一步任务计划

冻结 Updater 回归共 119 项通过。用原 Mac 返回的签名文件验证冻结候选。用隔离传输替身验证精确元数据、镜像访问范围、签名索引漂移及前代不符时停止。新版命令在 zsh 和 Bash 都完成了固定提交提取及 SSH 替身验证。

收到现场回执后，复核设备和签名仍与冻结候选一致，归档 R9-04，再提交 R9-05 的独立实机验收范围。

`TEST_EVIDENCE_IDS=EV-20261206-023,EV-20261206-024,EV-20261206-025,EV-20261206-026,EV-20261206-027`

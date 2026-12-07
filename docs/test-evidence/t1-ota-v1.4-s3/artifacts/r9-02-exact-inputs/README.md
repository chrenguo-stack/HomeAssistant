# R9-02 镜像输入补验

- Manager 的 [原字节验证作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47502963573/job/145620879853) 先核对源 run 和外层 ZIP，再上传三段原字节。按 `00` 至 `02` 提取并串接各段，复算原 ZIP 长度 `63450973` 和 SHA-256 `8f57243168f2d0c4861352e195e284875b862a53886081ab513d5e8501edd7c4`，核查 ZIP CRC，再解包到隔离目录。浏览器夹具通过 `R902_FROZEN_MANAGER_DIR` 读取该目录。
- 两个 Python 脚本均接收一个隔离目录。先运行 `restore_ha_transport.py` 获取按摘要固定的 OCI 内容，再运行 `normalize_ha_transport.py`。Linux 需要 `zstd`。产物是 `homeassistant-2026.10.4-arm64-accepted-format.tar.gz`。本轮重封装的配置及 22 层解压摘要均匹配上游，输出版式为确定性 Docker save。用仓库 `parse_verified_load_archive` 回验单一目标标签和镜像身份。
- 复制初始 R9-02 浏览器夹具到临时目录，在该副本应用 `browser-exact-inputs.patch`，并把 `local_ha_release.py` 放在同级。运行原说明中的 Manager `lost_response` 和 HA `prepare_install`。HA 用 `R902_REENCODED_HA_ARCHIVE`、`R902_REENCODED_HA_SHA256`、`R902_REENCODED_HA_ROOTFS_SHA256` 绑定新实验输入。对应 SHA-256 和大小见验收记录，签名只用进程临时生成的实验密钥。
- 原生 ARM64 复验由单独的 [验证分支](https://github.com/chrenguo-stack/HomeAssistant_Anti/tree/verify/n3w-t1-r9-02-artifact-recovery-20261205) 保存。测试夹具使用专用容器及临时配置和数据目录。

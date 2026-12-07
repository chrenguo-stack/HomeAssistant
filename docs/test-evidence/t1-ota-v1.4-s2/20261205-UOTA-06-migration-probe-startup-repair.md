# UOTA-06 · 首次迁移 IPC 探针启动修复

2026-12-05（新加坡时间）。备用机完整探针的导入阶段耗时 4,178 毫秒，超过原 4 秒的子进程上限。同一 IPC 进程和宿主锁下，只导入独立底座的现场测量在 861 毫秒内成功。现场上一次尝试停在 `plan`，迁移授权未认领。 [备用机计时与停点](20261205-UOTA-06-spare-ipc-preflight-stop.md#备用机计时确认导入开销)

精确源提交 `b56285dc6229dc8a8e21b10326e2c68db9e85e04`，树 `068dd2611cf50256035fe6ec3e6f3a8b3e244b91`。迁移 PYZ 的入口识别 `--probe-updater-ipc` 后直接调用原底座的状态检查。其余命令进入原迁移执行器。IPC UID、进程与监听身份、状态判据和 4 秒门限保持原绑定。

```text
STATUS=REVIEW_ONLY
PHYSICAL_USE_READY=false
PRODUCTION_AUTHORITY=false
```

| 工件 | 精确绑定 |
| --- | --- |
| 修复迁移执行器 | `migration.pyz` SHA-256 `77d2a55556f080685d4df24f0f0adce044474be39577c90b2ae88df16de6c697` |
| 修复迁移 ZIP | `migration.zip` SHA-256 `c4f6ee067c7b16d0fbb8c092ece2c545364e9d24283dee0b39478c7874967b12`，迁移清单 `73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c` |
| 兼容前代 `0.1.0` | 内层 ZIP `f67895ae80b4b8eaf79cc2d8f3d55d42a3062c0598ad44cb2085b6c43ab8b55c`，清单 `505f30f7ea2195754b30c84d1c48400014202c3e4f6db171761f0429318c8786`。清单更新源提交，全部 13 件载荷字节与前一工件一致。PYZ `4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c`。 |
| 独立底座与冻结候选 | 独立底座 ZIP `83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2`。UOTA-05 候选保持源 `80e45af247bf260c2bd54e51acb7689a93d7bdeb`、原件 `15860198124` 与 PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` 的冻结绑定。 [UOTA-05 原件与验签](20261205-UOTA-05-exact-candidate-review.md) |

两次本地构建逐字节一致。独立读取器核对精确源码、两代普通包成员、12 件旧配套文件及冻结候选的原始签名。新增回归使用实际归档 R2、旧 Unix IPC、共享宿主锁和 UID 999，在固定时限内检查探针已使用底座并报告实际加载的模块。旧工件在新回归中被识别为仍在加载迁移模块。

修复提交的 461 项定向测试和 16 个断网场景均通过，包含首次迁移中断后的 R2 恢复以及冻结候选试运行失败后的兼容前代回退。

GitHub 独立复核与备用机只读 `plan` 按各自回执记录。现场迁移通过新执行器及清单重新绑定授权。后续签名试运行仍使用独立授权。

## GitHub 原件与备用机只读预检

GitHub 构建工件 `15907502860` 绑定源 `b56285dc6229dc8a8e21b10326e2c68db9e85e04`。原始传输 ZIP 为 409,979 字节，SHA-256 为 `020450090065f15e973a275cc74dd257882ea301d7a0d6c63b9909e3f15ea228`。已回下载原件并与本地精确构建的三件内部文件逐字节对照。 [构建作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47463669626/job/145495055197) · [迁移工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47463669626/artifacts/15907502860)

独立 Runner 完成原件复核、四个 systemd 单元语法校验和全部 16 个断网场景。回下载证据工件 `15907208386`，原始 ZIP 长 7,567 字节，SHA-256 为 `1cc009242d38a5ce48dbed9c9c38f06688603fd3a51b336b9c5e09fbfd148ad7`。绑定 JSON 和 16 个用例回执均已复核。 [独立复核作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47463669626/job/145495153145) · [证据原件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47463669626/artifacts/15907208386)

在 Mac 执行以下命令。命令复用既有备用机 SSH 身份，先校验外层及内层工件，再使用一个 SSH 会话在备用机新建暂存目录、再次校验并运行 `plan`。回传 `T1_STAGE` 和计划 JSON，供新清单的迁移授权绑定。

```bash
(
  set -euo pipefail
  printf '备用 T1 的现有 SSH 别名或 user@host: '
  IFS= read -r t1 </dev/tty
  printf '%s\n' "$t1" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
  cd "$(mktemp -d)"
  gh api repos/chrenguo-stack/HomeAssistant_Anti/actions/artifacts/15907502860/zip > migration-actions.zip
  shasum -a 256 -c <<'SHA'
020450090065f15e973a275cc74dd257882ea301d7a0d6c63b9909e3f15ea228  migration-actions.zip
SHA
  unzip -q migration-actions.zip
  shasum -a 256 -c <<'SHA'
77d2a55556f080685d4df24f0f0adce044474be39577c90b2ae88df16de6c697  migration.pyz
c4f6ee067c7b16d0fbb8c092ece2c545364e9d24283dee0b39478c7874967b12  migration.zip
73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c  manifest.json
SHA

  remote=$(cat <<'T1'
set -euo pipefail
umask 077
test "$(id -u)" -eq 0
key=$(/usr/bin/ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256)
test "$(printf '%s\n' "$key" | awk '{print $2}')" = 'SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE'
stage=$(realpath "$(mktemp -d /var/tmp/n3w-uota06.XXXXXXXX)")
echo "T1_STAGE=$stage"
cd "$stage"
tar --no-same-owner --no-same-permissions -xf - migration.pyz migration.zip
sha256sum -c <<'SHA'
77d2a55556f080685d4df24f0f0adce044474be39577c90b2ae88df16de6c697  migration.pyz
c4f6ee067c7b16d0fbb8c092ece2c545364e9d24283dee0b39478c7874967b12  migration.zip
SHA
chmod 0644 migration.pyz
chmod 0755 "$stage"
/usr/bin/python3 -I "$stage/migration.pyz" plan --package "$stage/migration.zip" \
  --manifest-sha256 73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c
T1
)
  quoted=$(printf '%s' "$remote" | sed "s/'/'\\\\''/g")
  COPYFILE_DISABLE=1 tar -cf - migration.pyz migration.zip |
    ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no "$t1" "/bin/bash -c '$quoted'"
)
```

`TEST_EVIDENCE_IDS=EV-20261205-029,EV-20261205-030,EV-20261205-031`

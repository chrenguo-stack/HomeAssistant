# 主机 OTA 首次公钥登记与离线签名

本流程用于 V1.4.1 标准交付的首个备用 T1 渠道。拟用 `https://ota.hahub.top/host/s1-06-test`，需要管理员确认该路径可以独立发布。云端工作区代理拒绝访问 `ota.hahub.top`，该限制未验证服务器自身的响应。节点目录 `/node/` 的发布格式需由节点更新器确定。沿用旧 HA 独立分发方式的设备仍读取它原有的索引格式与地址。

## 1. 在离线签名机登记公钥

在由发布负责人控制的 Linux 签名机上，使用 OpenSSL 3 和 Python 3。选择从未使用过的目录。生成受口令保护的 Ed25519 私钥时，OpenSSL 会在终端提示输入口令。登记材料只包含公钥和指纹。通过独立可信渠道核对 DER 公钥的 SHA-256，再批准这把密钥用于指定 OTA 渠道。

```bash
(
  set -eu
  umask 077
  signer_dir="$PWD/n3w-host-ota-signer"
  mkdir "$signer_dir"
  /usr/bin/openssl genpkey -algorithm ED25519 -aes-256-cbc -out "$signer_dir/signer.pem"
  /usr/bin/openssl pkey -in "$signer_dir/signer.pem" -pubout -outform DER -out "$signer_dir/signer-public.der"
  /usr/bin/openssl base64 -A -in "$signer_dir/signer-public.der"
  printf '\n'
  sha256sum "$signer_dir/signer-public.der"
)
```

保留私钥和口令在签名方。将公钥 DER、SHA-256 指纹、批准的 HTTPS 基础地址及最低索引序号写入登记记录。以本机生成的公钥构造待审阅的 `trust.json`。示例中的序号下限和路径须采用批准值，替换 shell 变量后再执行。

```bash
python3 - "$SIGNER_PUBLIC_DER" "$OTA_BASE_URL" "$MINIMUM_INDEX_SEQUENCE" > trust.json <<'PY'
import base64
import json
import sys
from pathlib import Path

public_key, base_url, minimum = sys.argv[1:]
print(json.dumps({
    "schema": "gh.n3w-t1-ota-release-trust/1",
    "base_url": base_url,
    "minimum_index_sequence": int(minimum),
    "public_key_der_base64": base64.b64encode(Path(public_key).read_bytes()).decode("ascii"),
}, indent=2))
PY
```

备用 T1 实际登记前，由操作员核对设备、现有受保护信任、回退备份和当前 OTA 空闲状态。宿主签名信任文件位于状态根下的 `signed-releases/trust.json`，由宿主管理员以私有文件权限安装。服务器 TLS 证书单独由 T1 的系统 CA 验证。

## 2. 绑定一次精确迁移并离线签名

云端 CI 构建 ARM64 原件。为同一个候选准备 `release.json`、`target.json`、`compatibility.json` 与匹配的镜像 TAR。候选清单写入实测的三组件前代、精确目标工件、兼容性及回滚依据、到期时间。审批人从备用机只读采样获取当前索引序号高水位和签名信任，首次发布选择严格高于该高水位并满足最低策略的序号。

首笔建议用 Manager，精确候选原件是 [PR #12 原生 ARM64 工件 15733014507](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/artifacts/15733014507)，源码为 `051ee767a901b52131386470ed8d5fa96a82d2f7`，GitHub ZIP SHA-256 为 `5929b89197feb402961d092ddaa15b57fb8dedb65171be4715a0716a71d49a15`。以能匹配备用机当前已接受组合和实测三组件身份的最终清单送签。

在归档提交的仓库根目录运行离线签名工具。下列大写变量分别指登记后的信任策略、公钥指纹、离线私钥、候选目录、镜像 TAR、批准序号、实测序号高水位和新的输出目录。OpenSSL 生成两个独立的 64 字节 Ed25519 签名，工具随后调用项目已有校验器，核对签名、清单 SHA-256、兼容性和镜像的实际内容。

```bash
PYTHONPATH="$PWD/tools" python3 tools/execution_packages/n3w/t1_ota_s1_06/build_host_ota_channel.py \
  --trust-policy "$TRUST_JSON" \
  --signer-sha256 "$SIGNER_SHA256" \
  --private-key "$SIGNER_PRIVATE_PEM" \
  --candidate "$CANDIDATE_DIR" \
  --image-tar "$IMAGE_TAR" \
  --sequence "$NEXT_SEQUENCE" \
  --highest-observed "$HIGHEST_OBSERVED" \
  --output "$CHANNEL_DIR"
```

成功输出 `HOST_OTA_CHANNEL_SIGNED`、公钥指纹、清单 SHA-256、索引序号与镜像 SHA-256。输出目录中的文件按相对路径上传到约定的基础地址。目录中有 `index.json`、`index.json.sig`、`releases/<清单 SHA-256>/release.json`、同路径的签名与兼容性文件，以及清单指定路径的镜像 TAR。离线私钥、设备信任策略及宿主批准留在各自受保护的位置。

## 3. 返回备用 T1 验证自动分发

管理员先发布清单、签名、兼容性文件及镜像，再切换索引及其签名。已有渠道更新时，将两份索引文件作为同一次发布切换。静态服务应对备用 T1 直接返回 HTTPS 200 原始文件字节，用系统信任链验证，无需登录。保留镜像与发布版本的原始字节，索引及其签名避免缓存造成新旧交叉。

首次联调从备用 T1 读取两个索引文件，核对状态码、证书、签名及清单绑定。随后给宿主下发审批绑定，至少包含已批准清单摘要、兼容性和精确前代资料。由宿主用登记的公钥获取、验证并准备候选，准备成功后从 HA 点一次升级，并核对目标提交、同伴、服务健康和恢复结果。发布索引只是提供候选目录，宿主继续按现有流程独立检查本地批准和安装授权。

[现行签名发布合同](N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md) · [当前 S1 执行计划](N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#s1-06--统一产品入口与只读状态)

## 验证记录

2026-12-04，离线集成测试使用隔离密钥及此前核验过的 ARM64 历史工件，生成并读回六个发布文件。拒绝重复序号、错误公钥指纹、与公钥不匹配的私钥、不匹配的镜像和改动过的兼容性依据，已有输出目录也通过覆盖保护检查。同一测试用项目验签器重新读回发布索引、清单签名和镜像归档。精确产品源码的签名合同和下载回归为 115 通过、1 跳过。默认受限 umask 下，六项旧 HA 下载夹具缺少导出目录模式要求，使用项目测试所需的 shell 局部 `umask 022` 重跑通过。

真实发布方待生成并登记公钥，备用 T1 的现场前代与索引高水位待刷新。此时真实渠道索引和签名尚未生成或上传。证据 `EV-20261204-003`。

#include "n3w_registration_portal.h"

#include <algorithm>
#include <array>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#include "esphome/components/json/json_util.h"
#include "esp_timer.h"
#include "lwip/inet.h"
#include "lwip/sockets.h"
#include "mbedtls/base64.h"

namespace esphome::greenhouse_n3w_core {
namespace {

constexpr uint16_t kRegistrationPortalPort = 47113;
constexpr std::size_t kScanTokenBytes = 16;
constexpr std::size_t kMaxActionBodyBytes = 512;
constexpr std::size_t kMaxOtaManifestBodyBytes = 48 * 1024;
constexpr std::size_t kOtaUploadChunkBytes = 4096;
constexpr uint32_t kMinDynamicRequestIntervalMs = 100;

const char kPortalPage[] = R"HTML(<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>设备管理与联机注册</title>
<style>
body{font-family:sans-serif;margin:1.5rem;max-width:34rem}
button{display:block;font-size:1.05rem;padding:.7rem 1rem;margin:.6rem 0;max-width:100%}
#status,#otaStatus{margin-top:.8rem}
.hint{font-size:.95rem;line-height:1.5}
.card{border-top:1px solid #ccc;margin-top:1.5rem;padding-top:1rem}
label{display:block;margin:.4rem 0;font-size:.9rem}
</style>
</head>
<body>
<h1 id="title">联机注册</h1>
<p id="node"></p>
<p id="status">正在读取设备状态…</p>
<div id="choices"></div>
<section id="ota" class="card">
<h2>固件更新</h2>
<p id="otaVer" class="hint">正在读取固件版本…</p>
<p id="otaStatus"></p>
<div id="otaActions"></div>
<details>
<summary>无外网兜底：本地上传签名固件包</summary>
<p class="hint">需同时选择官方签名的 release.json、release.json.sig 与 firmware.ota.bin。</p>
<label>release.json <input id="fRel" type="file" accept=".json"></label>
<label>release.json.sig <input id="fSig" type="file"></label>
<label>firmware.ota.bin <input id="fBin" type="file" accept=".bin"></label>
<button id="btnUpload" type="button">校验并上传本地签名包</button>
</details>
</section>
<script>
(() => {
  const titleEl = document.getElementById("title");
  const node = document.getElementById("node");
  const out = document.getElementById("status");
  const choices = document.getElementById("choices");
  const otaVer = document.getElementById("otaVer");
  const otaStatus = document.getElementById("otaStatus");
  const otaActions = document.getElementById("otaActions");
  const btnUpload = document.getElementById("btnUpload");
  const params = new URLSearchParams(location.hash.slice(1));
  const token = params.get("t");
  history.replaceState(null, "", location.pathname);
  let stopped = false;
  let countdownTimer = null;
  let otaTimer = null;

  if (!token) {
    out.textContent = "二维码已失效，请重新扫码";
    return;
  }

  const post = async (path, extra = {}) => {
    const response = await fetch(path, {
      method: "POST",
      cache: "no-store",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(Object.assign({
        schema: "gh.registration.portal-action/1",
        token: token
      }, extra))
    });
    const body = await response.json();
    return {response, body};
  };

  const clearCountdown = () => {
    if (countdownTimer !== null) {
      clearInterval(countdownTimer);
      countdownTimer = null;
    }
  };

  const clearChoices = () => {
    clearCountdown();
    while (choices.firstChild) choices.removeChild(choices.firstChild);
  };

  const addHint = (text) => {
    const hint = document.createElement("p");
    hint.className = "hint";
    hint.textContent = text;
    choices.appendChild(hint);
  };

  const addButton = (label, handler) => {
    const button = document.createElement("button");
    button.textContent = label;
    button.onclick = handler;
    choices.appendChild(button);
    return button;
  };

  const pollSoon = (delay = 250) => {
    stopped = false;
    setTimeout(poll, delay);
  };

  const showFindButton = () => {
    clearChoices();
    addButton("寻找主机", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      out.textContent = "正在查找主机";
      try {
        const result = await post("/api/v1/register/start");
        if (result.response.status === 429) {
          out.textContent = "请稍候";
          pollSoon(150);
          return;
        }
        if (!result.response.ok) {
          if (result.body.reason === "registration_in_progress") {
            out.textContent = "正在读取当前注册状态";
            pollSoon();
            return;
          }
          throw new Error("start rejected");
        }
        pollSoon();
      } catch (_) {
        out.textContent = "操作失败，请重新扫码";
        button.disabled = false;
      }
    });
  };

  const showRetryButton = () => {
    addButton("重新寻找主机", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      out.textContent = "正在查找主机";
      try {
        const result = await post("/api/v1/register/retry");
        if (result.response.status === 429) {
          out.textContent = "请稍候";
          pollSoon(150);
          return;
        }
        if (!result.response.ok) throw new Error("retry rejected");
        pollSoon();
      } catch (_) {
        button.disabled = false;
      }
    });
  };

  const selectCandidate = async (candidate) => {
    clearChoices();
    out.textContent = "正在选择主机";
    try {
      const result = await post("/api/v1/register/confirm", {
        candidate_id: candidate.id
      });
      if (result.response.status === 429) {
        out.textContent = "请稍候";
        pollSoon(150);
        return;
      }
      if (!result.response.ok) {
        if (result.body.reason === "candidate_stale") {
          out.textContent = "E07 主机信息已失效";
          stopped = true;
          showRetryButton();
          return;
        }
        if (result.body.reason === "selection_not_ready") {
          out.textContent = "正在读取当前注册状态";
          pollSoon(150);
          return;
        }
        out.textContent = "操作失败，请重新寻找主机";
        stopped = true;
        showRetryButton();
        return;
      }
      pollSoon(150);
    } catch (_) {
      out.textContent = "操作失败，请重新寻找主机";
      stopped = true;
      showRetryButton();
    }
  };

  const beginRegistration = async () => {
    clearChoices();
    out.textContent = "正在开始注册";
    try {
      const result = await post("/api/v1/register/begin");
      if (result.response.status === 429) {
        out.textContent = "请稍候";
        pollSoon(150);
        return;
      }
      if (!result.response.ok) {
        if (result.body.reason === "registration_in_progress" ||
            result.body.reason === "selection_not_ready") {
          out.textContent = "正在读取当前注册状态";
          pollSoon();
          return;
        }
        if (result.body.reason === "candidate_stale") {
          out.textContent = "E07 主机信息已失效";
          stopped = true;
          showRetryButton();
          return;
        }
        out.textContent = "操作失败，请重新寻找主机";
        stopped = true;
        showRetryButton();
        return;
      }
      pollSoon();
    } catch (_) {
      out.textContent = "连接中断，请重新扫码";
      stopped = true;
    }
  };

  const render = async (body) => {
    clearChoices();
    if (typeof body.node_label === "string") {
      node.textContent = body.node_label;
    }

    if (body.status === "maintenance_only") {
      titleEl.textContent = "离线维护模式";
      out.textContent = "设备当前处于受限离线维护模式（仅允许查看状态与安装官方签名固件，禁止修改主机绑定）。";
      stopped = true;
      return;
    }

    if (body.status === "idle") {
      out.textContent = "准备就绪";
      stopped = true;
      showFindButton();
      return;
    }

    if (body.status === "discovering") {
      out.textContent = "正在查找主机";
      return;
    }

    if (body.status === "wait_confirm") {
      out.textContent = "请选择温室主机";
      const list = Array.isArray(body.candidates) ? body.candidates : [];
      list.forEach(candidate => {
        addButton(candidate.label, () => selectCandidate(candidate));
      });
      return;
    }

    if (body.status === "candidate_selected") {
      const label = typeof body.selected_label === "string"
        ? body.selected_label
        : "温室主机";
      const expiresIn = Number.isInteger(body.expires_in_s)
        ? body.expires_in_s
        : 0;
      out.textContent = "已选择：" + label;
      if (expiresIn <= 0) {
        out.textContent = "E07 主机信息已失效";
        pollSoon(0);
        return;
      }
      addHint("点击“开始注册”后，注册过程不能主动终止。系统会自动完成，或在失败后返回错误信息。");
      let remaining = expiresIn;
      const button = addButton(
        "开始注册（" + remaining + "s）",
        beginRegistration
      );
      countdownTimer = setInterval(() => {
        remaining -= 1;
        if (remaining <= 0) {
          button.disabled = true;
          button.textContent = "开始注册（0s）";
          clearCountdown();
          pollSoon(0);
          return;
        }
        button.textContent = "开始注册（" + remaining + "s）";
      }, 1000);
      stopped = true;
      return;
    }

    if (body.status === "selected_pending_bootstrap") {
      out.textContent = "正在注册，请稍候";
      addHint("注册进行中，无需在设备屏幕上操作。");
      return;
    }

    if (body.status === "success") {
      out.textContent = "联机注册成功";
      addHint("设备已完成联机注册。");
      stopped = true;
      return;
    }

    if (body.status === "no_candidate") {
      out.textContent = "E01 未找到主机";
      addHint("请确认温室主机已开机并与设备处于同一网络。");
      stopped = true;
      showRetryButton();
      return;
    }

    if (body.status === "error") {
      const code = typeof body.error_code === "string" ? body.error_code : "E06";
      const message = typeof body.message === "string" ? body.message : "注册失败";
      out.textContent = code + " " + message;
      addHint("请根据提示检查后重新寻找主机。");
      stopped = true;
      showRetryButton();
      return;
    }

    out.textContent = "准备就绪";
    stopped = true;
    showFindButton();
  };

  const toBase64 = (buf) => {
    const bytes = new Uint8Array(buf);
    let bin = "";
    for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  };

  const renderOta = (b) => {
    otaVer.textContent = "当前版本：" + (b.fw_version || "-") + " (#" + (b.fw_build_seq || 0) + ")";
    if (!b.public_key_configured) {
      otaStatus.textContent = "当前固件未配置官方验签公钥，已拒绝升级。";
      return;
    }
    if (b.reboot_pending || b.state === "REBOOTING") {
      otaStatus.textContent = "固件写入校验完成，设备正在重启切换新版本…";
      return;
    }
    if (b.busy) {
      otaStatus.textContent = "升级处理中（" + (b.state || "") + " " + (b.progress_pct || 0) + "%）";
    } else if (b.state === "ALREADY_INSTALLED") {
      otaStatus.textContent = "当前已是最新版本，无需重复安装。";
    } else if (b.error_code) {
      otaStatus.textContent = "上次操作未完成：" + b.error_code;
    } else if (b.update_available) {
      otaStatus.textContent = "发现新版本：" + b.available_fw_version + " (#" + b.available_fw_build_seq + ") " + (b.available_release_notes || "");
    } else {
      otaStatus.textContent = "可在线检查官方签名更新或上传本地签名包。";
    }
    while (otaActions.firstChild) otaActions.removeChild(otaActions.firstChild);
    const chk = document.createElement("button");
    chk.textContent = "检查在线更新";
    chk.disabled = !!b.busy;
    chk.onclick = async () => {
      chk.disabled = true;
      otaStatus.textContent = "正在连接官方渠道检查并验签…";
      try {
        const res = await post("/api/v1/ota/check");
        if (!res.response.ok) {
          otaStatus.textContent = "检查失败：" + (res.body.reason || res.response.status);
        }
      } catch (_) {
        otaStatus.textContent = "网络请求失败";
      }
      scheduleOtaPoll(600);
    };
    otaActions.appendChild(chk);
    if (b.update_available && !b.busy) {
      const ins = document.createElement("button");
      ins.textContent = "立即安装在线更新";
      ins.onclick = async () => {
        ins.disabled = true;
        otaStatus.textContent = "正在流式下载并验签写入…";
        try {
          const res = await post("/api/v1/ota/install-online");
          if (!res.response.ok) {
            otaStatus.textContent = "启动安装失败：" + (res.body.reason || res.response.status);
          }
        } catch (_) {
          otaStatus.textContent = "网络请求失败";
        }
        scheduleOtaPoll(500);
      };
      otaActions.appendChild(ins);
    }
  };

  const scheduleOtaPoll = (ms) => {
    if (otaTimer !== null) clearTimeout(otaTimer);
    otaTimer = setTimeout(pollOta, ms);
  };

  const pollOta = async () => {
    try {
      const res = await post("/api/v1/ota/status");
      if (res.response.status === 429) {
        scheduleOtaPoll(500);
        return;
      }
      if (!res.response.ok) return;
      renderOta(res.body);
      if (res.body.busy || res.body.reboot_pending) {
        scheduleOtaPoll(800);
      }
    } catch (_) {}
  };

  btnUpload.onclick = async () => {
    const fRel = document.getElementById("fRel").files[0];
    const fSig = document.getElementById("fSig").files[0];
    const fBin = document.getElementById("fBin").files[0];
    if (!fRel || !fSig || !fBin) {
      otaStatus.textContent = "请同时选择 release.json、release.json.sig 与 firmware.ota.bin";
      return;
    }
    btnUpload.disabled = true;
    otaStatus.textContent = "正在验证签名清单…";
    try {
      const relB64 = toBase64(await fRel.arrayBuffer());
      const sigB64 = toBase64(await fSig.arrayBuffer());
      const mRes = await post("/api/v1/ota/upload-manifest", {
        release_json_b64: relB64,
        release_sig_b64: sigB64
      });
      if (!mRes.response.ok) {
        otaStatus.textContent = "签名校验拒绝：" + (mRes.body.reason || mRes.response.status);
        btnUpload.disabled = false;
        return;
      }
      otaStatus.textContent = "签名通过，正在流式上传固件…";
      const fRes = await fetch("/api/v1/ota/upload-firmware", {
        method: "POST",
        cache: "no-store",
        headers: {
          "Content-Type": "application/octet-stream",
          "X-OTA-Token": token,
          "X-OTA-Session": mRes.body.session_id
        },
        body: fBin
      });
      const fBody = await fRes.json();
      if (!fRes.ok) {
        otaStatus.textContent = "固件写入失败：" + (fBody.reason || fRes.status);
        btnUpload.disabled = false;
        return;
      }
      otaStatus.textContent = "固件校验通过，设备即将重启…";
      scheduleOtaPoll(800);
    } catch (_) {
      otaStatus.textContent = "本地上传失败，请重试";
      btnUpload.disabled = false;
    }
  };

  const poll = async () => {
    if (stopped) return;
    try {
      const result = await post("/api/v1/register/status");
      if (result.response.status === 429) {
        setTimeout(poll, 500);
        return;
      }
      if (!result.response.ok) throw new Error("status rejected");
      await render(result.body);
      if (!stopped) setTimeout(poll, 750);
    } catch (_) {
      out.textContent = "二维码已失效，请重新扫码";
      stopped = true;
    }
  };

  scheduleOtaPoll(300);
  poll();
})();
</script>
</body>
</html>)HTML";

std::string base64url_encode(const uint8_t *data, std::size_t size) {
  if (data == nullptr || size == 0) return {};
  std::vector<uint8_t> encoded(((size + 2U) / 3U) * 4U + 1U, 0);
  std::size_t written = 0;
  if (mbedtls_base64_encode(
          encoded.data(),
          encoded.size(),
          &written,
          data,
          size) != 0) {
    return {};
  }
  std::string output(
      reinterpret_cast<const char *>(encoded.data()),
      written);
  for (char &ch : output) {
    if (ch == '+') ch = '-';
    if (ch == '/') ch = '_';
  }
  while (!output.empty() && output.back() == '=') output.pop_back();
  return output;
}

bool constant_time_equal(const std::string &left, const std::string &right) {
  const std::size_t max_size =
      left.size() > right.size() ? left.size() : right.size();
  uint8_t diff = static_cast<uint8_t>(left.size() ^ right.size());
  for (std::size_t index = 0; index < max_size; ++index) {
    const uint8_t lhs =
        index < left.size() ? static_cast<uint8_t>(left[index]) : 0U;
    const uint8_t rhs =
        index < right.size() ? static_cast<uint8_t>(right[index]) : 0U;
    diff = static_cast<uint8_t>(diff | (lhs ^ rhs));
  }
  return diff == 0U;
}

bool parse_ipv4(const std::string &value, uint32_t *address) {
  if (address == nullptr || value.empty()) return false;
  in_addr parsed{};
  if (inet_pton(AF_INET, value.c_str(), &parsed) != 1 ||
      parsed.s_addr == 0U) {
    return false;
  }
  *address = parsed.s_addr;
  return true;
}

const char *stage_name(RegistrationPortalStage stage) {
  switch (stage) {
    case RegistrationPortalStage::DISCOVERING:
      return "discovering";
    case RegistrationPortalStage::WAIT_CONFIRM:
      return "wait_confirm";
    case RegistrationPortalStage::CANDIDATE_SELECTED:
      return "candidate_selected";
    case RegistrationPortalStage::SELECTED_PENDING_BOOTSTRAP:
      return "selected_pending_bootstrap";
    case RegistrationPortalStage::SUCCESS:
      return "success";
    case RegistrationPortalStage::ERROR_NO_CANDIDATE:
      return "no_candidate";
    case RegistrationPortalStage::ERROR:
      return "error";
    case RegistrationPortalStage::IDLE:
    default:
      return "idle";
  }
}

}  // namespace

RegistrationPortal::RegistrationPortal(
    RegistrationPortalRandom *random,
    RegistrationPortalState *state)
    : random_(random), state_(state) {}

RegistrationPortal::~RegistrationPortal() {
  stop();
}

uint64_t RegistrationPortal::monotonic_ms_() {
  const int64_t now_us = esp_timer_get_time();
  return now_us <= 0 ? 0U : static_cast<uint64_t>(now_us / 1000);
}

RegistrationPortalStage RegistrationPortal::discovery_stage() const {
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  return discovery_stage_;
}

void RegistrationPortal::set_discovery_in_progress() {
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  candidates_.clear();
  selected_candidate_id_.clear();
  error_code_.clear();
  error_message_.clear();
  discovery_stage_ = RegistrationPortalStage::DISCOVERING;
}

void RegistrationPortal::set_node_label(const std::string &node_label) {
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  node_label_ = node_label;
}

void RegistrationPortal::set_candidates(
    const std::vector<RegistrationPortalCandidateView> &candidates) {
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  candidates_ = candidates;
  selected_candidate_id_.clear();
  error_code_.clear();
  error_message_.clear();
  discovery_stage_ = candidates_.empty()
                         ? RegistrationPortalStage::ERROR_NO_CANDIDATE
                         : RegistrationPortalStage::WAIT_CONFIRM;
}

void RegistrationPortal::set_no_candidates() {
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  candidates_.clear();
  selected_candidate_id_.clear();
  error_code_ = "E01";
  error_message_ = "未找到主机";
  discovery_stage_ = RegistrationPortalStage::ERROR_NO_CANDIDATE;
}

void RegistrationPortal::set_registration_success() {
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  candidates_.clear();
  selected_candidate_id_.clear();
  error_code_.clear();
  error_message_.clear();
  discovery_stage_ = RegistrationPortalStage::SUCCESS;
}

void RegistrationPortal::set_registration_error(
    const std::string &error_code,
    const std::string &message) {
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  candidates_.clear();
  selected_candidate_id_.clear();
  error_code_ = error_code;
  error_message_ = message;
  discovery_stage_ = RegistrationPortalStage::ERROR;
}

void RegistrationPortal::clear_discovery_session() {
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  candidates_.clear();
  selected_candidate_id_.clear();
  error_code_.clear();
  error_message_.clear();
  discovery_stage_ = RegistrationPortalStage::IDLE;
  scan_trigger_pending_.store(false, std::memory_order_release);
}

bool RegistrationPortal::take_selected_candidate_id(
    std::string *candidate_id) {
  if (candidate_id == nullptr) return false;
  std::lock_guard<std::mutex> lock(discovery_mutex_);
  if (discovery_stage_ !=
          RegistrationPortalStage::SELECTED_PENDING_BOOTSTRAP ||
      selected_candidate_id_.empty()) {
    return false;
  }
  *candidate_id = selected_candidate_id_;
  selected_candidate_id_.clear();
  return true;
}

bool RegistrationPortal::rotate_token_() {
  if (random_ == nullptr) return false;
  std::array<uint8_t, kScanTokenBytes> raw{};
  if (!random_->fill_registration_random(raw.data(), raw.size())) {
    return false;
  }
  scan_token_ = base64url_encode(raw.data(), raw.size());
  return !scan_token_.empty();
}

bool RegistrationPortal::start_(
    const std::string &local_ipv4,
    const std::string &subnet_mask) {
  uint32_t local_addr = 0;
  uint32_t mask_addr = 0;
  if (!parse_ipv4(local_ipv4, &local_addr) ||
      !parse_ipv4(subnet_mask, &mask_addr) ||
      mask_addr == 0U ||
      random_ == nullptr) {
    return false;
  }
  if (!rotate_token_()) return false;

  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = kRegistrationPortalPort;
  config.max_uri_handlers = 14;
  config.lru_purge_enable = true;
  config.stack_size = 8192;

  httpd_handle_t server = nullptr;
  if (httpd_start(&server, &config) != ESP_OK || server == nullptr) {
    scan_token_.clear();
    return false;
  }

  const auto register_uri = [&](const char *uri, httpd_method_t method,
                                esp_err_t (*handler)(httpd_req_t *)) {
    httpd_uri_t route{};
    route.uri = uri;
    route.method = method;
    route.handler = handler;
    route.user_ctx = this;
    return httpd_register_uri_handler(server, &route) == ESP_OK;
  };

  if (!register_uri(
          "/register",
          HTTP_GET,
          &RegistrationPortal::register_page_handler_) ||
      !register_uri(
          "/api/v1/register/start",
          HTTP_POST,
          &RegistrationPortal::start_handler_) ||
      !register_uri(
          "/api/v1/register/status",
          HTTP_POST,
          &RegistrationPortal::status_handler_) ||
      !register_uri(
          "/api/v1/register/confirm",
          HTTP_POST,
          &RegistrationPortal::confirm_handler_) ||
      !register_uri(
          "/api/v1/register/begin",
          HTTP_POST,
          &RegistrationPortal::begin_handler_) ||
      !register_uri(
          "/api/v1/register/retry",
          HTTP_POST,
          &RegistrationPortal::retry_handler_) ||
      !register_uri(
          "/api/v1/ota/status",
          HTTP_POST,
          &RegistrationPortal::ota_status_handler_) ||
      !register_uri(
          "/api/v1/ota/check",
          HTTP_POST,
          &RegistrationPortal::ota_check_handler_) ||
      !register_uri(
          "/api/v1/ota/install-online",
          HTTP_POST,
          &RegistrationPortal::ota_install_online_handler_) ||
      !register_uri(
          "/api/v1/ota/upload-manifest",
          HTTP_POST,
          &RegistrationPortal::ota_upload_manifest_handler_) ||
      !register_uri(
          "/api/v1/ota/upload-firmware",
          HTTP_POST,
          &RegistrationPortal::ota_upload_firmware_handler_)) {
    httpd_stop(server);
    scan_token_.clear();
    return false;
  }

  server_ = server;
  local_ipv4_ = local_ipv4;
  subnet_mask_ = subnet_mask;
  local_addr_ = local_addr;
  mask_addr_ = mask_addr;
  scan_trigger_pending_.store(false, std::memory_order_release);
  last_dynamic_request_ms_.store(0, std::memory_order_release);
  candidate_stale_event_pending_.store(false, std::memory_order_release);
  candidate_list_expired_event_pending_.store(false, std::memory_order_release);
  clear_discovery_session();
  qr_payload_ =
      "http://" + local_ipv4_ + ":" +
      std::to_string(kRegistrationPortalPort) +
      "/register#t=" + scan_token_;
  return true;
}

bool RegistrationPortal::ensure_running(
    const std::string &local_ipv4,
    const std::string &subnet_mask) {
  if (server_ != nullptr &&
      local_ipv4 == local_ipv4_ &&
      subnet_mask == subnet_mask_) {
    return true;
  }
  stop();
  return start_(local_ipv4, subnet_mask);
}

void RegistrationPortal::stop() {
  if (server_ != nullptr) {
    httpd_stop(server_);
    server_ = nullptr;
  }
  local_ipv4_.clear();
  subnet_mask_.clear();
  local_addr_ = 0U;
  mask_addr_ = 0U;
  if (!scan_token_.empty()) {
    std::fill(scan_token_.begin(), scan_token_.end(), '\0');
    scan_token_.clear();
  }
  qr_payload_.clear();
  scan_trigger_pending_.store(false, std::memory_order_release);
  last_dynamic_request_ms_.store(0, std::memory_order_release);
  candidate_stale_event_pending_.store(false, std::memory_order_release);
  candidate_list_expired_event_pending_.store(false, std::memory_order_release);
  clear_discovery_session();
}

bool RegistrationPortal::request_is_local_(httpd_req_t *request) const {
  if (request == nullptr || local_addr_ == 0U || mask_addr_ == 0U ||
      state_ == nullptr || !state_->registration_portal_allowed()) {
    return false;
  }
  const int socket_fd = httpd_req_to_sockfd(request);
  if (socket_fd < 0) return false;
  sockaddr_in peer{};
  socklen_t peer_length = sizeof(peer);
  if (getpeername(
          socket_fd,
          reinterpret_cast<sockaddr *>(&peer),
          &peer_length) != 0 ||
      peer.sin_family != AF_INET ||
      peer.sin_addr.s_addr == 0U) {
    return false;
  }
  return (peer.sin_addr.s_addr & mask_addr_) ==
         (local_addr_ & mask_addr_);
}

bool RegistrationPortal::request_rate_allowed_() {
  const int64_t now_us = esp_timer_get_time();
  if (now_us <= 0) return false;
  const uint32_t now_ms =
      static_cast<uint32_t>(now_us / 1000);
  const uint32_t previous =
      last_dynamic_request_ms_.exchange(
          now_ms, std::memory_order_acq_rel);
  return previous == 0U ||
         static_cast<uint32_t>(now_ms - previous) >=
             kMinDynamicRequestIntervalMs;
}

bool RegistrationPortal::read_action_request_(
    httpd_req_t *request,
    bool require_candidate_id,
    std::string *candidate_id) {
  if (request == nullptr ||
      request->content_len <= 0 ||
      static_cast<std::size_t>(request->content_len) >
          kMaxActionBodyBytes) {
    return false;
  }

  std::string body(
      static_cast<std::size_t>(request->content_len),
      '\0');
  std::size_t offset = 0;
  while (offset < body.size()) {
    const int received = httpd_req_recv(
        request,
        body.data() + offset,
        body.size() - offset);
    if (received <= 0) return false;
    offset += static_cast<std::size_t>(received);
  }

  JsonDocument document = json::parse_json(body);
  JsonObjectConst root = document.as<JsonObjectConst>();
  const std::size_t expected_fields = require_candidate_id ? 3U : 2U;
  if (root.isNull() ||
      root.size() != expected_fields ||
      !root["schema"].is<const char *>() ||
      !root["token"].is<const char *>()) {
    return false;
  }
  const char *schema = root["schema"].as<const char *>();
  const char *token = root["token"].as<const char *>();
  if (schema == nullptr || token == nullptr ||
      std::strcmp(
          schema,
          "gh.registration.portal-action/1") != 0 ||
      !constant_time_equal(token, scan_token_)) {
    return false;
  }

  if (!require_candidate_id) {
    if (candidate_id != nullptr) candidate_id->clear();
    return true;
  }
  if (candidate_id == nullptr ||
      !root["candidate_id"].is<const char *>()) {
    return false;
  }
  const char *raw_candidate_id =
      root["candidate_id"].as<const char *>();
  if (raw_candidate_id == nullptr ||
      raw_candidate_id[0] == '\0' ||
      std::strlen(raw_candidate_id) > 16U) {
    return false;
  }
  *candidate_id = raw_candidate_id;
  return true;
}

esp_err_t RegistrationPortal::send_json_(
    httpd_req_t *request,
    const char *status,
    const char *body) const {
  if (request == nullptr || status == nullptr || body == nullptr) {
    return ESP_FAIL;
  }
  httpd_resp_set_status(request, status);
  httpd_resp_set_type(request, "application/json; charset=utf-8");
  httpd_resp_set_hdr(request, "Cache-Control", "no-store");
  httpd_resp_set_hdr(request, "Pragma", "no-cache");
  return httpd_resp_sendstr(request, body);
}

esp_err_t RegistrationPortal::send_json_(
    httpd_req_t *request,
    const char *status,
    const std::string &body) const {
  return send_json_(request, status, body.c_str());
}

esp_err_t RegistrationPortal::handle_register_page_(
    httpd_req_t *request) {
  if (!request_is_local_(request)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"source_not_local\"}");
  }
  httpd_resp_set_type(request, "text/html; charset=utf-8");
  httpd_resp_set_hdr(request, "Cache-Control", "no-store");
  httpd_resp_set_hdr(request, "Pragma", "no-cache");
  httpd_resp_set_hdr(
      request,
      "Content-Security-Policy",
      "default-src 'none'; script-src 'unsafe-inline'; "
      "style-src 'unsafe-inline'; connect-src 'self'; "
      "base-uri 'none'; form-action 'none'");
  return httpd_resp_send(
      request,
      kPortalPage,
      HTTPD_RESP_USE_STRLEN);
}

esp_err_t RegistrationPortal::handle_start_(httpd_req_t *request) {
  if (!request_is_local_(request) ||
      !read_action_request_(request, false, nullptr)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (maintenance_only_.load(std::memory_order_acquire)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"maintenance_only_mode\"}");
  }
  if (!request_rate_allowed_()) {
    return send_json_(
        request,
        "429 Too Many Requests",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"rate_limited\"}");
  }

  bool accepted = false;
  {
    std::lock_guard<std::mutex> lock(discovery_mutex_);
    if (discovery_stage_ == RegistrationPortalStage::IDLE ||
        discovery_stage_ == RegistrationPortalStage::ERROR_NO_CANDIDATE ||
        discovery_stage_ == RegistrationPortalStage::ERROR) {
      candidates_.clear();
      selected_candidate_id_.clear();
      error_code_.clear();
      error_message_.clear();
      discovery_stage_ = RegistrationPortalStage::DISCOVERING;
      scan_trigger_pending_.store(true, std::memory_order_release);
      accepted = true;
    }
  }

  if (!accepted) {
    return send_json_(
        request,
        "409 Conflict",
        "{\"schema\":\"gh.registration.portal-result/1\","
        "\"status\":\"not_ready\","
        "\"reason\":\"registration_in_progress\"}");
  }

  return send_json_(
      request,
      "202 Accepted",
      "{\"schema\":\"gh.registration.portal-result/1\","
      "\"status\":\"accepted\",\"next\":\"discovery\"}");
}

esp_err_t RegistrationPortal::handle_status_(httpd_req_t *request) {
  if (!request_is_local_(request) ||
      !read_action_request_(request, false, nullptr)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (!request_rate_allowed_()) {
    return send_json_(
        request,
        "429 Too Many Requests",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"rate_limited\"}");
  }
  if (maintenance_only_.load(std::memory_order_acquire)) {
    std::string label;
    {
      std::lock_guard<std::mutex> lock(discovery_mutex_);
      label = node_label_;
    }
    const std::string body = json::build_json([&](JsonObject root) {
      root["schema"] = "gh.registration.portal-status/1";
      root["status"] = "maintenance_only";
      root["node_label"] = label;
    });
    return send_json_(request, "200 OK", body);
  }

  RegistrationPortalStage stage;
  std::string node_label;
  std::vector<RegistrationPortalCandidateView> candidates;
  std::string selected_label;
  uint32_t selected_expires_in_s = 0;
  std::string error_code;
  std::string error_message;
  const uint64_t now_ms = monotonic_ms_();
  {
    std::lock_guard<std::mutex> lock(discovery_mutex_);
    if (discovery_stage_ == RegistrationPortalStage::WAIT_CONFIRM) {
      candidates_.erase(
          std::remove_if(
              candidates_.begin(),
              candidates_.end(),
              [&](const RegistrationPortalCandidateView &candidate) {
                return candidate.expires_at_ms == 0U ||
                       now_ms == 0U ||
                       now_ms >= candidate.expires_at_ms;
              }),
          candidates_.end());
      if (candidates_.empty()) {
        error_code_ = "E01";
        error_message_ = "未找到主机";
        discovery_stage_ = RegistrationPortalStage::ERROR_NO_CANDIDATE;
        candidate_list_expired_event_pending_.store(
            true, std::memory_order_release);
      }
    } else if (
        discovery_stage_ == RegistrationPortalStage::CANDIDATE_SELECTED) {
      const auto found = std::find_if(
          candidates_.begin(),
          candidates_.end(),
          [&](const RegistrationPortalCandidateView &candidate) {
            return candidate.id == selected_candidate_id_ &&
                   candidate.expires_at_ms > now_ms;
          });
      if (found == candidates_.end()) {
        error_code_ = "E07";
        error_message_ = "主机信息已失效";
        discovery_stage_ = RegistrationPortalStage::ERROR;
        candidate_stale_event_pending_.store(
            true, std::memory_order_release);
      } else {
        selected_label = found->label;
        const uint64_t remaining_ms = found->expires_at_ms - now_ms;
        selected_expires_in_s = static_cast<uint32_t>(
            (remaining_ms - 1U) / 1000U);
      }
    }
    stage = discovery_stage_;
    node_label = node_label_;
    candidates = candidates_;
    error_code = error_code_;
    error_message = error_message_;
  }

  const std::string body = json::build_json([&](JsonObject root) {
    root["schema"] = "gh.registration.portal-status/1";
    root["status"] = stage_name(stage);
    root["node_label"] = node_label;
    if (stage == RegistrationPortalStage::WAIT_CONFIRM) {
      JsonArray values = root["candidates"].to<JsonArray>();
      for (const RegistrationPortalCandidateView &candidate : candidates) {
        JsonObject item = values.add<JsonObject>();
        item["id"] = candidate.id;
        item["label"] = candidate.label;
      }
    } else if (stage == RegistrationPortalStage::CANDIDATE_SELECTED) {
      root["selected_label"] = selected_label;
      root["expires_in_s"] = selected_expires_in_s;
    } else if (stage == RegistrationPortalStage::ERROR_NO_CANDIDATE) {
      root["error_code"] = "E01";
      root["message"] = "未找到主机";
    } else if (stage == RegistrationPortalStage::ERROR) {
      root["error_code"] = error_code.empty() ? "E06" : error_code;
      root["message"] =
          error_message.empty() ? "注册失败" : error_message;
    }
  });
  return send_json_(request, "200 OK", body);
}

esp_err_t RegistrationPortal::handle_confirm_(httpd_req_t *request) {
  std::string candidate_id;
  if (!request_is_local_(request) ||
      !read_action_request_(request, true, &candidate_id)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (maintenance_only_.load(std::memory_order_acquire)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"maintenance_only_mode\"}");
  }
  if (!request_rate_allowed_()) {
    return send_json_(
        request,
        "429 Too Many Requests",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"rate_limited\"}");
  }

  const uint64_t now_ms = monotonic_ms_();
  bool accepted = false;
  bool stale = false;
  {
    std::lock_guard<std::mutex> lock(discovery_mutex_);
    if (discovery_stage_ == RegistrationPortalStage::WAIT_CONFIRM &&
        now_ms != 0U) {
      const auto found = std::find_if(
          candidates_.begin(),
          candidates_.end(),
          [&](const RegistrationPortalCandidateView &candidate) {
            return candidate.id == candidate_id &&
                   candidate.expires_at_ms > now_ms;
          });
      if (found != candidates_.end()) {
        selected_candidate_id_ = candidate_id;
        found->expires_at_ms = now_ms + kRegistrationUserConfirmMs;
        error_code_.clear();
        error_message_.clear();
        discovery_stage_ = RegistrationPortalStage::CANDIDATE_SELECTED;
        accepted = true;
      } else {
        stale = true;
      }
    } else if (
        discovery_stage_ == RegistrationPortalStage::CANDIDATE_SELECTED &&
        selected_candidate_id_ == candidate_id) {
      accepted = true;
    }
  }

  if (!accepted) {
    if (stale) {
      candidate_stale_event_pending_.store(true, std::memory_order_release);
    }
    return send_json_(
        request,
        "409 Conflict",
        stale
            ? "{\"schema\":\"gh.registration.portal-result/1\","
              "\"status\":\"not_ready\","
              "\"reason\":\"candidate_stale\"}"
            : "{\"schema\":\"gh.registration.portal-result/1\","
              "\"status\":\"not_ready\","
              "\"reason\":\"selection_not_ready\"}");
  }

  return send_json_(
      request,
      "202 Accepted",
      "{\"schema\":\"gh.registration.portal-result/1\","
      "\"status\":\"accepted\",\"next\":\"user_confirm\"}");
}

esp_err_t RegistrationPortal::handle_begin_(httpd_req_t *request) {
  if (!request_is_local_(request) ||
      !read_action_request_(request, false, nullptr)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (maintenance_only_.load(std::memory_order_acquire)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"maintenance_only_mode\"}");
  }
  if (!request_rate_allowed_()) {
    return send_json_(
        request,
        "429 Too Many Requests",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"rate_limited\"}");
  }

  const uint64_t now_ms = monotonic_ms_();
  bool accepted = false;
  bool stale = false;
  bool already_started = false;
  {
    std::lock_guard<std::mutex> lock(discovery_mutex_);
    if (discovery_stage_ == RegistrationPortalStage::CANDIDATE_SELECTED &&
        now_ms != 0U) {
      const auto found = std::find_if(
          candidates_.begin(),
          candidates_.end(),
          [&](const RegistrationPortalCandidateView &candidate) {
            return candidate.id == selected_candidate_id_ &&
                   candidate.expires_at_ms > now_ms;
          });
      if (found != candidates_.end()) {
        discovery_stage_ =
            RegistrationPortalStage::SELECTED_PENDING_BOOTSTRAP;
        accepted = true;
      } else {
        error_code_ = "E07";
        error_message_ = "主机信息已失效";
        discovery_stage_ = RegistrationPortalStage::ERROR;
        stale = true;
      }
    } else if (
        discovery_stage_ ==
            RegistrationPortalStage::SELECTED_PENDING_BOOTSTRAP ||
        discovery_stage_ == RegistrationPortalStage::SUCCESS) {
      already_started = true;
    }
  }

  if (!accepted) {
    if (stale) {
      candidate_stale_event_pending_.store(true, std::memory_order_release);
    }
    return send_json_(
        request,
        "409 Conflict",
        stale
            ? "{\"schema\":\"gh.registration.portal-result/1\","
              "\"status\":\"not_ready\","
              "\"reason\":\"candidate_stale\"}"
            : already_started
                  ? "{\"schema\":\"gh.registration.portal-result/1\","
                    "\"status\":\"not_ready\","
                    "\"reason\":\"registration_in_progress\"}"
                  : "{\"schema\":\"gh.registration.portal-result/1\","
                    "\"status\":\"not_ready\","
                    "\"reason\":\"selection_not_ready\"}");
  }

  return send_json_(
      request,
      "202 Accepted",
      "{\"schema\":\"gh.registration.portal-result/1\","
      "\"status\":\"accepted\",\"next\":\"bootstrap\"}");
}

esp_err_t RegistrationPortal::handle_retry_(httpd_req_t *request) {
  if (!request_is_local_(request) ||
      !read_action_request_(request, false, nullptr)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (maintenance_only_.load(std::memory_order_acquire)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"maintenance_only_mode\"}");
  }
  if (!request_rate_allowed_()) {
    return send_json_(
        request,
        "429 Too Many Requests",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"rate_limited\"}");
  }

  bool accepted = false;
  {
    std::lock_guard<std::mutex> lock(discovery_mutex_);
    if (discovery_stage_ == RegistrationPortalStage::IDLE ||
        discovery_stage_ == RegistrationPortalStage::ERROR_NO_CANDIDATE ||
        discovery_stage_ == RegistrationPortalStage::ERROR) {
      candidates_.clear();
      selected_candidate_id_.clear();
      error_code_.clear();
      error_message_.clear();
      discovery_stage_ = RegistrationPortalStage::DISCOVERING;
      scan_trigger_pending_.store(true, std::memory_order_release);
      accepted = true;
    }
  }

  if (!accepted) {
    return send_json_(
        request,
        "409 Conflict",
        "{\"schema\":\"gh.registration.portal-result/1\","
        "\"status\":\"not_ready\","
        "\"reason\":\"registration_in_progress\"}");
  }

  return send_json_(
      request,
      "202 Accepted",
      "{\"schema\":\"gh.registration.portal-result/1\","
      "\"status\":\"accepted\",\"next\":\"discovery\"}");
}

bool RegistrationPortal::read_header_value_(
    httpd_req_t *request,
    const char *name,
    std::string *out) const {
  if (request == nullptr || name == nullptr || out == nullptr) return false;
  const std::size_t len = httpd_req_get_hdr_value_len(request, name);
  if (len == 0U || len > 128U) return false;
  std::string value(len, '\0');
  if (httpd_req_get_hdr_value_str(request, name, value.data(), len + 1U) != ESP_OK) {
    return false;
  }
  *out = std::move(value);
  return true;
}

esp_err_t RegistrationPortal::handle_ota_status_(httpd_req_t *request) {
  if (!request_is_local_(request) ||
      !read_action_request_(request, false, nullptr)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (!request_rate_allowed_()) {
    return send_json_(
        request,
        "429 Too Many Requests",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"rate_limited\"}");
  }
  if (ota_handler_ == nullptr) {
    return send_json_(
        request,
        "503 Service Unavailable",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"ota_unavailable\"}");
  }
  const RegistrationPortalOtaStatusView view = ota_handler_->portal_ota_status();
  const std::string body = json::build_json([&](JsonObject root) {
    root["schema"] = "gh.node-ota.portal-status/1";
    root["hardware_model"] = view.hardware_model;
    root["fw_version"] = view.fw_version;
    root["fw_build_seq"] = view.fw_build_seq;
    root["public_key_configured"] = view.public_key_configured;
    root["maintenance_mode"] = view.maintenance_mode;
    root["busy"] = view.busy;
    root["state"] = view.state;
    root["progress_pct"] = view.progress_pct;
    root["error_code"] = view.error_code;
    root["update_available"] = view.update_available;
    root["available_fw_version"] = view.available_fw_version;
    root["available_fw_build_seq"] = view.available_fw_build_seq;
    root["available_release_notes"] = view.available_release_notes;
    root["reboot_pending"] = view.reboot_pending;
  });
  return send_json_(request, "200 OK", body);
}

esp_err_t RegistrationPortal::handle_ota_check_(httpd_req_t *request) {
  if (!request_is_local_(request) ||
      !read_action_request_(request, false, nullptr)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (!request_rate_allowed_()) {
    return send_json_(
        request,
        "429 Too Many Requests",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"rate_limited\"}");
  }
  if (ota_handler_ == nullptr) {
    return send_json_(
        request,
        "503 Service Unavailable",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"ota_unavailable\"}");
  }
  std::string err;
  if (!ota_handler_->portal_ota_request_check(&err)) {
    const std::string body = json::build_json([&](JsonObject root) {
      root["schema"] = "gh.registration.portal-error/1";
      root["reason"] = err.empty() ? "ota_check_rejected" : err;
    });
    return send_json_(request, "409 Conflict", body);
  }
  return send_json_(
      request,
      "202 Accepted",
      "{\"schema\":\"gh.registration.portal-result/1\","
      "\"status\":\"accepted\",\"next\":\"ota_check\"}");
}

esp_err_t RegistrationPortal::handle_ota_install_online_(httpd_req_t *request) {
  if (!request_is_local_(request) ||
      !read_action_request_(request, false, nullptr)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (!request_rate_allowed_()) {
    return send_json_(
        request,
        "429 Too Many Requests",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"rate_limited\"}");
  }
  if (ota_handler_ == nullptr) {
    return send_json_(
        request,
        "503 Service Unavailable",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"ota_unavailable\"}");
  }
  std::string err;
  if (!ota_handler_->portal_ota_request_online_install(&err)) {
    const std::string body = json::build_json([&](JsonObject root) {
      root["schema"] = "gh.registration.portal-error/1";
      root["reason"] = err.empty() ? "ota_install_rejected" : err;
    });
    return send_json_(request, "409 Conflict", body);
  }
  return send_json_(
      request,
      "202 Accepted",
      "{\"schema\":\"gh.registration.portal-result/1\","
      "\"status\":\"accepted\",\"next\":\"ota_install\"}");
}

esp_err_t RegistrationPortal::handle_ota_upload_manifest_(httpd_req_t *request) {
  if (!request_is_local_(request)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"source_not_local\"}");
  }
  if (ota_handler_ == nullptr) {
    return send_json_(
        request,
        "503 Service Unavailable",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"ota_unavailable\"}");
  }
  if (request->content_len <= 0 ||
      static_cast<std::size_t>(request->content_len) > kMaxOtaManifestBodyBytes) {
    return send_json_(
        request,
        "400 Bad Request",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"manifest_size_invalid\"}");
  }
  std::string body(static_cast<std::size_t>(request->content_len), '\0');
  std::size_t offset = 0;
  while (offset < body.size()) {
    const int received = httpd_req_recv(
        request, body.data() + offset, body.size() - offset);
    if (received <= 0) {
      return send_json_(
          request,
          "400 Bad Request",
          "{\"schema\":\"gh.registration.portal-error/1\","
          "\"reason\":\"manifest_read_failed\"}");
    }
    offset += static_cast<std::size_t>(received);
  }

  JsonDocument document = json::parse_json(body);
  JsonObjectConst root = document.as<JsonObjectConst>();
  if (root.isNull() || root.size() != 4U ||
      !root["schema"].is<const char *>() ||
      !root["token"].is<const char *>() ||
      !root["release_json_b64"].is<const char *>() ||
      !root["release_sig_b64"].is<const char *>()) {
    return send_json_(
        request,
        "400 Bad Request",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"manifest_payload_invalid\"}");
  }
  const char *schema = root["schema"].as<const char *>();
  const char *token = root["token"].as<const char *>();
  if (schema == nullptr || token == nullptr ||
      std::strcmp(schema, "gh.registration.portal-action/1") != 0 ||
      !constant_time_equal(token, scan_token_)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }

  std::string session_id;
  uint32_t expected_size = 0;
  std::string err;
  if (!ota_handler_->portal_ota_arm_local_upload(
          root["release_json_b64"].as<const char *>(),
          root["release_sig_b64"].as<const char *>(),
          &session_id,
          &expected_size,
          &err)) {
    const std::string err_body = json::build_json([&](JsonObject obj) {
      obj["schema"] = "gh.registration.portal-error/1";
      obj["reason"] = err.empty() ? "manifest_rejected" : err;
    });
    return send_json_(request, "400 Bad Request", err_body);
  }

  const std::string ok_body = json::build_json([&](JsonObject obj) {
    obj["schema"] = "gh.registration.portal-result/1";
    obj["status"] = "accepted";
    obj["session_id"] = session_id;
    obj["expected_size_bytes"] = expected_size;
  });
  return send_json_(request, "200 OK", ok_body);
}

esp_err_t RegistrationPortal::handle_ota_upload_firmware_(httpd_req_t *request) {
  if (!request_is_local_(request)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"source_not_local\"}");
  }
  if (ota_handler_ == nullptr) {
    return send_json_(
        request,
        "503 Service Unavailable",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"ota_unavailable\"}");
  }
  std::string token;
  std::string session_id;
  if (!read_header_value_(request, "X-OTA-Token", &token) ||
      !constant_time_equal(token, scan_token_) ||
      !read_header_value_(request, "X-OTA-Session", &session_id)) {
    return send_json_(
        request,
        "403 Forbidden",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"scan_session_invalid\"}");
  }
  if (request->content_len <= 0) {
    return send_json_(
        request,
        "400 Bad Request",
        "{\"schema\":\"gh.registration.portal-error/1\","
        "\"reason\":\"firmware_size_mismatch\"}");
  }

  std::string err;
  const uint32_t total = static_cast<uint32_t>(request->content_len);
  if (!ota_handler_->portal_ota_begin_firmware_upload(session_id, total, &err)) {
    const std::string err_body = json::build_json([&](JsonObject obj) {
      obj["schema"] = "gh.registration.portal-error/1";
      obj["reason"] = err.empty() ? "upload_begin_failed" : err;
    });
    return send_json_(request, "400 Bad Request", err_body);
  }

  std::vector<uint8_t> chunk(kOtaUploadChunkBytes);
  uint32_t remaining = total;
  while (remaining > 0U) {
    const std::size_t to_read =
        std::min<std::size_t>(chunk.size(), static_cast<std::size_t>(remaining));
    const int received = httpd_req_recv(
        request, reinterpret_cast<char *>(chunk.data()), to_read);
    if (received <= 0) {
      if (received == HTTPD_SOCK_ERR_TIMEOUT) {
        continue;
      }
      ota_handler_->portal_ota_abort_firmware_upload("upload_read_failed");
      return send_json_(
          request,
          "400 Bad Request",
          "{\"schema\":\"gh.registration.portal-error/1\","
          "\"reason\":\"upload_read_failed\"}");
    }
    if (!ota_handler_->portal_ota_write_firmware_chunk(
            chunk.data(), static_cast<std::size_t>(received), &err)) {
      const std::string err_body = json::build_json([&](JsonObject obj) {
        obj["schema"] = "gh.registration.portal-error/1";
        obj["reason"] = err.empty() ? "upload_write_failed" : err;
      });
      return send_json_(request, "400 Bad Request", err_body);
    }
    remaining -= static_cast<uint32_t>(received);
  }

  if (!ota_handler_->portal_ota_finish_firmware_upload(&err)) {
    const std::string err_body = json::build_json([&](JsonObject obj) {
      obj["schema"] = "gh.registration.portal-error/1";
      obj["reason"] = err.empty() ? "upload_finish_failed" : err;
    });
    return send_json_(request, "400 Bad Request", err_body);
  }

  return send_json_(
      request,
      "200 OK",
      "{\"schema\":\"gh.registration.portal-result/1\","
      "\"status\":\"rebooting\"}");
}

esp_err_t RegistrationPortal::register_page_handler_(
    httpd_req_t *request) {
  auto *self =
      static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr
             ? ESP_FAIL
             : self->handle_register_page_(request);
}

esp_err_t RegistrationPortal::start_handler_(
    httpd_req_t *request) {
  auto *self =
      static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_start_(request);
}

esp_err_t RegistrationPortal::status_handler_(
    httpd_req_t *request) {
  auto *self =
      static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_status_(request);
}

esp_err_t RegistrationPortal::confirm_handler_(
    httpd_req_t *request) {
  auto *self =
      static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_confirm_(request);
}

esp_err_t RegistrationPortal::begin_handler_(
    httpd_req_t *request) {
  auto *self =
      static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_begin_(request);
}

esp_err_t RegistrationPortal::retry_handler_(
    httpd_req_t *request) {
  auto *self =
      static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_retry_(request);
}

esp_err_t RegistrationPortal::ota_status_handler_(httpd_req_t *request) {
  auto *self = static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_ota_status_(request);
}

esp_err_t RegistrationPortal::ota_check_handler_(httpd_req_t *request) {
  auto *self = static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_ota_check_(request);
}

esp_err_t RegistrationPortal::ota_install_online_handler_(httpd_req_t *request) {
  auto *self = static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_ota_install_online_(request);
}

esp_err_t RegistrationPortal::ota_upload_manifest_handler_(httpd_req_t *request) {
  auto *self = static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_ota_upload_manifest_(request);
}

esp_err_t RegistrationPortal::ota_upload_firmware_handler_(httpd_req_t *request) {
  auto *self = static_cast<RegistrationPortal *>(request->user_ctx);
  return self == nullptr ? ESP_FAIL : self->handle_ota_upload_firmware_(request);
}

}  // namespace esphome::greenhouse_n3w_core

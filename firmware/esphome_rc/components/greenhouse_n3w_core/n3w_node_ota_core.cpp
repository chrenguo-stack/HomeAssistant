#include "n3w_node_ota_core.h"

#include <algorithm>
#include <cctype>
#include <cstring>
#include <limits>
#include <map>
#include <set>
#include <utility>

namespace esphome::greenhouse_n3w_core {
namespace {

// ─── Minimal Strict RFC 8259 JSON Parser (rejects duplicate keys) ───────────

struct StrictJsonValue {
  enum class Type : uint8_t {
    NULL_VALUE = 0,
    BOOL_VALUE,
    INT_VALUE,
    STRING_VALUE,
    ARRAY_VALUE,
    OBJECT_VALUE,
  };

  Type type{Type::NULL_VALUE};
  bool bool_val{false};
  int64_t int_val{0};
  std::string str_val{};
  std::vector<StrictJsonValue> arr_val{};
  std::map<std::string, StrictJsonValue> obj_val{};
};

class StrictJsonParser {
 public:
  explicit StrictJsonParser(const std::string &input) : input_(input) {}

  bool parse(StrictJsonValue *out, bool *duplicate_key) {
    if (out == nullptr) return false;
    if (duplicate_key != nullptr) *duplicate_key = false;
    skip_ws_();
    if (!parse_value_(out, 0)) {
      if (duplicate_key != nullptr) *duplicate_key = duplicate_key_;
      return false;
    }
    skip_ws_();
    if (pos_ != input_.size()) return false;
    return true;
  }

 private:
  static constexpr int kMaxDepth = 8;

  void skip_ws_() {
    while (pos_ < input_.size()) {
      const char ch = input_[pos_];
      if (ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n') {
        ++pos_;
      } else {
        break;
      }
    }
  }

  bool consume_(char expected) {
    if (pos_ >= input_.size() || input_[pos_] != expected) return false;
    ++pos_;
    return true;
  }

  bool parse_value_(StrictJsonValue *out, int depth) {
    if (depth > kMaxDepth) return false;
    skip_ws_();
    if (pos_ >= input_.size()) return false;
    const char ch = input_[pos_];
    if (ch == '{') return parse_object_(out, depth + 1);
    if (ch == '[') return parse_array_(out, depth + 1);
    if (ch == '"') {
      out->type = StrictJsonValue::Type::STRING_VALUE;
      return parse_string_(&out->str_val);
    }
    if (ch == 't') {
      if (input_.compare(pos_, 4, "true") != 0) return false;
      pos_ += 4;
      out->type = StrictJsonValue::Type::BOOL_VALUE;
      out->bool_val = true;
      return true;
    }
    if (ch == 'f') {
      if (input_.compare(pos_, 5, "false") != 0) return false;
      pos_ += 5;
      out->type = StrictJsonValue::Type::BOOL_VALUE;
      out->bool_val = false;
      return true;
    }
    if (ch == 'n') {
      if (input_.compare(pos_, 4, "null") != 0) return false;
      pos_ += 4;
      out->type = StrictJsonValue::Type::NULL_VALUE;
      return true;
    }
    if (ch == '-' || (ch >= '0' && ch <= '9')) {
      return parse_integer_(out);
    }
    return false;
  }

  bool parse_object_(StrictJsonValue *out, int depth) {
    if (!consume_('{')) return false;
    out->type = StrictJsonValue::Type::OBJECT_VALUE;
    out->obj_val.clear();
    skip_ws_();
    if (pos_ < input_.size() && input_[pos_] == '}') {
      ++pos_;
      return true;
    }
    while (true) {
      skip_ws_();
      if (pos_ >= input_.size() || input_[pos_] != '"') return false;
      std::string key;
      if (!parse_string_(&key)) return false;
      if (out->obj_val.find(key) != out->obj_val.end()) {
        duplicate_key_ = true;
        return false;
      }
      skip_ws_();
      if (!consume_(':')) return false;
      StrictJsonValue value;
      if (!parse_value_(&value, depth)) return false;
      out->obj_val.emplace(std::move(key), std::move(value));
      skip_ws_();
      if (pos_ < input_.size() && input_[pos_] == ',') {
        ++pos_;
        continue;
      }
      if (consume_('}')) return true;
      return false;
    }
  }

  bool parse_array_(StrictJsonValue *out, int depth) {
    if (!consume_('[')) return false;
    out->type = StrictJsonValue::Type::ARRAY_VALUE;
    out->arr_val.clear();
    skip_ws_();
    if (pos_ < input_.size() && input_[pos_] == ']') {
      ++pos_;
      return true;
    }
    while (true) {
      StrictJsonValue item;
      if (!parse_value_(&item, depth)) return false;
      out->arr_val.push_back(std::move(item));
      skip_ws_();
      if (pos_ < input_.size() && input_[pos_] == ',') {
        ++pos_;
        continue;
      }
      if (consume_(']')) return true;
      return false;
    }
  }

  bool parse_hex4_(uint32_t *out) {
    if (pos_ + 4 > input_.size()) return false;
    uint32_t value = 0;
    for (int i = 0; i < 4; ++i) {
      const char ch = input_[pos_++];
      uint32_t digit = 0;
      if (ch >= '0' && ch <= '9') {
        digit = static_cast<uint32_t>(ch - '0');
      } else if (ch >= 'a' && ch <= 'f') {
        digit = static_cast<uint32_t>(10 + (ch - 'a'));
      } else if (ch >= 'A' && ch <= 'F') {
        digit = static_cast<uint32_t>(10 + (ch - 'A'));
      } else {
        return false;
      }
      value = (value << 4u) | digit;
    }
    *out = value;
    return true;
  }

  static void append_utf8_(std::string *out, uint32_t cp) {
    if (cp <= 0x7Fu) {
      out->push_back(static_cast<char>(cp));
    } else if (cp <= 0x7FFu) {
      out->push_back(static_cast<char>(0xC0u | ((cp >> 6u) & 0x1Fu)));
      out->push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
    } else if (cp <= 0xFFFFu) {
      out->push_back(static_cast<char>(0xE0u | ((cp >> 12u) & 0x0Fu)));
      out->push_back(static_cast<char>(0x80u | ((cp >> 6u) & 0x3Fu)));
      out->push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
    } else if (cp <= 0x10FFFFu) {
      out->push_back(static_cast<char>(0xF0u | ((cp >> 18u) & 0x07u)));
      out->push_back(static_cast<char>(0x80u | ((cp >> 12u) & 0x3Fu)));
      out->push_back(static_cast<char>(0x80u | ((cp >> 6u) & 0x3Fu)));
      out->push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
    }
  }

  bool parse_string_(std::string *out) {
    if (!consume_('"')) return false;
    out->clear();
    while (pos_ < input_.size()) {
      const unsigned char uch = static_cast<unsigned char>(input_[pos_++]);
      if (uch == '"') return true;
      if (uch < 0x20U) return false;  // Unescaped control char.
      if (uch != '\\') {
        out->push_back(static_cast<char>(uch));
        continue;
      }
      if (pos_ >= input_.size()) return false;
      const char esc = input_[pos_++];
      switch (esc) {
        case '"':
        case '\\':
        case '/':
          out->push_back(esc);
          break;
        case 'b':
          out->push_back('\b');
          break;
        case 'f':
          out->push_back('\f');
          break;
        case 'n':
          out->push_back('\n');
          break;
        case 'r':
          out->push_back('\r');
          break;
        case 't':
          out->push_back('\t');
          break;
        case 'u': {
          uint32_t cp = 0;
          if (!parse_hex4_(&cp)) return false;
          if (cp >= 0xD800U && cp <= 0xDBFFU) {
            if (pos_ + 2 > input_.size() || input_[pos_] != '\\' ||
                input_[pos_ + 1] != 'u') {
              return false;
            }
            pos_ += 2;
            uint32_t low = 0;
            if (!parse_hex4_(&low) || low < 0xDC00U || low > 0xDFFFU) {
              return false;
            }
            cp = 0x10000U + (((cp - 0xD800U) << 10u) | (low - 0xDC00U));
          } else if (cp >= 0xDC00U && cp <= 0xDFFFU) {
            return false;
          }
          append_utf8_(out, cp);
          break;
        }
        default:
          return false;
      }
    }
    return false;
  }

  bool parse_integer_(StrictJsonValue *out) {
    const std::size_t start = pos_;
    bool negative = false;
    if (input_[pos_] == '-') {
      negative = true;
      ++pos_;
      if (pos_ >= input_.size()) return false;
    }
    if (input_[pos_] == '0') {
      ++pos_;
      if (pos_ < input_.size() && input_[pos_] >= '0' && input_[pos_] <= '9') {
        return false;  // Leading zero forbidden.
      }
    } else if (input_[pos_] >= '1' && input_[pos_] <= '9') {
      while (pos_ < input_.size() && input_[pos_] >= '0' && input_[pos_] <= '9') {
        ++pos_;
      }
    } else {
      return false;
    }
    // Reject floats / scientific notation (all Node OTA schema numbers are integers).
    if (pos_ < input_.size() &&
        (input_[pos_] == '.' || input_[pos_] == 'e' || input_[pos_] == 'E')) {
      return false;
    }

    uint64_t acc = 0;
    const std::size_t digit_start = negative ? start + 1 : start;
    for (std::size_t i = digit_start; i < pos_; ++i) {
      const uint64_t digit = static_cast<uint64_t>(input_[i] - '0');
      if (acc > (static_cast<uint64_t>(std::numeric_limits<int64_t>::max()) - digit) / 10ULL) {
        return false;
      }
      acc = acc * 10ULL + digit;
    }
    out->type = StrictJsonValue::Type::INT_VALUE;
    out->int_val = negative ? -static_cast<int64_t>(acc) : static_cast<int64_t>(acc);
    return true;
  }

  const std::string &input_;
  std::size_t pos_{0};
  bool duplicate_key_{false};
};

// ─── Field Validators matching Stage 1 JSON Schemas ─────────────────────────

bool is_lower_hex(const std::string &value, std::size_t expected_len) {
  if (value.size() != expected_len) return false;
  for (char ch : value) {
    if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f'))) return false;
  }
  return true;
}

bool valid_hardware_model(const std::string &value) {
  if (value.size() < 3U || value.size() > 64U) return false;
  const auto first = value.front();
  if (!((first >= 'a' && first <= 'z') || (first >= '0' && first <= '9'))) {
    return false;
  }
  for (std::size_t i = 1; i < value.size(); ++i) {
    const char ch = value[i];
    if (!((ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') || ch == '-')) {
      return false;
    }
  }
  return true;
}

bool valid_fw_version(const std::string &value) {
  return !value.empty() && value.size() <= 64U;
}

bool valid_identifier(
    const std::string &value,
    std::size_t min_len,
    std::size_t max_len) {
  if (value.size() < min_len || value.size() > max_len) return false;
  for (char ch : value) {
    if (!((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
          (ch >= '0' && ch <= '9') || ch == '_' || ch == '-')) {
      return false;
    }
  }
  return true;
}

bool valid_https_url(const std::string &value) {
  if (value.size() < 12U || value.size() > 512U) return false;
  if (value.compare(0, 8, "https://") != 0) return false;
  for (char ch : value) {
    if (std::isspace(static_cast<unsigned char>(ch)) || ch == '#') return false;
  }
  return true;
}

bool get_req_string(
    const std::map<std::string, StrictJsonValue> &obj,
    const char *key,
    std::string *out) {
  const auto it = obj.find(key);
  if (it == obj.end() || it->second.type != StrictJsonValue::Type::STRING_VALUE) {
    return false;
  }
  *out = it->second.str_val;
  return true;
}

bool get_req_u32(
    const std::map<std::string, StrictJsonValue> &obj,
    const char *key,
    uint32_t min_val,
    uint32_t max_val,
    uint32_t *out) {
  const auto it = obj.find(key);
  if (it == obj.end() || it->second.type != StrictJsonValue::Type::INT_VALUE) {
    return false;
  }
  const int64_t v = it->second.int_val;
  if (v < static_cast<int64_t>(min_val) || v > static_cast<int64_t>(max_val)) {
    return false;
  }
  *out = static_cast<uint32_t>(v);
  return true;
}

bool get_req_i64(
    const std::map<std::string, StrictJsonValue> &obj,
    const char *key,
    int64_t min_val,
    int64_t *out) {
  const auto it = obj.find(key);
  if (it == obj.end() || it->second.type != StrictJsonValue::Type::INT_VALUE) {
    return false;
  }
  if (it->second.int_val < min_val) return false;
  *out = it->second.int_val;
  return true;
}

void set_error(std::string *error_code, const char *code) {
  if (error_code != nullptr) *error_code = code;
}

std::string json_escape(const std::string &value) {
  std::string out;
  out.reserve(value.size() + 4U);
  for (unsigned char ch : value) {
    switch (ch) {
      case '"':
        out += "\\\"";
        break;
      case '\\':
        out += "\\\\";
        break;
      case '\b':
        out += "\\b";
        break;
      case '\f':
        out += "\\f";
        break;
      case '\n':
        out += "\\n";
        break;
      case '\r':
        out += "\\r";
        break;
      case '\t':
        out += "\\t";
        break;
      default:
        if (ch < 0x20U) {
          static constexpr char kHex[] = "0123456789abcdef";
          out += "\\u00";
          out.push_back(kHex[(ch >> 4u) & 0x0fu]);
          out.push_back(kHex[ch & 0x0fu]);
        } else {
          out.push_back(static_cast<char>(ch));
        }
        break;
    }
  }
  return out;
}

}  // namespace

const char *node_ota_state_name(NodeOtaState state) {
  switch (state) {
    case NodeOtaState::IDLE:
      return "IDLE";
    case NodeOtaState::ACCEPTED:
      return "ACCEPTED";
    case NodeOtaState::DOWNLOADING:
      return "DOWNLOADING";
    case NodeOtaState::VERIFYING:
      return "VERIFYING";
    case NodeOtaState::FLASHING:
      return "FLASHING";
    case NodeOtaState::REBOOTING:
      return "REBOOTING";
    case NodeOtaState::SUCCEEDED:
      return "SUCCEEDED";
    case NodeOtaState::ALREADY_INSTALLED:
      return "ALREADY_INSTALLED";
    case NodeOtaState::REJECTED:
      return "REJECTED";
    case NodeOtaState::FAILED:
      return "FAILED";
    case NodeOtaState::ROLLED_BACK:
      return "ROLLED_BACK";
    default:
      return "FAILED";
  }
}

bool NodeOtaIdentity::set_public_key_hex(const std::string &hex) {
  public_key.fill(0);
  public_key_configured = false;
  if (hex.empty()) return false;
  std::array<uint8_t, kNodeOtaEd25519PublicKeyBytes> parsed{};
  if (!node_ota_parse_hex_32(hex, &parsed)) return false;
  const bool nonzero = std::any_of(
      parsed.begin(), parsed.end(), [](uint8_t b) { return b != 0; });
  if (!nonzero) return false;
  public_key = parsed;
  public_key_configured = true;
  return true;
}

bool node_ota_is_safe_relative_path(const std::string &path) {
  if (path.empty() || path.size() > 512U) return false;
  if (path.front() == '/' || path.back() == '/') return false;
  for (char ch : path) {
    if (ch == '\\' || std::isspace(static_cast<unsigned char>(ch)) ||
        ch == '?' || ch == '#' || ch == '\0') {
      return false;
    }
  }
  std::size_t start = 0;
  while (start <= path.size()) {
    const std::size_t slash = path.find('/', start);
    const std::string segment =
        slash == std::string::npos ? path.substr(start)
                                   : path.substr(start, slash - start);
    if (segment.empty() || segment == "." || segment == "..") return false;
    if (slash == std::string::npos) break;
    start = slash + 1;
  }
  return true;
}

std::string node_ota_join_channel_url(
    const std::string &base_url,
    const std::string &relative_path) {
  if (base_url.empty() || !node_ota_is_safe_relative_path(relative_path)) {
    return {};
  }
  std::string trimmed = base_url;
  while (!trimmed.empty() && trimmed.back() == '/') trimmed.pop_back();
  return trimmed + "/" + relative_path;
}

bool verify_and_parse_node_ota_index(
    const std::string &raw_json,
    const uint8_t *signature,
    std::size_t signature_len,
    const NodeOtaIdentity &identity,
    int64_t now_unix,
    uint32_t min_sequence,
    NodeOtaIndexDocument *out,
    std::string *error_code) {
  if (out == nullptr) {
    set_error(error_code, "invalid_argument");
    return false;
  }
  *out = NodeOtaIndexDocument{};

  if (!identity.public_key_configured) {
    set_error(error_code, "public_key_unconfigured");
    return false;
  }
  if (raw_json.empty() || raw_json.size() > kNodeOtaIndexMaxBytes) {
    set_error(error_code, "index_size_invalid");
    return false;
  }
  if (signature == nullptr || signature_len != kNodeOtaEd25519SignatureBytes) {
    set_error(error_code, "signature_length_invalid");
    return false;
  }
  if (!node_ota_ed25519_verify(
          identity.public_key,
          reinterpret_cast<const uint8_t *>(raw_json.data()),
          raw_json.size(),
          signature,
          signature_len)) {
    set_error(error_code, "index_signature_invalid");
    return false;
  }

  StrictJsonValue root;
  bool duplicate_key = false;
  StrictJsonParser parser(raw_json);
  if (!parser.parse(&root, &duplicate_key) ||
      root.type != StrictJsonValue::Type::OBJECT_VALUE) {
    set_error(error_code, duplicate_key ? "duplicate_json_key" : "index_json_invalid");
    return false;
  }
  if (root.obj_val.size() != 4U) {
    set_error(error_code, "index_schema_invalid");
    return false;
  }

  std::string schema;
  uint32_t sequence = 0;
  int64_t expires_at_unix = 0;
  if (!get_req_string(root.obj_val, "schema", &schema) ||
      schema != kNodeOtaIndexSchema ||
      !get_req_u32(root.obj_val, "sequence", 1U, 0xFFFFFFFFU, &sequence) ||
      !get_req_i64(root.obj_val, "expires_at_unix", 1, &expires_at_unix)) {
    set_error(error_code, "index_schema_invalid");
    return false;
  }
  if (sequence < min_sequence) {
    set_error(error_code, "index_sequence_rollback");
    return false;
  }
  if (now_unix > 0 && expires_at_unix <= now_unix) {
    set_error(error_code, "index_expired");
    return false;
  }

  const auto entries_it = root.obj_val.find("entries");
  if (entries_it == root.obj_val.end() ||
      entries_it->second.type != StrictJsonValue::Type::ARRAY_VALUE ||
      entries_it->second.arr_val.empty() ||
      entries_it->second.arr_val.size() > 32U) {
    set_error(error_code, "index_entries_invalid");
    return false;
  }

  std::set<std::string> seen_models;
  NodeOtaIndexDocument parsed;
  parsed.sequence = sequence;
  parsed.expires_at_unix = expires_at_unix;
  parsed.entries.reserve(entries_it->second.arr_val.size());

  for (const StrictJsonValue &item : entries_it->second.arr_val) {
    if (item.type != StrictJsonValue::Type::OBJECT_VALUE ||
        item.obj_val.size() != 5U) {
      set_error(error_code, "index_entry_invalid");
      return false;
    }
    NodeOtaIndexEntry entry;
    if (!get_req_string(item.obj_val, "hardware_model", &entry.hardware_model) ||
        !valid_hardware_model(entry.hardware_model) ||
        !get_req_string(item.obj_val, "fw_version", &entry.fw_version) ||
        !valid_fw_version(entry.fw_version) ||
        !get_req_u32(item.obj_val, "fw_build_seq", 1U, 0xFFFFFFFFU, &entry.fw_build_seq) ||
        !get_req_string(item.obj_val, "release_path", &entry.release_path) ||
        !node_ota_is_safe_relative_path(entry.release_path) ||
        !get_req_string(item.obj_val, "release_sha256", &entry.release_sha256) ||
        !is_lower_hex(entry.release_sha256, 64U)) {
      set_error(error_code, "index_entry_invalid");
      return false;
    }
    if (!seen_models.insert(entry.hardware_model).second) {
      set_error(error_code, "index_duplicate_hardware_model");
      return false;
    }
    parsed.entries.push_back(std::move(entry));
  }

  *out = std::move(parsed);
  if (error_code != nullptr) error_code->clear();
  return true;
}

bool verify_and_parse_node_ota_release(
    const std::string &raw_json,
    const uint8_t *signature,
    std::size_t signature_len,
    const NodeOtaIdentity &identity,
    int64_t now_unix,
    const std::string &expected_release_sha256,
    NodeOtaReleaseDocument *out,
    std::string *error_code) {
  if (out == nullptr) {
    set_error(error_code, "invalid_argument");
    return false;
  }
  *out = NodeOtaReleaseDocument{};

  if (!identity.public_key_configured) {
    set_error(error_code, "public_key_unconfigured");
    return false;
  }
  if (raw_json.empty() || raw_json.size() > kNodeOtaReleaseMaxBytes) {
    set_error(error_code, "release_size_invalid");
    return false;
  }
  if (signature == nullptr || signature_len != kNodeOtaEd25519SignatureBytes) {
    set_error(error_code, "signature_length_invalid");
    return false;
  }
  if (!node_ota_ed25519_verify(
          identity.public_key,
          reinterpret_cast<const uint8_t *>(raw_json.data()),
          raw_json.size(),
          signature,
          signature_len)) {
    set_error(error_code, "release_signature_invalid");
    return false;
  }

  if (!expected_release_sha256.empty()) {
    std::array<uint8_t, kNodeOtaSha256Bytes> expected_bytes{};
    if (!is_lower_hex(expected_release_sha256, 64U) ||
        !node_ota_parse_hex_32(expected_release_sha256, &expected_bytes)) {
      set_error(error_code, "release_hash_invalid");
      return false;
    }
    std::array<uint8_t, kNodeOtaSha256Bytes> actual_bytes{};
    node_ota_sha256(
        reinterpret_cast<const uint8_t *>(raw_json.data()),
        raw_json.size(),
        &actual_bytes);
    if (!node_ota_constant_time_equal(
            actual_bytes.data(), expected_bytes.data(), kNodeOtaSha256Bytes)) {
      set_error(error_code, "release_hash_mismatch");
      return false;
    }
  }

  StrictJsonValue root;
  bool duplicate_key = false;
  StrictJsonParser parser(raw_json);
  if (!parser.parse(&root, &duplicate_key) ||
      root.type != StrictJsonValue::Type::OBJECT_VALUE) {
    set_error(error_code, duplicate_key ? "duplicate_json_key" : "release_json_invalid");
    return false;
  }
  if (root.obj_val.size() != 9U) {
    set_error(error_code, "release_schema_invalid");
    return false;
  }

  NodeOtaReleaseDocument parsed;
  std::string schema;
  if (!get_req_string(root.obj_val, "schema", &schema) ||
      schema != kNodeOtaReleaseSchema ||
      !get_req_string(root.obj_val, "hardware_model", &parsed.hardware_model) ||
      !valid_hardware_model(parsed.hardware_model) ||
      !get_req_string(root.obj_val, "fw_version", &parsed.fw_version) ||
      !valid_fw_version(parsed.fw_version) ||
      !get_req_u32(root.obj_val, "fw_build_seq", 1U, 0xFFFFFFFFU, &parsed.fw_build_seq) ||
      !get_req_u32(root.obj_val, "minimum_from_seq", 0U, 0xFFFFFFFFU, &parsed.minimum_from_seq) ||
      !get_req_i64(root.obj_val, "expires_at_unix", 1, &parsed.expires_at_unix) ||
      !get_req_string(root.obj_val, "source_commit_sha", &parsed.source_commit_sha) ||
      !is_lower_hex(parsed.source_commit_sha, 40U) ||
      !get_req_string(root.obj_val, "release_notes", &parsed.release_notes) ||
      parsed.release_notes.empty() || parsed.release_notes.size() > 512U) {
    set_error(error_code, "release_schema_invalid");
    return false;
  }
  if (parsed.minimum_from_seq > parsed.fw_build_seq) {
    set_error(error_code, "release_minimum_from_seq_invalid");
    return false;
  }
  if (now_unix > 0 && parsed.expires_at_unix <= now_unix) {
    set_error(error_code, "release_expired");
    return false;
  }

  const auto fw_it = root.obj_val.find("firmware");
  if (fw_it == root.obj_val.end() ||
      fw_it->second.type != StrictJsonValue::Type::OBJECT_VALUE ||
      fw_it->second.obj_val.size() != 4U) {
    set_error(error_code, "release_firmware_invalid");
    return false;
  }
  const auto &fw = fw_it->second.obj_val;
  if (!get_req_string(fw, "path", &parsed.firmware_path) ||
      !node_ota_is_safe_relative_path(parsed.firmware_path) ||
      !get_req_string(fw, "format", &parsed.firmware_format) ||
      parsed.firmware_format != kNodeOtaFirmwareFormat ||
      !get_req_u32(
          fw,
          "size_bytes",
          kNodeOtaMinFirmwareBytes,
          kNodeOtaMaxFirmwareBytes,
          &parsed.firmware_size_bytes) ||
      !get_req_string(fw, "sha256", &parsed.firmware_sha256) ||
      !is_lower_hex(parsed.firmware_sha256, 64U)) {
    set_error(error_code, "release_firmware_invalid");
    return false;
  }

  *out = std::move(parsed);
  if (error_code != nullptr) error_code->clear();
  return true;
}

bool parse_node_ota_command(
    const std::string &raw_json,
    NodeOtaCommandDocument *out,
    std::string *error_code) {
  if (out == nullptr) {
    set_error(error_code, "invalid_argument");
    return false;
  }
  *out = NodeOtaCommandDocument{};
  if (raw_json.empty() || raw_json.size() > kNodeOtaCommandMaxBytes) {
    set_error(error_code, "command_size_invalid");
    return false;
  }

  StrictJsonValue root;
  bool duplicate_key = false;
  StrictJsonParser parser(raw_json);
  if (!parser.parse(&root, &duplicate_key) ||
      root.type != StrictJsonValue::Type::OBJECT_VALUE) {
    set_error(error_code, duplicate_key ? "duplicate_json_key" : "command_json_invalid");
    return false;
  }
  if (root.obj_val.size() != 13U) {
    set_error(error_code, "command_schema_invalid");
    return false;
  }

  NodeOtaCommandDocument parsed;
  std::string schema;
  if (!get_req_string(root.obj_val, "schema", &schema) ||
      schema != kNodeOtaCommandSchema ||
      !get_req_string(root.obj_val, "job_id", &parsed.job_id) ||
      !valid_identifier(parsed.job_id, 8U, 64U) ||
      !get_req_string(root.obj_val, "node_id", &parsed.node_id) ||
      !valid_identifier(parsed.node_id, 3U, 64U) ||
      !get_req_string(root.obj_val, "hardware_model", &parsed.hardware_model) ||
      !valid_hardware_model(parsed.hardware_model) ||
      !get_req_string(root.obj_val, "fw_version", &parsed.fw_version) ||
      !valid_fw_version(parsed.fw_version) ||
      !get_req_u32(root.obj_val, "fw_build_seq", 1U, 0xFFFFFFFFU, &parsed.fw_build_seq) ||
      !get_req_i64(root.obj_val, "expires_at_unix", 1, &parsed.expires_at_unix) ||
      !get_req_string(root.obj_val, "release_url", &parsed.release_url) ||
      !valid_https_url(parsed.release_url) ||
      !get_req_string(root.obj_val, "release_sig_url", &parsed.release_sig_url) ||
      !valid_https_url(parsed.release_sig_url) ||
      !get_req_string(root.obj_val, "firmware_url", &parsed.firmware_url) ||
      !valid_https_url(parsed.firmware_url) ||
      !get_req_string(root.obj_val, "firmware_sha256", &parsed.firmware_sha256) ||
      !is_lower_hex(parsed.firmware_sha256, 64U) ||
      !get_req_u32(
          root.obj_val,
          "firmware_size_bytes",
          kNodeOtaMinFirmwareBytes,
          kNodeOtaMaxFirmwareBytes,
          &parsed.firmware_size_bytes) ||
      !get_req_string(root.obj_val, "download_token", &parsed.download_token) ||
      !valid_identifier(parsed.download_token, 16U, 128U)) {
    set_error(error_code, "command_schema_invalid");
    return false;
  }

  *out = std::move(parsed);
  if (error_code != nullptr) error_code->clear();
  return true;
}

NodeOtaEligibilityDecision evaluate_node_ota_eligibility(
    const std::string &node_hardware_model,
    const std::string &node_fw_version,
    uint32_t node_fw_build_seq,
    const std::string &target_hardware_model,
    const std::string &target_fw_version,
    uint32_t target_fw_build_seq,
    uint32_t minimum_from_seq) {
  if (node_hardware_model != target_hardware_model) {
    return {NodeOtaEligibility::HARDWARE_MODEL_MISMATCH, "hardware_model_mismatch"};
  }
  if (node_fw_build_seq < minimum_from_seq) {
    return {NodeOtaEligibility::INCOMPATIBLE_SOURCE_SEQ, "incompatible_source_seq"};
  }
  if (node_fw_build_seq > target_fw_build_seq) {
    return {NodeOtaEligibility::DOWNGRADE_REJECTED, "downgrade_rejected"};
  }
  if (node_fw_build_seq == target_fw_build_seq) {
    if (node_fw_version == target_fw_version) {
      return {NodeOtaEligibility::ALREADY_UP_TO_DATE, ""};
    }
    return {NodeOtaEligibility::DOWNGRADE_REJECTED, "same_seq_version_mismatch"};
  }
  return {NodeOtaEligibility::UPGRADE_AVAILABLE, ""};
}

std::string serialize_node_ota_status(const NodeOtaStatusPayload &payload) {
  const uint8_t pct = payload.progress_pct > 100U ? 100U : payload.progress_pct;
  std::string out;
  out.reserve(384U);
  out += "{\"schema\":\"";
  out += kNodeOtaStatusSchema;
  out += "\",\"node_id\":\"";
  out += json_escape(payload.node_id);
  out += "\",\"hardware_model\":\"";
  out += json_escape(payload.hardware_model);
  out += "\",\"current_fw_version\":\"";
  out += json_escape(payload.current_fw_version);
  out += "\",\"current_fw_build_seq\":";
  out += std::to_string(payload.current_fw_build_seq);
  out += ",\"job_id\":";
  if (payload.has_job_id && !payload.job_id.empty()) {
    out += "\"";
    out += json_escape(payload.job_id);
    out += "\"";
  } else {
    out += "null";
  }
  out += ",\"state\":\"";
  out += node_ota_state_name(payload.state);
  out += "\",\"progress_pct\":";
  out += std::to_string(static_cast<unsigned>(pct));
  out += ",\"error_code\":";
  if (payload.has_error_code && !payload.error_code.empty()) {
    out += "\"";
    out += json_escape(payload.error_code);
    out += "\"";
  } else {
    out += "null";
  }
  out += ",\"target_fw_version\":";
  if (payload.has_target_fw_version && !payload.target_fw_version.empty()) {
    out += "\"";
    out += json_escape(payload.target_fw_version);
    out += "\"";
  } else {
    out += "null";
  }
  out += ",\"target_fw_build_seq\":";
  if (payload.has_target_fw_build_seq && payload.target_fw_build_seq > 0U) {
    out += std::to_string(payload.target_fw_build_seq);
  } else {
    out += "null";
  }
  out += "}";
  return out;
}

std::string node_ota_command_topic(
    const std::string &system_id,
    const std::string &node_id) {
  return "gh/v1/" + system_id + "/out/node/" + node_id + "/ota/command";
}

std::string node_ota_status_topic(
    const std::string &system_id,
    const std::string &node_id) {
  return "gh/v1/" + system_id + "/ingress/node/" + node_id + "/ota/status";
}

bool node_ota_base64_decode(
    const std::string &encoded,
    std::vector<uint8_t> *out) {
  if (out == nullptr) return false;
  out->clear();
  if (encoded.empty()) return false;

  auto decode_char = [](char ch) -> int {
    if (ch >= 'A' && ch <= 'Z') return ch - 'A';
    if (ch >= 'a' && ch <= 'z') return 26 + (ch - 'a');
    if (ch >= '0' && ch <= '9') return 52 + (ch - '0');
    if (ch == '+' || ch == '-') return 62;
    if (ch == '/' || ch == '_') return 63;
    return -1;
  };

  std::string compact;
  compact.reserve(encoded.size());
  for (char ch : encoded) {
    if (std::isspace(static_cast<unsigned char>(ch))) continue;
    compact.push_back(ch);
  }
  if (compact.empty() || (compact.size() % 4U) == 1U) return false;

  std::size_t pad = 0;
  while (!compact.empty() && compact.back() == '=') {
    compact.pop_back();
    ++pad;
    if (pad > 2U) return false;
  }

  out->reserve((compact.size() * 3U) / 4U);
  uint32_t acc = 0;
  int bits = 0;
  for (char ch : compact) {
    const int val = decode_char(ch);
    if (val < 0) {
      out->clear();
      return false;
    }
    acc = (acc << 6u) | static_cast<uint32_t>(val);
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      out->push_back(static_cast<uint8_t>((acc >> bits) & 0xffu));
    }
  }
  return !out->empty();
}

bool NodeOtaJobDeduplicator::seen(const std::string &job_id) const {
  return std::find(recent_.begin(), recent_.end(), job_id) != recent_.end();
}

void NodeOtaJobDeduplicator::record(const std::string &job_id) {
  if (job_id.empty() || seen(job_id)) return;
  if (recent_.size() >= capacity_) {
    recent_.pop_front();
  }
  recent_.push_back(job_id);
}

NodeOtaCommandAdmission evaluate_node_ota_command_admission(
    const NodeOtaCommandDocument &command,
    const NodeOtaIdentity &identity,
    const std::string &local_node_id,
    int64_t now_unix,
    bool low_battery_blocked,
    bool ota_busy,
    const NodeOtaJobDeduplicator &deduplicator) {
  if (!identity.public_key_configured) {
    return {false, NodeOtaState::REJECTED, "public_key_unconfigured"};
  }
  if (command.node_id != local_node_id) {
    return {false, NodeOtaState::REJECTED, "node_id_mismatch"};
  }
  if (now_unix > 0 && command.expires_at_unix <= now_unix) {
    return {false, NodeOtaState::REJECTED, "command_expired"};
  }

  const NodeOtaEligibilityDecision eligibility = evaluate_node_ota_eligibility(
      identity.hardware_model,
      identity.fw_version,
      identity.fw_build_seq,
      command.hardware_model,
      command.fw_version,
      command.fw_build_seq,
      0U);
  if (eligibility.result == NodeOtaEligibility::ALREADY_UP_TO_DATE) {
    return {false, NodeOtaState::ALREADY_INSTALLED, ""};
  }
  if (eligibility.result != NodeOtaEligibility::UPGRADE_AVAILABLE) {
    return {false, NodeOtaState::REJECTED, eligibility.error_code};
  }
  if (deduplicator.seen(command.job_id)) {
    return {false, NodeOtaState::REJECTED, "duplicate_job_id"};
  }
  if (low_battery_blocked) {
    return {false, NodeOtaState::REJECTED, "low_battery"};
  }
  if (ota_busy) {
    return {false, NodeOtaState::REJECTED, "ota_busy"};
  }
  return {true, NodeOtaState::ACCEPTED, ""};
}

bool NodeOtaStreamVerifier::begin(
    uint32_t expected_size_bytes,
    const std::string &expected_sha256) {
  active_ = false;
  bytes_received_ = 0;
  expected_size_bytes_ = 0;
  expected_digest_.fill(0);
  if (expected_size_bytes < kNodeOtaMinFirmwareBytes ||
      expected_size_bytes > kNodeOtaMaxFirmwareBytes) {
    return false;
  }
  if (!is_lower_hex(expected_sha256, 64U) ||
      !node_ota_parse_hex_32(expected_sha256, &expected_digest_)) {
    return false;
  }
  expected_size_bytes_ = expected_size_bytes;
  node_ota_sha256_init(&sha_ctx_);
  active_ = true;
  return true;
}

bool NodeOtaStreamVerifier::update(
    const uint8_t *chunk,
    std::size_t len,
    std::string *error_code) {
  if (!active_) {
    set_error(error_code, "verifier_not_active");
    return false;
  }
  if (len == 0) return true;
  if (chunk == nullptr) {
    set_error(error_code, "invalid_chunk");
    return false;
  }
  if (bytes_received_ == 0 && chunk[0] != kNodeOtaEspAppMagic) {
    active_ = false;
    set_error(error_code, "firmware_magic_invalid");
    return false;
  }
  if (len > static_cast<std::size_t>(expected_size_bytes_ - bytes_received_)) {
    active_ = false;
    set_error(error_code, "firmware_size_overflow");
    return false;
  }
  node_ota_sha256_update(&sha_ctx_, chunk, len);
  bytes_received_ += static_cast<uint32_t>(len);
  return true;
}

bool NodeOtaStreamVerifier::finish(std::string *error_code) {
  if (!active_) {
    set_error(error_code, "verifier_not_active");
    return false;
  }
  active_ = false;
  if (bytes_received_ != expected_size_bytes_) {
    set_error(error_code, "firmware_size_mismatch");
    return false;
  }
  std::array<uint8_t, kNodeOtaSha256Bytes> actual{};
  node_ota_sha256_finish(&sha_ctx_, &actual);
  if (!node_ota_constant_time_equal(
          actual.data(), expected_digest_.data(), kNodeOtaSha256Bytes)) {
    set_error(error_code, "firmware_sha256_mismatch");
    return false;
  }
  if (error_code != nullptr) error_code->clear();
  return true;
}

uint8_t NodeOtaStreamVerifier::progress_pct() const {
  if (expected_size_bytes_ == 0U) return 0U;
  const uint64_t pct =
      (static_cast<uint64_t>(bytes_received_) * 100ULL) /
      static_cast<uint64_t>(expected_size_bytes_);
  return pct > 100ULL ? 100U : static_cast<uint8_t>(pct);
}

bool NodeOtaOfflineMaintenancePolicy::observe(
    bool provisioned,
    bool wifi_connected,
    bool mqtt_connected,
    bool relay_active,
    bool ota_in_progress,
    uint64_t now_ms) {
  if (!provisioned) {
    reset();
    return false;
  }
  if (ota_in_progress) {
    // Never yank the local maintenance portal mid-flash.
    return active_;
  }
  if (!wifi_connected || mqtt_connected || relay_active) {
    reset();
    return false;
  }
  if (!detached_tracking_) {
    detached_tracking_ = true;
    detached_since_ms_ = now_ms;
    active_ = (detach_delay_ms_ == 0ULL);
    return active_;
  }
  if (now_ms >= detached_since_ms_ &&
      (now_ms - detached_since_ms_) >= detach_delay_ms_) {
    active_ = true;
  }
  return active_;
}

void NodeOtaOfflineMaintenancePolicy::reset() {
  detached_tracking_ = false;
  detached_since_ms_ = 0;
  active_ = false;
}

}  // namespace esphome::greenhouse_n3w_core

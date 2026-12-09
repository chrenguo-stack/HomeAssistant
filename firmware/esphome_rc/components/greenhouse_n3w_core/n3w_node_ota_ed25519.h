#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string>

namespace esphome::greenhouse_n3w_core {

inline constexpr std::size_t kNodeOtaEd25519PublicKeyBytes = 32;
inline constexpr std::size_t kNodeOtaEd25519SignatureBytes = 64;
inline constexpr std::size_t kNodeOtaSha256Bytes = 32;
inline constexpr std::size_t kNodeOtaSha512Bytes = 64;

// Pure-C++ streaming SHA-256 (works identically on host tests and ESP32-C6).
struct NodeOtaSha256Context {
  uint32_t state[8]{};
  uint64_t total_bytes{0};
  uint8_t buffer[64]{};
  std::size_t buffer_len{0};
};

void node_ota_sha256_init(NodeOtaSha256Context *ctx);
void node_ota_sha256_update(
    NodeOtaSha256Context *ctx,
    const uint8_t *data,
    std::size_t size);
void node_ota_sha256_finish(
    NodeOtaSha256Context *ctx,
    std::array<uint8_t, kNodeOtaSha256Bytes> *digest);
void node_ota_sha256(
    const uint8_t *data,
    std::size_t size,
    std::array<uint8_t, kNodeOtaSha256Bytes> *digest);

// Pure-C++ SHA-512 used internally by RFC 8032 Ed25519 verification.
void node_ota_sha512(
    const uint8_t *data,
    std::size_t size,
    std::array<uint8_t, kNodeOtaSha512Bytes> *digest);

// Verifies a raw 64-byte RFC 8032 Ed25519 signature over `message[0..message_len)`
// against a raw 32-byte Ed25519 public key. Enforces canonical S < L and
// canonical y < p point encoding.
bool node_ota_ed25519_verify(
    const std::array<uint8_t, kNodeOtaEd25519PublicKeyBytes> &public_key,
    const uint8_t *message,
    std::size_t message_len,
    const uint8_t *signature,
    std::size_t signature_len);

bool node_ota_parse_hex_32(
    const std::string &hex,
    std::array<uint8_t, 32> *out);

std::string node_ota_hex_lower(const uint8_t *data, std::size_t size);

bool node_ota_constant_time_equal(
    const uint8_t *left,
    const uint8_t *right,
    std::size_t size);

}  // namespace esphome::greenhouse_n3w_core

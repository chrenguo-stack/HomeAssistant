#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace greenhouse::n3l {

inline constexpr std::size_t kKeySize = 32;
inline constexpr std::size_t kNonceSize = 12;
inline constexpr std::size_t kTagSize = 16;

using Key32 = std::array<std::uint8_t, kKeySize>;
using Nonce12 = std::array<std::uint8_t, kNonceSize>;
using Tag16 = std::array<std::uint8_t, kTagSize>;

class CryptoBackend {
public:
    virtual ~CryptoBackend() = default;

    [[nodiscard]] virtual bool hmac_sha256(const Key32& key, const std::uint8_t* data,
                                           std::size_t len, Key32& out) const = 0;

    [[nodiscard]] virtual bool aes256_gcm_encrypt(const Key32& key, const Nonce12& nonce,
                                                  const std::uint8_t* aad, std::size_t aad_len,
                                                  const std::uint8_t* plaintext,
                                                  std::size_t plaintext_len,
                                                  std::vector<std::uint8_t>& out_ciphertext,
                                                  Tag16& out_tag) const = 0;

    [[nodiscard]] virtual bool aes256_gcm_decrypt(const Key32& key, const Nonce12& nonce,
                                                  const std::uint8_t* aad, std::size_t aad_len,
                                                  const std::uint8_t* ciphertext,
                                                  std::size_t ciphertext_len, const Tag16& tag,
                                                  std::vector<std::uint8_t>& out_plaintext) const = 0;
};

[[nodiscard]] bool constant_time_eq(const std::uint8_t* a, const std::uint8_t* b,
                                    std::size_t len) noexcept;

// Returns the platform default backend (mbedTLS on ESP-IDF, OpenSSL on Linux host tests).
[[nodiscard]] const CryptoBackend& default_crypto_backend() noexcept;

} // namespace greenhouse::n3l

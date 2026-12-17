#include "n3l_crypto.h"

#include <cstring>

#if defined(ESP_PLATFORM)
#include <mbedtls/gcm.h>
#include <mbedtls/md.h>
#elif defined(N3L_USE_OPENSSL)
#include <openssl/evp.h>
#include <openssl/hmac.h>
#include <memory>
#else
#error "Define ESP_PLATFORM (ESP-IDF mbedTLS) or N3L_USE_OPENSSL (host OpenSSL)."
#endif

namespace greenhouse::n3l {

bool constant_time_eq(const std::uint8_t* a, const std::uint8_t* b, std::size_t len) noexcept {
    if (len == 0) {
        return true;
    }
    if (a == nullptr || b == nullptr) {
        return false;
    }
    volatile std::uint8_t diff = 0;
    for (std::size_t i = 0; i < len; ++i) {
        diff = static_cast<std::uint8_t>(diff | static_cast<std::uint8_t>(a[i] ^ b[i]));
    }
    return diff == 0;
}

namespace {

#if defined(ESP_PLATFORM)
class PlatformCryptoBackend final : public CryptoBackend {
public:
    bool hmac_sha256(const Key32& key, const std::uint8_t* data, std::size_t len,
                     Key32& out) const override {
        if (len > 0 && data == nullptr) {
            return false;
        }
        const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
        if (info == nullptr) {
            return false;
        }
        const std::uint8_t empty = 0;
        return mbedtls_md_hmac(info, key.data(), key.size(), len ? data : &empty, len,
                               out.data()) == 0;
    }

    bool aes256_gcm_encrypt(const Key32& key, const Nonce12& nonce, const std::uint8_t* aad,
                            std::size_t aad_len, const std::uint8_t* plaintext,
                            std::size_t plaintext_len, std::vector<std::uint8_t>& out_ciphertext,
                            Tag16& out_tag) const override {
        if ((aad_len > 0 && aad == nullptr) || (plaintext_len > 0 && plaintext == nullptr)) {
            return false;
        }
        mbedtls_gcm_context ctx;
        mbedtls_gcm_init(&ctx);
        std::vector<std::uint8_t> tmp(plaintext_len);
        Tag16 tag{};
        const std::uint8_t empty = 0;
        int rc = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key.data(), 256);
        if (rc == 0) {
            rc = mbedtls_gcm_crypt_and_tag(&ctx, MBEDTLS_GCM_ENCRYPT, plaintext_len, nonce.data(),
                                           nonce.size(), aad_len ? aad : &empty, aad_len,
                                           plaintext_len ? plaintext : &empty,
                                           plaintext_len ? tmp.data() : nullptr, tag.size(),
                                           tag.data());
        }
        mbedtls_gcm_free(&ctx);
        if (rc != 0) {
            return false;
        }
        out_ciphertext = std::move(tmp);
        out_tag = tag;
        return true;
    }

    bool aes256_gcm_decrypt(const Key32& key, const Nonce12& nonce, const std::uint8_t* aad,
                            std::size_t aad_len, const std::uint8_t* ciphertext,
                            std::size_t ciphertext_len, const Tag16& tag,
                            std::vector<std::uint8_t>& out_plaintext) const override {
        if ((aad_len > 0 && aad == nullptr) || (ciphertext_len > 0 && ciphertext == nullptr)) {
            return false;
        }
        mbedtls_gcm_context ctx;
        mbedtls_gcm_init(&ctx);
        std::vector<std::uint8_t> tmp(ciphertext_len);
        const std::uint8_t empty = 0;
        int rc = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key.data(), 256);
        if (rc == 0) {
            rc = mbedtls_gcm_auth_decrypt(&ctx, ciphertext_len, nonce.data(), nonce.size(),
                                          aad_len ? aad : &empty, aad_len, tag.data(), tag.size(),
                                          ciphertext_len ? ciphertext : &empty,
                                          ciphertext_len ? tmp.data() : nullptr);
        }
        mbedtls_gcm_free(&ctx);
        if (rc != 0) {
            if (!tmp.empty()) {
                std::memset(tmp.data(), 0, tmp.size());
            }
            return false;
        }
        out_plaintext = std::move(tmp);
        return true;
    }
};
#elif defined(N3L_USE_OPENSSL)
class PlatformCryptoBackend final : public CryptoBackend {
public:
    bool hmac_sha256(const Key32& key, const std::uint8_t* data, std::size_t len,
                     Key32& out) const override {
        if (len > 0 && data == nullptr) {
            return false;
        }
        const std::uint8_t empty = 0;
        unsigned int out_len = 0;
        if (HMAC(EVP_sha256(), key.data(), static_cast<int>(key.size()), len ? data : &empty, len,
                 out.data(), &out_len) == nullptr) {
            return false;
        }
        return out_len == out.size();
    }

    bool aes256_gcm_encrypt(const Key32& key, const Nonce12& nonce, const std::uint8_t* aad,
                            std::size_t aad_len, const std::uint8_t* plaintext,
                            std::size_t plaintext_len, std::vector<std::uint8_t>& out_ciphertext,
                            Tag16& out_tag) const override {
        if ((aad_len > 0 && aad == nullptr) || (plaintext_len > 0 && plaintext == nullptr)) {
            return false;
        }
        std::unique_ptr<EVP_CIPHER_CTX, decltype(&EVP_CIPHER_CTX_free)> ctx(EVP_CIPHER_CTX_new(),
                                                                            EVP_CIPHER_CTX_free);
        if (!ctx) {
            return false;
        }
        std::vector<std::uint8_t> tmp(plaintext_len);
        Tag16 tag{};
        int len = 0;
        int tail = 0;
        if (EVP_EncryptInit_ex(ctx.get(), EVP_aes_256_gcm(), nullptr, nullptr, nullptr) != 1 ||
            EVP_CIPHER_CTX_ctrl(ctx.get(), EVP_CTRL_GCM_SET_IVLEN, static_cast<int>(nonce.size()),
                                nullptr) != 1 ||
            EVP_EncryptInit_ex(ctx.get(), nullptr, nullptr, key.data(), nonce.data()) != 1) {
            return false;
        }
        if (aad_len > 0 &&
            EVP_EncryptUpdate(ctx.get(), nullptr, &len, aad, static_cast<int>(aad_len)) != 1) {
            return false;
        }
        if (plaintext_len > 0 &&
            EVP_EncryptUpdate(ctx.get(), tmp.data(), &len, plaintext,
                              static_cast<int>(plaintext_len)) != 1) {
            return false;
        }
        if (EVP_EncryptFinal_ex(ctx.get(), tmp.data() + len, &tail) != 1 ||
            static_cast<std::size_t>(len + tail) != plaintext_len) {
            return false;
        }
        if (EVP_CIPHER_CTX_ctrl(ctx.get(), EVP_CTRL_GCM_GET_TAG, static_cast<int>(tag.size()),
                                tag.data()) != 1) {
            return false;
        }
        out_ciphertext = std::move(tmp);
        out_tag = tag;
        return true;
    }

    bool aes256_gcm_decrypt(const Key32& key, const Nonce12& nonce, const std::uint8_t* aad,
                            std::size_t aad_len, const std::uint8_t* ciphertext,
                            std::size_t ciphertext_len, const Tag16& tag,
                            std::vector<std::uint8_t>& out_plaintext) const override {
        if ((aad_len > 0 && aad == nullptr) || (ciphertext_len > 0 && ciphertext == nullptr)) {
            return false;
        }
        std::unique_ptr<EVP_CIPHER_CTX, decltype(&EVP_CIPHER_CTX_free)> ctx(EVP_CIPHER_CTX_new(),
                                                                            EVP_CIPHER_CTX_free);
        if (!ctx) {
            return false;
        }
        std::vector<std::uint8_t> tmp(ciphertext_len);
        int len = 0;
        int tail = 0;
        if (EVP_DecryptInit_ex(ctx.get(), EVP_aes_256_gcm(), nullptr, nullptr, nullptr) != 1 ||
            EVP_CIPHER_CTX_ctrl(ctx.get(), EVP_CTRL_GCM_SET_IVLEN, static_cast<int>(nonce.size()),
                                nullptr) != 1 ||
            EVP_DecryptInit_ex(ctx.get(), nullptr, nullptr, key.data(), nonce.data()) != 1) {
            return false;
        }
        if (aad_len > 0 &&
            EVP_DecryptUpdate(ctx.get(), nullptr, &len, aad, static_cast<int>(aad_len)) != 1) {
            return false;
        }
        if (ciphertext_len > 0 &&
            EVP_DecryptUpdate(ctx.get(), tmp.data(), &len, ciphertext,
                              static_cast<int>(ciphertext_len)) != 1) {
            return false;
        }
        Tag16 tag_copy = tag;
        if (EVP_CIPHER_CTX_ctrl(ctx.get(), EVP_CTRL_GCM_SET_TAG, static_cast<int>(tag_copy.size()),
                                tag_copy.data()) != 1) {
            return false;
        }
        if (EVP_DecryptFinal_ex(ctx.get(), tmp.data() + len, &tail) != 1 ||
            static_cast<std::size_t>(len + tail) != ciphertext_len) {
            if (!tmp.empty()) {
                std::memset(tmp.data(), 0, tmp.size());
            }
            return false;
        }
        out_plaintext = std::move(tmp);
        return true;
    }
};
#endif

} // namespace

const CryptoBackend& default_crypto_backend() noexcept {
    static const PlatformCryptoBackend instance{};
    return instance;
}

} // namespace greenhouse::n3l

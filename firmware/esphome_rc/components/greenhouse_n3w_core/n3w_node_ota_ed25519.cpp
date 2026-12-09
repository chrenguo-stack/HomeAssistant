#include "n3w_node_ota_ed25519.h"

#include <algorithm>
#include <cstring>

namespace esphome::greenhouse_n3w_core {
namespace {

// ─── FIPS 180-4 SHA-256 ─────────────────────────────────────────────────────

constexpr uint32_t kSha256K[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u,
    0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
    0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
    0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
    0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu,
    0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u,
    0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
    0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
    0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
    0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u,
    0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u,
    0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
    0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
    0x90befffaU, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
};

inline uint32_t rotr32(uint32_t x, unsigned n) {
  return (x >> n) | (x << (32u - n));
}

inline uint32_t load_be32(const uint8_t *p) {
  return (static_cast<uint32_t>(p[0]) << 24u) |
         (static_cast<uint32_t>(p[1]) << 16u) |
         (static_cast<uint32_t>(p[2]) << 8u) |
         static_cast<uint32_t>(p[3]);
}

inline void store_be32(uint8_t *p, uint32_t v) {
  p[0] = static_cast<uint8_t>((v >> 24u) & 0xffu);
  p[1] = static_cast<uint8_t>((v >> 16u) & 0xffu);
  p[2] = static_cast<uint8_t>((v >> 8u) & 0xffu);
  p[3] = static_cast<uint8_t>(v & 0xffu);
}

void sha256_compress(uint32_t state[8], const uint8_t block[64]) {
  uint32_t w[64];
  for (int i = 0; i < 16; ++i) {
    w[i] = load_be32(block + i * 4);
  }
  for (int i = 16; i < 64; ++i) {
    const uint32_t s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3);
    const uint32_t s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10);
    w[i] = w[i - 16] + s0 + w[i - 7] + s1;
  }

  uint32_t a = state[0];
  uint32_t b = state[1];
  uint32_t c = state[2];
  uint32_t d = state[3];
  uint32_t e = state[4];
  uint32_t f = state[5];
  uint32_t g = state[6];
  uint32_t h = state[7];

  for (int i = 0; i < 64; ++i) {
    const uint32_t S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
    const uint32_t ch = (e & f) ^ ((~e) & g);
    const uint32_t temp1 = h + S1 + ch + kSha256K[i] + w[i];
    const uint32_t S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
    const uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
    const uint32_t temp2 = S0 + maj;

    h = g;
    g = f;
    f = e;
    e = d + temp1;
    d = c;
    c = b;
    b = a;
    a = temp1 + temp2;
  }

  state[0] += a;
  state[1] += b;
  state[2] += c;
  state[3] += d;
  state[4] += e;
  state[5] += f;
  state[6] += g;
  state[7] += h;
}

// ─── FIPS 180-4 SHA-512 ─────────────────────────────────────────────────────

constexpr uint64_t kSha512K[80] = {
    0x428a2f98d728ae22ULL, 0x7137449123ef65cdULL, 0xb5c0fbcfec4d3b2fULL, 0xe9b5dba58189dbbcULL,
    0x3956c25bf348b538ULL, 0x59f111f1b605d019ULL, 0x923f82a4af194f9bULL, 0xab1c5ed5da6d8118ULL,
    0xd807aa98a3030242ULL, 0x12835b0145706fbeULL, 0x243185be4ee4b28cULL, 0x550c7dc3d5ffb4e2ULL,
    0x72be5d74f27b896fULL, 0x80deb1fe3b1696b1ULL, 0x9bdc06a725c71235ULL, 0xc19bf174cf692694ULL,
    0xe49b69c19ef14ad2ULL, 0xefbe4786384f25e3ULL, 0x0fc19dc68b8cd5b5ULL, 0x240ca1cc77ac9c65ULL,
    0x2de92c6f592b0275ULL, 0x4a7484aa6ea6e483ULL, 0x5cb0a9dcbd41fbd4ULL, 0x76f988da831153b5ULL,
    0x983e5152ee66dfabULL, 0xa831c66d2db43210ULL, 0xb00327c898fb213fULL, 0xbf597fc7beef0ee4ULL,
    0xc6e00bf33da88fc2ULL, 0xd5a79147930aa725ULL, 0x06ca6351e003826fULL, 0x142929670a0e6e70ULL,
    0x27b70a8546d22ffcULL, 0x2e1b21385c26c926ULL, 0x4d2c6dfc5ac42aedULL, 0x53380d139d95b3dfULL,
    0x650a73548baf63deULL, 0x766a0abb3c77b2a8ULL, 0x81c2c92e47edaee6ULL, 0x92722c851482353bULL,
    0xa2bfe8a14cf10364ULL, 0xa81a664bbc423001ULL, 0xc24b8b70d0f89791ULL, 0xc76c51a30654be30ULL,
    0xd192e819d6ef5218ULL, 0xd69906245565a910ULL, 0xf40e35855771202aULL, 0x106aa07032bbd1b8ULL,
    0x19a4c116b8d2d0c8ULL, 0x1e376c085141ab53ULL, 0x2748774cdf8eeb99ULL, 0x34b0bcb5e19b48a8ULL,
    0x391c0cb3c5c95a63ULL, 0x4ed8aa4ae3418acbULL, 0x5b9cca4f7763e373ULL, 0x682e6ff3d6b2b8a3ULL,
    0x748f82ee5defb2fcULL, 0x78a5636f43172f60ULL, 0x84c87814a1f0ab72ULL, 0x8cc702081a6439ecULL,
    0x90befffa23631e28ULL, 0xa4506cebde82bde9ULL, 0xbef9a3f7b2c67915ULL, 0xc67178f2e372532bULL,
    0xca273eceea26619cULL, 0xd186b8c721c0c207ULL, 0xeada7dd6cde0eb1eULL, 0xf57d4f7fee6ed178ULL,
    0x06f067aa72176fbaULL, 0x0a637dc5a2c898a6ULL, 0x113f9804bef90daeULL, 0x1b710b35131c471bULL,
    0x28db77f523047d84ULL, 0x32caab7b40c72493ULL, 0x3c9ebe0a15c9bebcULL, 0x431d67c49c100d4cULL,
    0x4cc5d4becb3e42b6ULL, 0x597f299cfc657e2aULL, 0x5fcb6fab3ad6faecULL, 0x6c44198c4a475817ULL,
};

inline uint64_t rotr64(uint64_t x, unsigned n) {
  return (x >> n) | (x << (64u - n));
}

inline uint64_t load_be64(const uint8_t *p) {
  return (static_cast<uint64_t>(p[0]) << 56u) |
         (static_cast<uint64_t>(p[1]) << 48u) |
         (static_cast<uint64_t>(p[2]) << 40u) |
         (static_cast<uint64_t>(p[3]) << 32u) |
         (static_cast<uint64_t>(p[4]) << 24u) |
         (static_cast<uint64_t>(p[5]) << 16u) |
         (static_cast<uint64_t>(p[6]) << 8u) |
         static_cast<uint64_t>(p[7]);
}

inline void store_be64(uint8_t *p, uint64_t v) {
  p[0] = static_cast<uint8_t>((v >> 56u) & 0xffu);
  p[1] = static_cast<uint8_t>((v >> 48u) & 0xffu);
  p[2] = static_cast<uint8_t>((v >> 40u) & 0xffu);
  p[3] = static_cast<uint8_t>((v >> 32u) & 0xffu);
  p[4] = static_cast<uint8_t>((v >> 24u) & 0xffu);
  p[5] = static_cast<uint8_t>((v >> 16u) & 0xffu);
  p[6] = static_cast<uint8_t>((v >> 8u) & 0xffu);
  p[7] = static_cast<uint8_t>(v & 0xffu);
}

struct Sha512Context {
  uint64_t state[8]{};
  uint64_t total_low{0};
  uint64_t total_high{0};
  uint8_t buffer[128]{};
  std::size_t buffer_len{0};
};

void sha512_compress(uint64_t state[8], const uint8_t block[128]) {
  uint64_t w[80];
  for (int i = 0; i < 16; ++i) {
    w[i] = load_be64(block + i * 8);
  }
  for (int i = 16; i < 80; ++i) {
    const uint64_t s0 = rotr64(w[i - 15], 1) ^ rotr64(w[i - 15], 8) ^ (w[i - 15] >> 7);
    const uint64_t s1 = rotr64(w[i - 2], 19) ^ rotr64(w[i - 2], 61) ^ (w[i - 2] >> 6);
    w[i] = w[i - 16] + s0 + w[i - 7] + s1;
  }

  uint64_t a = state[0];
  uint64_t b = state[1];
  uint64_t c = state[2];
  uint64_t d = state[3];
  uint64_t e = state[4];
  uint64_t f = state[5];
  uint64_t g = state[6];
  uint64_t h = state[7];

  for (int i = 0; i < 80; ++i) {
    const uint64_t S1 = rotr64(e, 14) ^ rotr64(e, 18) ^ rotr64(e, 41);
    const uint64_t ch = (e & f) ^ ((~e) & g);
    const uint64_t temp1 = h + S1 + ch + kSha512K[i] + w[i];
    const uint64_t S0 = rotr64(a, 28) ^ rotr64(a, 34) ^ rotr64(a, 39);
    const uint64_t maj = (a & b) ^ (a & c) ^ (b & c);
    const uint64_t temp2 = S0 + maj;

    h = g;
    g = f;
    f = e;
    e = d + temp1;
    d = c;
    c = b;
    b = a;
    a = temp1 + temp2;
  }

  state[0] += a;
  state[1] += b;
  state[2] += c;
  state[3] += d;
  state[4] += e;
  state[5] += f;
  state[6] += g;
  state[7] += h;
}

void sha512_init(Sha512Context *ctx) {
  ctx->state[0] = 0x6a09e667f3bcc908ULL;
  ctx->state[1] = 0xbb67ae8584caa73bULL;
  ctx->state[2] = 0x3c6ef372fe94f82bULL;
  ctx->state[3] = 0xa54ff53a5f1d36f1ULL;
  ctx->state[4] = 0x510e527fade682d1ULL;
  ctx->state[5] = 0x9b05688c2b3e6c1fULL;
  ctx->state[6] = 0x1f83d9abfb41bd6bULL;
  ctx->state[7] = 0x5be0cd19137e2179ULL;
  ctx->total_low = 0;
  ctx->total_high = 0;
  ctx->buffer_len = 0;
}

void sha512_update(Sha512Context *ctx, const uint8_t *data, std::size_t size) {
  if (size == 0) return;
  const uint64_t prev_low = ctx->total_low;
  ctx->total_low += static_cast<uint64_t>(size);
  if (ctx->total_low < prev_low) {
    ctx->total_high += 1;
  }

  std::size_t offset = 0;
  if (ctx->buffer_len > 0) {
    const std::size_t take = std::min<std::size_t>(128U - ctx->buffer_len, size);
    std::memcpy(ctx->buffer + ctx->buffer_len, data, take);
    ctx->buffer_len += take;
    offset += take;
    if (ctx->buffer_len == 128U) {
      sha512_compress(ctx->state, ctx->buffer);
      ctx->buffer_len = 0;
    }
  }
  while (offset + 128U <= size) {
    sha512_compress(ctx->state, data + offset);
    offset += 128U;
  }
  if (offset < size) {
    ctx->buffer_len = size - offset;
    std::memcpy(ctx->buffer, data + offset, ctx->buffer_len);
  }
}

void sha512_finish(Sha512Context *ctx, uint8_t out[64]) {
  const uint64_t bit_low = ctx->total_low << 3u;
  const uint64_t bit_high = (ctx->total_high << 3u) | (ctx->total_low >> 61u);

  ctx->buffer[ctx->buffer_len++] = 0x80u;
  if (ctx->buffer_len > 112U) {
    std::memset(ctx->buffer + ctx->buffer_len, 0, 128U - ctx->buffer_len);
    sha512_compress(ctx->state, ctx->buffer);
    ctx->buffer_len = 0;
  }
  std::memset(ctx->buffer + ctx->buffer_len, 0, 112U - ctx->buffer_len);
  store_be64(ctx->buffer + 112U, bit_high);
  store_be64(ctx->buffer + 120U, bit_low);
  sha512_compress(ctx->state, ctx->buffer);

  for (int i = 0; i < 8; ++i) {
    store_be64(out + i * 8, ctx->state[i]);
  }
}

// ─── RFC 8032 Ed25519 Verification (GF(2^255-19), TweetNaCl arithmetic) ─────

using Gf = int64_t[16];

constexpr Gf kGf0 = {0};
constexpr Gf kGf1 = {1};
constexpr Gf kD = {
    0x78a3, 0x1359, 0x4dca, 0x75eb, 0xd8ab, 0x4141, 0x0a4d, 0x0070,
    0xe898, 0x7779, 0x4079, 0x8cc7, 0xfe73, 0x2b6f, 0x6cee, 0x5203,
};
constexpr Gf kD2 = {
    0xf159, 0x26b2, 0x9b94, 0xebd6, 0xb156, 0x8283, 0x149a, 0x00e0,
    0xd130, 0xeef3, 0x80f2, 0x198e, 0xfce7, 0x56df, 0xd9dc, 0x2406,
};
constexpr Gf kX = {
    0xd51a, 0x8f25, 0x2d60, 0xc956, 0xa7b2, 0x9525, 0xc760, 0x692c,
    0xdc5c, 0xfdd6, 0xe231, 0xc0a4, 0x53fe, 0xcd6e, 0x36d3, 0x2169,
};
constexpr Gf kY = {
    0x6658, 0x6666, 0x6666, 0x6666, 0x6666, 0x6666, 0x6666, 0x6666,
    0x6666, 0x6666, 0x6666, 0x6666, 0x6666, 0x6666, 0x6666, 0x6666,
};
constexpr Gf kI = {
    0xa0b0, 0x4a0e, 0x1b27, 0xc4ee, 0xe478, 0xad2f, 0x1806, 0x2f43,
    0xd7a7, 0x3dfb, 0x0099, 0x2b4d, 0xdf0b, 0x4fc1, 0x2480, 0x2b83,
};

// Group order L = 2^252 + 27742317777372353535851937790883648493 (little-endian).
constexpr uint8_t kOrderL[32] = {
    0xed, 0xd3, 0xf5, 0x5c, 0x1a, 0x63, 0x12, 0x58,
    0xd6, 0x9c, 0xf7, 0xa2, 0xde, 0xf9, 0xde, 0x14,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x10,
};

// Field prime p = 2^255 - 19 (little-endian).
constexpr uint8_t kPrimeP[32] = {
    0xed, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
    0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
    0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
    0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x7f,
};

bool le_less_than(const uint8_t a[32], const uint8_t b[32]) {
  for (int i = 31; i >= 0; --i) {
    if (a[i] < b[i]) return true;
    if (a[i] > b[i]) return false;
  }
  return false;
}

void gf_copy(Gf o, const Gf a) {
  for (int i = 0; i < 16; ++i) o[i] = a[i];
}

void car25519(Gf o) {
  for (int i = 0; i < 16; ++i) {
    o[i] += (1LL << 16);
    const int64_t c = o[i] >> 16;
    o[(i + 1) * (i < 15)] += c - 1 + 37 * (c - 1) * (i == 15);
    o[i] -= c << 16;
  }
}

void sel25519(Gf p, Gf q, int b) {
  const int64_t c = ~(static_cast<int64_t>(b) - 1);
  for (int i = 0; i < 16; ++i) {
    const int64_t t = c & (p[i] ^ q[i]);
    p[i] ^= t;
    q[i] ^= t;
  }
}

void pack25519(uint8_t o[32], const Gf n) {
  Gf m{};
  Gf t{};
  for (int i = 0; i < 16; ++i) t[i] = n[i];
  car25519(t);
  car25519(t);
  car25519(t);
  for (int j = 0; j < 2; ++j) {
    m[0] = t[0] - 0xffed;
    for (int i = 1; i < 15; ++i) {
      m[i] = t[i] - 0xffff - ((m[i - 1] >> 16) & 1);
      m[i - 1] &= 0xffff;
    }
    m[15] = t[15] - 0x7fff - ((m[14] >> 16) & 1);
    const int b = static_cast<int>((m[15] >> 16) & 1);
    m[14] &= 0xffff;
    sel25519(t, m, 1 - b);
  }
  for (int i = 0; i < 16; ++i) {
    o[2 * i] = static_cast<uint8_t>(t[i] & 0xff);
    o[2 * i + 1] = static_cast<uint8_t>((t[i] >> 8) & 0xff);
  }
}

int neq25519(const Gf a, const Gf b) {
  uint8_t c[32];
  uint8_t d[32];
  pack25519(c, a);
  pack25519(d, b);
  return node_ota_constant_time_equal(c, d, 32) ? 0 : 1;
}

uint8_t par25519(const Gf a) {
  uint8_t d[32];
  pack25519(d, a);
  return static_cast<uint8_t>(d[0] & 1u);
}

void unpack25519(Gf o, const uint8_t n[32]) {
  for (int i = 0; i < 16; ++i) {
    o[i] = static_cast<int64_t>(n[2 * i]) +
           (static_cast<int64_t>(n[2 * i + 1]) << 8);
  }
  o[15] &= 0x7fff;
}

void gf_add(Gf o, const Gf a, const Gf b) {
  for (int i = 0; i < 16; ++i) o[i] = a[i] + b[i];
}

void gf_sub(Gf o, const Gf a, const Gf b) {
  for (int i = 0; i < 16; ++i) o[i] = a[i] - b[i];
}

void gf_mul(Gf o, const Gf a, const Gf b) {
  int64_t t[31]{};
  for (int i = 0; i < 16; ++i) {
    for (int j = 0; j < 16; ++j) {
      t[i + j] += a[i] * b[j];
    }
  }
  for (int i = 0; i < 15; ++i) t[i] += 38 * t[i + 16];
  for (int i = 0; i < 16; ++i) o[i] = t[i];
  car25519(o);
  car25519(o);
}

void gf_sqr(Gf o, const Gf a) { gf_mul(o, a, a); }

void inv25519(Gf o, const Gf i) {
  Gf c{};
  gf_copy(c, i);
  for (int a = 253; a >= 0; --a) {
    gf_sqr(c, c);
    if (a != 2 && a != 4) gf_mul(c, c, i);
  }
  gf_copy(o, c);
}

void pow2523(Gf o, const Gf i) {
  Gf c{};
  gf_copy(c, i);
  for (int a = 250; a >= 0; --a) {
    gf_sqr(c, c);
    if (a != 1) gf_mul(c, c, i);
  }
  gf_copy(o, c);
}

void add_point(Gf p[4], Gf q[4]) {
  Gf a{}, b{}, c{}, d{}, t{}, e{}, f{}, g{}, h{};
  gf_sub(a, p[1], p[0]);
  gf_sub(t, q[1], q[0]);
  gf_mul(a, a, t);
  gf_add(b, p[0], p[1]);
  gf_add(t, q[0], q[1]);
  gf_mul(b, b, t);
  gf_mul(c, p[3], q[3]);
  gf_mul(c, c, kD2);
  gf_mul(d, p[2], q[2]);
  gf_add(d, d, d);
  gf_sub(e, b, a);
  gf_sub(f, d, c);
  gf_add(g, d, c);
  gf_add(h, b, a);

  gf_mul(p[0], e, f);
  gf_mul(p[1], h, g);
  gf_mul(p[2], g, f);
  gf_mul(p[3], e, h);
}

void cswap_point(Gf p[4], Gf q[4], uint8_t b) {
  for (int i = 0; i < 4; ++i) {
    sel25519(p[i], q[i], static_cast<int>(b));
  }
}

void pack_point(uint8_t r[32], Gf p[4]) {
  Gf tx{}, ty{}, zi{};
  inv25519(zi, p[2]);
  gf_mul(tx, p[0], zi);
  gf_mul(ty, p[1], zi);
  pack25519(r, ty);
  r[31] ^= static_cast<uint8_t>(par25519(tx) << 7u);
}

void scalarmult(Gf p[4], Gf q[4], const uint8_t s[32]) {
  gf_copy(p[0], kGf0);
  gf_copy(p[1], kGf1);
  gf_copy(p[2], kGf1);
  gf_copy(p[3], kGf0);
  for (int i = 255; i >= 0; --i) {
    const uint8_t b = static_cast<uint8_t>((s[i / 8] >> (i & 7)) & 1u);
    cswap_point(p, q, b);
    add_point(q, p);
    add_point(p, p);
    cswap_point(p, q, b);
  }
}

void scalarbase(Gf p[4], const uint8_t s[32]) {
  Gf q[4];
  gf_copy(q[0], kX);
  gf_copy(q[1], kY);
  gf_copy(q[2], kGf1);
  gf_mul(q[3], kX, kY);
  scalarmult(p, q, s);
}

void mod_l(uint8_t r[32], int64_t x[64]) {
  for (int i = 63; i >= 32; --i) {
    int64_t carry = 0;
    for (int j = i - 32; j < i - 12; ++j) {
      x[j] += carry - 16 * x[i] * static_cast<int64_t>(kOrderL[j - (i - 32)]);
      carry = (x[j] + 128) >> 8;
      x[j] -= carry << 8;
    }
    x[i - 12] += carry;
    x[i] = 0;
  }
  int64_t carry = 0;
  for (int j = 0; j < 32; ++j) {
    x[j] += carry - (x[31] >> 4) * static_cast<int64_t>(kOrderL[j]);
    carry = x[j] >> 8;
    x[j] &= 255;
  }
  for (int j = 0; j < 32; ++j) {
    x[j] -= carry * static_cast<int64_t>(kOrderL[j]);
  }
  for (int i = 0; i < 32; ++i) {
    x[i + 1] += x[i] >> 8;
    r[i] = static_cast<uint8_t>(x[i] & 255);
  }
}

void reduce_scalar(uint8_t r[64]) {
  int64_t x[64];
  for (int i = 0; i < 64; ++i) x[i] = static_cast<int64_t>(r[i]);
  for (int i = 0; i < 64; ++i) r[i] = 0;
  mod_l(r, x);
}

bool unpack_neg(Gf r[4], const uint8_t p[32]) {
  // Enforce canonical y < 2^255 - 19 per RFC 8032 §5.1.3.
  uint8_t y_bytes[32];
  std::memcpy(y_bytes, p, 32);
  y_bytes[31] &= 0x7fu;
  if (!le_less_than(y_bytes, kPrimeP)) {
    return false;
  }

  Gf t{}, chk{}, num{}, den{}, den2{}, den4{}, den6{};
  gf_copy(r[2], kGf1);
  unpack25519(r[1], p);
  gf_sqr(num, r[1]);
  gf_mul(den, num, kD);
  gf_sub(num, num, r[2]);
  gf_add(den, r[2], den);

  gf_sqr(den2, den);
  gf_sqr(den4, den2);
  gf_mul(den6, den4, den2);
  gf_mul(t, den6, num);
  gf_mul(t, t, den);

  pow2523(t, t);
  gf_mul(t, t, num);
  gf_mul(t, t, den);
  gf_mul(t, t, den);
  gf_mul(r[0], t, den);

  gf_sqr(chk, r[0]);
  gf_mul(chk, chk, den);
  if (neq25519(chk, num) != 0) {
    gf_mul(r[0], r[0], kI);
  }

  gf_sqr(chk, r[0]);
  gf_mul(chk, chk, den);
  if (neq25519(chk, num) != 0) {
    return false;
  }

  // RFC 8032 §5.1.3: if x == 0 and sign bit == 1, decoding fails.
  const uint8_t sign_bit = static_cast<uint8_t>(p[31] >> 7u);
  if (neq25519(r[0], kGf0) == 0 && sign_bit == 1u) {
    return false;
  }

  if (par25519(r[0]) == sign_bit) {
    gf_sub(r[0], kGf0, r[0]);
  }

  gf_mul(r[3], r[0], r[1]);
  return true;
}

}  // namespace

void node_ota_sha256_init(NodeOtaSha256Context *ctx) {
  if (ctx == nullptr) return;
  ctx->state[0] = 0x6a09e667u;
  ctx->state[1] = 0xbb67ae85u;
  ctx->state[2] = 0x3c6ef372u;
  ctx->state[3] = 0xa54ff53au;
  ctx->state[4] = 0x510e527fu;
  ctx->state[5] = 0x9b05688cu;
  ctx->state[6] = 0x1f83d9abu;
  ctx->state[7] = 0x5be0cd19u;
  ctx->total_bytes = 0;
  ctx->buffer_len = 0;
}

void node_ota_sha256_update(
    NodeOtaSha256Context *ctx,
    const uint8_t *data,
    std::size_t size) {
  if (ctx == nullptr || data == nullptr || size == 0) return;
  ctx->total_bytes += static_cast<uint64_t>(size);

  std::size_t offset = 0;
  if (ctx->buffer_len > 0) {
    const std::size_t take = std::min<std::size_t>(64U - ctx->buffer_len, size);
    std::memcpy(ctx->buffer + ctx->buffer_len, data, take);
    ctx->buffer_len += take;
    offset += take;
    if (ctx->buffer_len == 64U) {
      sha256_compress(ctx->state, ctx->buffer);
      ctx->buffer_len = 0;
    }
  }
  while (offset + 64U <= size) {
    sha256_compress(ctx->state, data + offset);
    offset += 64U;
  }
  if (offset < size) {
    ctx->buffer_len = size - offset;
    std::memcpy(ctx->buffer, data + offset, ctx->buffer_len);
  }
}

void node_ota_sha256_finish(
    NodeOtaSha256Context *ctx,
    std::array<uint8_t, kNodeOtaSha256Bytes> *digest) {
  if (ctx == nullptr || digest == nullptr) return;
  const uint64_t bit_len = ctx->total_bytes * 8ULL;

  ctx->buffer[ctx->buffer_len++] = 0x80u;
  if (ctx->buffer_len > 56U) {
    std::memset(ctx->buffer + ctx->buffer_len, 0, 64U - ctx->buffer_len);
    sha256_compress(ctx->state, ctx->buffer);
    ctx->buffer_len = 0;
  }
  std::memset(ctx->buffer + ctx->buffer_len, 0, 56U - ctx->buffer_len);
  store_be64(ctx->buffer + 56U, bit_len);
  sha256_compress(ctx->state, ctx->buffer);

  for (int i = 0; i < 8; ++i) {
    store_be32(digest->data() + i * 4, ctx->state[i]);
  }
}

void node_ota_sha256(
    const uint8_t *data,
    std::size_t size,
    std::array<uint8_t, kNodeOtaSha256Bytes> *digest) {
  NodeOtaSha256Context ctx{};
  node_ota_sha256_init(&ctx);
  if (data != nullptr && size > 0) {
    node_ota_sha256_update(&ctx, data, size);
  }
  node_ota_sha256_finish(&ctx, digest);
}

void node_ota_sha512(
    const uint8_t *data,
    std::size_t size,
    std::array<uint8_t, kNodeOtaSha512Bytes> *digest) {
  if (digest == nullptr) return;
  Sha512Context ctx{};
  sha512_init(&ctx);
  if (data != nullptr && size > 0) {
    sha512_update(&ctx, data, size);
  }
  sha512_finish(&ctx, digest->data());
}

bool node_ota_ed25519_verify(
    const std::array<uint8_t, kNodeOtaEd25519PublicKeyBytes> &public_key,
    const uint8_t *message,
    std::size_t message_len,
    const uint8_t *signature,
    std::size_t signature_len) {
  if (signature == nullptr || signature_len != kNodeOtaEd25519SignatureBytes) {
    return false;
  }
  if (message == nullptr && message_len != 0) {
    return false;
  }

  // Reject all-zero public key.
  bool any_nonzero = false;
  for (uint8_t b : public_key) {
    if (b != 0) {
      any_nonzero = true;
      break;
    }
  }
  if (!any_nonzero) return false;

  // Enforce canonical S < L (prevents signature malleability per RFC 8032).
  const uint8_t *sig_r = signature;
  const uint8_t *sig_s = signature + 32;
  if (!le_less_than(sig_s, kOrderL)) {
    return false;
  }

  // Decode -A from public_key.
  Gf neg_a[4];
  if (!unpack_neg(neg_a, public_key.data())) {
    return false;
  }

  // Compute k = SHA-512(R || A || M) mod L.
  uint8_t h[64];
  Sha512Context ctx{};
  sha512_init(&ctx);
  sha512_update(&ctx, sig_r, 32);
  sha512_update(&ctx, public_key.data(), 32);
  if (message_len > 0) {
    sha512_update(&ctx, message, message_len);
  }
  sha512_finish(&ctx, h);
  reduce_scalar(h);

  // Compute R' = [S]B + [k](-A) = [S]B - [k]A and verify pack(R') == R.
  Gf p[4];
  Gf q[4];
  scalarmult(p, neg_a, h);
  scalarbase(q, sig_s);
  add_point(p, q);

  uint8_t check_r[32];
  pack_point(check_r, p);
  return node_ota_constant_time_equal(check_r, sig_r, 32);
}

bool node_ota_parse_hex_32(
    const std::string &hex,
    std::array<uint8_t, 32> *out) {
  if (out == nullptr || hex.size() != 64U) return false;
  auto nibble = [](char ch, uint8_t *val) -> bool {
    if (ch >= '0' && ch <= '9') {
      *val = static_cast<uint8_t>(ch - '0');
      return true;
    }
    if (ch >= 'a' && ch <= 'f') {
      *val = static_cast<uint8_t>(10 + (ch - 'a'));
      return true;
    }
    if (ch >= 'A' && ch <= 'F') {
      *val = static_cast<uint8_t>(10 + (ch - 'A'));
      return true;
    }
    return false;
  };
  for (std::size_t i = 0; i < 32U; ++i) {
    uint8_t hi = 0;
    uint8_t lo = 0;
    if (!nibble(hex[i * 2U], &hi) || !nibble(hex[i * 2U + 1U], &lo)) {
      out->fill(0);
      return false;
    }
    (*out)[i] = static_cast<uint8_t>((hi << 4u) | lo);
  }
  return true;
}

std::string node_ota_hex_lower(const uint8_t *data, std::size_t size) {
  static constexpr char kHex[] = "0123456789abcdef";
  std::string out(size * 2U, '0');
  for (std::size_t i = 0; i < size; ++i) {
    out[i * 2U] = kHex[(data[i] >> 4u) & 0x0fu];
    out[i * 2U + 1U] = kHex[data[i] & 0x0fu];
  }
  return out;
}

bool node_ota_constant_time_equal(
    const uint8_t *left,
    const uint8_t *right,
    std::size_t size) {
  if (left == nullptr || right == nullptr) return false;
  uint8_t diff = 0;
  for (std::size_t i = 0; i < size; ++i) {
    diff = static_cast<uint8_t>(diff | (left[i] ^ right[i]));
  }
  return diff == 0;
}

}  // namespace esphome::greenhouse_n3w_core

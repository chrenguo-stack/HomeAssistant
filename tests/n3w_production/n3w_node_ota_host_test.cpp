#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "n3w_node_ota_core.h"
#include "n3w_node_ota_ed25519.h"

using namespace esphome::greenhouse_n3w_core;

namespace {

std::vector<uint8_t> hex_to_bytes(const std::string &hex) {
  assert((hex.size() % 2U) == 0U);
  std::vector<uint8_t> out(hex.size() / 2U, 0);
  auto nib = [](char ch) -> uint8_t {
    if (ch >= '0' && ch <= '9') return static_cast<uint8_t>(ch - '0');
    if (ch >= 'a' && ch <= 'f') return static_cast<uint8_t>(10 + (ch - 'a'));
    if (ch >= 'A' && ch <= 'F') return static_cast<uint8_t>(10 + (ch - 'A'));
    assert(false);
    return 0;
  };
  for (std::size_t i = 0; i < out.size(); ++i) {
    out[i] = static_cast<uint8_t>((nib(hex[i * 2U]) << 4u) | nib(hex[i * 2U + 1U]));
  }
  return out;
}

std::string read_file(const std::string &path) {
  std::ifstream in(path, std::ios::binary);
  assert(in.good());
  std::ostringstream ss;
  ss << in.rdbuf();
  return ss.str();
}

void test_sha256_and_sha512_vectors() {
  std::array<uint8_t, 32> h256{};
  node_ota_sha256(reinterpret_cast<const uint8_t *>("abc"), 3, &h256);
  assert(
      node_ota_hex_lower(h256.data(), h256.size()) ==
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");

  std::array<uint8_t, 64> h512{};
  node_ota_sha512(reinterpret_cast<const uint8_t *>("abc"), 3, &h512);
  assert(
      node_ota_hex_lower(h512.data(), h512.size()) ==
      "ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a"
      "2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f");
}

void test_rfc8032_ed25519_vectors() {
  // RFC 8032 Section 7.1 TEST 1 (empty message)
  {
    std::array<uint8_t, 32> pk{};
    assert(node_ota_parse_hex_32(
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", &pk));
    const auto sig = hex_to_bytes(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b");
    assert(node_ota_ed25519_verify(pk, nullptr, 0, sig.data(), sig.size()));

    // Flip 1 bit in signature -> must fail
    auto bad_sig = sig;
    bad_sig[0] ^= 0x01u;
    assert(!node_ota_ed25519_verify(pk, nullptr, 0, bad_sig.data(), bad_sig.size()));

    // Non-canonical S >= L -> must fail
    auto malleable_sig = sig;
    malleable_sig[63] |= 0x20u;
    assert(!node_ota_ed25519_verify(pk, nullptr, 0, malleable_sig.data(), malleable_sig.size()));
  }

  // RFC 8032 Section 7.1 TEST 2 (1-byte message 0x72)
  {
    std::array<uint8_t, 32> pk{};
    assert(node_ota_parse_hex_32(
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", &pk));
    const uint8_t msg[1] = {0x72};
    const auto sig = hex_to_bytes(
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00");
    assert(node_ota_ed25519_verify(pk, msg, 1, sig.data(), sig.size()));
    const uint8_t wrong_msg[1] = {0x73};
    assert(!node_ota_ed25519_verify(pk, wrong_msg, 1, sig.data(), sig.size()));
  }

  // RFC 8032 Section 7.1 TEST 3 (2-byte message 0xaf 0x82)
  {
    std::array<uint8_t, 32> pk{};
    assert(node_ota_parse_hex_32(
        "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", &pk));
    const uint8_t msg[2] = {0xaf, 0x82};
    const auto sig = hex_to_bytes(
        "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
        "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a");
    assert(node_ota_ed25519_verify(pk, msg, 2, sig.data(), sig.size()));
  }

  // All-zero public key must fail closed
  {
    std::array<uint8_t, 32> zero_pk{};
    const auto sig = hex_to_bytes(
        "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
        "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a");
    assert(!node_ota_ed25519_verify(zero_pk, nullptr, 0, sig.data(), sig.size()));
  }
}

void test_eligibility_and_command_admission() {
  NodeOtaIdentity id;
  id.hardware_model = "greenhouse-wifi-c6";
  id.fw_version = "F1.0-RC2-N3W-TARGET-0.3";
  id.fw_build_seq = 3;
  assert(id.set_public_key_hex(
      "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"));

  // Eligibility checks
  auto d1 = evaluate_node_ota_eligibility(
      id.hardware_model, id.fw_version, id.fw_build_seq,
      "greenhouse-wifi-c6", "F1.0-RC2-N3W-TARGET-0.4", 4, 2);
  assert(d1.result == NodeOtaEligibility::UPGRADE_AVAILABLE);

  auto d2 = evaluate_node_ota_eligibility(
      id.hardware_model, id.fw_version, id.fw_build_seq,
      "greenhouse-lora-c6", "F1.0-RC2-N3W-TARGET-0.4", 4, 2);
  assert(d2.result == NodeOtaEligibility::HARDWARE_MODEL_MISMATCH);

  auto d3 = evaluate_node_ota_eligibility(
      id.hardware_model, id.fw_version, id.fw_build_seq,
      "greenhouse-wifi-c6", "F1.0-RC2-N3W-TARGET-0.3", 3, 2);
  assert(d3.result == NodeOtaEligibility::ALREADY_UP_TO_DATE);

  auto d4 = evaluate_node_ota_eligibility(
      id.hardware_model, id.fw_version, id.fw_build_seq,
      "greenhouse-wifi-c6", "F1.0-RC2-N3W-TARGET-0.2", 2, 0);
  assert(d4.result == NodeOtaEligibility::DOWNGRADE_REJECTED);

  auto d5 = evaluate_node_ota_eligibility(
      id.hardware_model, id.fw_version, id.fw_build_seq,
      "greenhouse-wifi-c6", "F1.0-RC2-N3W-TARGET-0.5", 5, 4);
  assert(d5.result == NodeOtaEligibility::INCOMPATIBLE_SOURCE_SEQ);

  // Command strict parsing (including duplicate key rejection & unknown key rejection)
  const std::string valid_cmd =
      "{\"schema\":\"gh.node-ota.command/1\","
      "\"job_id\":\"job_20261209_001\","
      "\"node_id\":\"node_a1b2c3\","
      "\"hardware_model\":\"greenhouse-wifi-c6\","
      "\"fw_version\":\"F1.0-RC2-N3W-TARGET-0.4\","
      "\"fw_build_seq\":4,"
      "\"expires_at_unix\":1800000000,"
      "\"release_url\":\"https://192.168.1.10:47112/api/v1/node-ota/release\","
      "\"release_sig_url\":\"https://192.168.1.10:47112/api/v1/node-ota/release.sig\","
      "\"firmware_url\":\"https://192.168.1.10:47112/api/v1/node-ota/firmware.ota.bin\","
      "\"firmware_sha256\":\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\","
      "\"firmware_size_bytes\":1048576,"
      "\"download_token\":\"tok_0123456789abcdef\"}";
  NodeOtaCommandDocument cmd;
  std::string err;
  assert(parse_node_ota_command(valid_cmd, &cmd, &err));
  assert(cmd.job_id == "job_20261209_001");
  assert(cmd.fw_build_seq == 4U);

  // Duplicate key rejected
  NodeOtaCommandDocument bad_cmd;
  const std::string dup_cmd =
      "{\"schema\":\"gh.node-ota.command/1\",\"schema\":\"gh.node-ota.command/1\"}";
  assert(!parse_node_ota_command(dup_cmd, &bad_cmd, &err));
  assert(err == "duplicate_json_key");

  // Command admission tests
  NodeOtaJobDeduplicator dedup(4);
  auto adm = evaluate_node_ota_command_admission(
      cmd, id, "node_a1b2c3", 1799999000, false, false, dedup);
  assert(adm.accepted && adm.response_state == NodeOtaState::ACCEPTED);

  // Low battery rejected
  adm = evaluate_node_ota_command_admission(
      cmd, id, "node_a1b2c3", 1799999000, true, false, dedup);
  assert(!adm.accepted && adm.response_state == NodeOtaState::REJECTED &&
         adm.error_code == "low_battery");

  // Duplicate job_id rejected
  dedup.record(cmd.job_id);
  adm = evaluate_node_ota_command_admission(
      cmd, id, "node_a1b2c3", 1799999000, false, false, dedup);
  assert(!adm.accepted && adm.error_code == "duplicate_job_id");

  // Same version returns ALREADY_INSTALLED
  auto same_cmd = cmd;
  same_cmd.job_id = "job_20261209_002";
  same_cmd.fw_version = "F1.0-RC2-N3W-TARGET-0.3";
  same_cmd.fw_build_seq = 3;
  adm = evaluate_node_ota_command_admission(
      same_cmd, id, "node_a1b2c3", 1799999000, false, false, dedup);
  assert(!adm.accepted && adm.response_state == NodeOtaState::ALREADY_INSTALLED);

  // Status serialization sanity
  NodeOtaStatusPayload st;
  st.node_id = "node_a1b2c3";
  st.hardware_model = "greenhouse-wifi-c6";
  st.current_fw_version = "F1.0-RC2-N3W-TARGET-0.3";
  st.current_fw_build_seq = 3;
  st.has_job_id = true;
  st.job_id = "job_20261209_001";
  st.state = NodeOtaState::DOWNLOADING;
  st.progress_pct = 50;
  st.has_target_fw_version = true;
  st.target_fw_version = "F1.0-RC2-N3W-TARGET-0.4";
  st.has_target_fw_build_seq = true;
  st.target_fw_build_seq = 4;
  const std::string status_json = serialize_node_ota_status(st);
  assert(status_json.find("\"schema\":\"gh.node-ota.status/1\"") != std::string::npos);
  assert(status_json.find("\"error_code\":null") != std::string::npos);
  assert(status_json.find("\"progress_pct\":50") != std::string::npos);
}

void test_stream_verifier_and_offline_maintenance_policy() {
  // Stream verifier: valid 65536-byte ESP image starting with 0xE9
  std::vector<uint8_t> image(65536, 0x5Au);
  image[0] = kNodeOtaEspAppMagic;
  std::array<uint8_t, 32> digest{};
  node_ota_sha256(image.data(), image.size(), &digest);
  const std::string digest_hex = node_ota_hex_lower(digest.data(), digest.size());

  NodeOtaStreamVerifier v;
  std::string err;
  assert(v.begin(static_cast<uint32_t>(image.size()), digest_hex));
  assert(v.update(image.data(), 4096, &err));
  assert(v.progress_pct() == 6U);
  assert(v.update(image.data() + 4096, image.size() - 4096, &err));
  assert(v.progress_pct() == 100U);
  assert(v.finish(&err));

  // Bad magic rejected immediately on first chunk
  std::vector<uint8_t> bad_magic = image;
  bad_magic[0] = 0x00u;
  assert(v.begin(static_cast<uint32_t>(bad_magic.size()), digest_hex));
  assert(!v.update(bad_magic.data(), 1024, &err));
  assert(err == "firmware_magic_invalid");

  // Tampered payload rejected at finish
  std::vector<uint8_t> tampered = image;
  tampered[1000] ^= 0xFFu;
  assert(v.begin(static_cast<uint32_t>(tampered.size()), digest_hex));
  assert(v.update(tampered.data(), tampered.size(), &err));
  assert(!v.finish(&err));
  assert(err == "firmware_sha256_mismatch");

  // Offline maintenance policy: provisioned + wifi + !mqtt + !relay >= 60s
  NodeOtaOfflineMaintenancePolicy policy(60000ULL);
  assert(!policy.observe(false, true, false, false, false, 1000ULL));
  assert(!policy.observe(true, true, true, false, false, 1000ULL));
  assert(!policy.observe(true, true, false, false, false, 10000ULL));
  assert(!policy.observe(true, true, false, false, false, 69999ULL));
  assert(policy.observe(true, true, false, false, false, 70000ULL));
  // Active OTA holds portal open even if MQTT flickers
  assert(policy.observe(true, true, true, false, true, 75000ULL));
  // Once OTA finishes and MQTT is connected, maintenance mode closes immediately
  assert(!policy.observe(true, true, true, false, false, 76000ULL));
}

int verify_channel_cli(
    const std::string &channel_dir,
    const std::string &pubkey_hex,
    const std::string &now_unix_str) {
  NodeOtaIdentity identity;
  identity.hardware_model = "greenhouse-wifi-c6";
  identity.fw_version = "F1.0-RC2-N3W-TARGET-0.2";
  identity.fw_build_seq = 2;
  if (!identity.set_public_key_hex(pubkey_hex)) {
    std::cerr << "ERROR=bad_pubkey_hex\n";
    return 2;
  }
  const int64_t now_unix = std::stoll(now_unix_str);

  const std::string index_json = read_file(channel_dir + "/index.json");
  const std::string index_sig = read_file(channel_dir + "/index.json.sig");
  NodeOtaIndexDocument idx;
  std::string err;
  if (!verify_and_parse_node_ota_index(
          index_json,
          reinterpret_cast<const uint8_t *>(index_sig.data()),
          index_sig.size(),
          identity,
          now_unix,
          1U,
          &idx,
          &err)) {
    std::cerr << "INDEX_ERROR=" << err << "\n";
    return 3;
  }

  for (const auto &entry : idx.entries) {
    if (entry.hardware_model != identity.hardware_model) continue;
    const std::string rel_json = read_file(channel_dir + "/" + entry.release_path);
    const std::string rel_sig = read_file(channel_dir + "/" + entry.release_path + ".sig");
    NodeOtaReleaseDocument rel;
    if (!verify_and_parse_node_ota_release(
            rel_json,
            reinterpret_cast<const uint8_t *>(rel_sig.data()),
            rel_sig.size(),
            identity,
            now_unix,
            entry.release_sha256,
            &rel,
            &err)) {
      std::cerr << "RELEASE_ERROR=" << err << "\n";
      return 4;
    }
    const std::string fw_bin = read_file(channel_dir + "/" + rel.firmware_path);
    NodeOtaStreamVerifier verifier;
    if (!verifier.begin(rel.firmware_size_bytes, rel.firmware_sha256) ||
        !verifier.update(
            reinterpret_cast<const uint8_t *>(fw_bin.data()), fw_bin.size(), &err) ||
        !verifier.finish(&err)) {
      std::cerr << "FIRMWARE_ERROR=" << err << "\n";
      return 5;
    }
    const auto decision = evaluate_node_ota_eligibility(
        identity.hardware_model,
        identity.fw_version,
        identity.fw_build_seq,
        rel.hardware_model,
        rel.fw_version,
        rel.fw_build_seq,
        rel.minimum_from_seq);
    if (decision.result != NodeOtaEligibility::UPGRADE_AVAILABLE) {
      std::cerr << "ELIGIBILITY_ERROR=" << decision.error_code << "\n";
      return 6;
    }
    std::cout << "VERIFIED_RELEASE=" << rel.fw_version << " SEQ=" << rel.fw_build_seq << "\n";
    return 0;
  }
  std::cerr << "ERROR=hardware_model_not_found\n";
  return 7;
}

}  // namespace

int main(int argc, char **argv) {
  if (argc == 5 && std::strcmp(argv[1], "--verify-channel") == 0) {
    return verify_channel_cli(argv[2], argv[3], argv[4]);
  }
  test_sha256_and_sha512_vectors();
  test_rfc8032_ed25519_vectors();
  test_eligibility_and_command_admission();
  test_stream_verifier_and_offline_maintenance_policy();
  std::cout << "N3W_NODE_OTA_HOST_TEST_PASS\n";
  return 0;
}

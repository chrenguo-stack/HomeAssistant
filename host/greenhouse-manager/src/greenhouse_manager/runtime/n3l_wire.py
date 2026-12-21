from __future__ import annotations

import hashlib
import hmac
import struct
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

FRAME_MAGIC = b"N3"
FRAME_VERSION = 0x01
HEADER_LEN = 20
TAG_LEN = 16
MAX_PAYLOAD_LEN = 92
MAX_FRAME_LEN = 128
MIN_FRAME_LEN = HEADER_LEN + TAG_LEN

UNBOUND_SHORT_ADDR = 0x0000
BROADCAST_SHORT_ADDR = 0xFFFF
MIN_SHORT_ADDR = 0x0001
MAX_SHORT_ADDR = 0xFFFE
KEY_LEN = 32
MAX_U16 = 0xFFFF
MAX_U32 = 0xFFFFFFFF
MAX_U64 = 0xFFFFFFFFFFFFFFFF
MIN_I32 = -(2**31)
MAX_I32 = 2**31 - 1

TELEM_FLAG_CLOCK_VALID = 0x01
TELEM_FLAG_MAINS_POWERED = 0x02
TELEM_ALLOWED_FLAGS = TELEM_FLAG_CLOCK_VALID | TELEM_FLAG_MAINS_POWERED
TELEM_ALLOWED_MASK = 0x007F
TELEM_BATTERY_PCT_UNKNOWN = 255

CMD_MAX_WINDOW_S = 10
CMD_MAX_ARG_LEN = 32
TS1_MAX_ERROR_S = 5
TS1_MIN_MAX_AGE_S = 60
TS1_MAX_MAX_AGE_S = 21600

GW_STATUS_FLAG_MQTT_UP = 0x01
GW_STATUS_FLAG_ACCEPTING = 0x02
GW_STATUS_FLAG_MAINS = 0x04
GW_STATUS_ALLOWED_FLAGS = (
    GW_STATUS_FLAG_MQTT_UP | GW_STATUS_FLAG_ACCEPTING | GW_STATUS_FLAG_MAINS
)

_HEADER_STRUCT = struct.Struct(">2sBBBBHHHII")
_NONCE_STRUCT = struct.Struct(">BBHII")
_SUBKEY_SCOPE_STRUCT = struct.Struct(">HH")
_TELEM_HEAD_STRUCT = struct.Struct(">IIHBH")
_TELEM_METRIC_STRUCT = struct.Struct(">Bi")
_CMD_REQ_HEAD_STRUCT = struct.Struct(">IIIHB")
_CMD_ACK_STRUCT = struct.Struct(">IBIII")
_TIME_SYNC_STRUCT = struct.Struct(">IQHI")
_PROBE_PING_STRUCT = struct.Struct(">IIB")
_PROBE_PONG_STRUCT = struct.Struct(">IIBB")
_HANDOVER_STRUCT = struct.Struct(">IHB")


class FrameType(IntEnum):
    TELEM = 0x01
    CMD_REQ = 0x02
    CMD_ACK = 0x03
    TIME_SYNC = 0x04
    PROBE_PING = 0x05
    PROBE_PONG = 0x06
    HANDOVER = 0x07


class MetricQuality(IntEnum):
    OK = 0
    WARMING = 1
    STALE = 2
    FAULT = 3
    NOT_PRESENT = 4


class ActionCode(IntEnum):
    NOOP_PING = 0x0001
    RELAY_SET = 0x0010


class CmdAckStatus(IntEnum):
    EXEC_OK = 0
    REJECT_CLOCK_UNSYNCED = 1
    REJECT_REPLAY = 2
    REJECT_EXPIRED = 3
    REJECT_STALE_PATH = 4
    REJECT_INVALID_ACTION = 5
    EXEC_FAILED = 6


class NodeRoleCode(IntEnum):
    SENSOR_BATTERY = 1
    CONTROL_MAINS = 2
    MIXED_MAINS = 3


class HandoverReason(IntEnum):
    INITIAL_BIND = 1
    PRIMARY_TIMEOUT = 2
    CONTROL_FAILOVER = 3
    T1_DIRECTED = 4


QUALITY_NAMES: dict[MetricQuality, str] = {
    MetricQuality.OK: "ok",
    MetricQuality.WARMING: "warming",
    MetricQuality.STALE: "stale",
    MetricQuality.FAULT: "fault",
    MetricQuality.NOT_PRESENT: "not_present",
}

TELEM_METRIC_SPECS: dict[int, tuple[str, int]] = {
    0: ("air_temperature_c", 100),
    1: ("air_humidity_pct", 100),
    2: ("co2_ppm", 1),
    3: ("illuminance_lx", 1),
    4: ("soil_temperature_c", 100),
    5: ("soil_moisture_pct", 100),
    6: ("soil_ec_us_cm", 1),
}

_VALID_PURPOSES = frozenset({"telem", "cmd_req", "cmd_ack", "ts1", "link"})


class N3lWireError(ValueError):
    """Base fail-closed error for N3-L wire protocol encoding or decoding."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail or code


class N3lFrameFormatError(N3lWireError):
    """Frame framing or header syntax violation."""


class N3lAuthError(N3lWireError):
    """AEAD tag or HMAC authentication failure."""


class N3lPayloadError(N3lWireError):
    """Semantic or structural violation in a decrypted/authenticated body."""


@dataclass(frozen=True, slots=True)
class FrameHeader:
    frame_type: FrameType
    flags: int
    src_short: int
    dst_short: int
    key_epoch: int
    boot_id: int
    seq: int
    payload_len: int = 0


@dataclass(frozen=True, slots=True)
class TelemMetric:
    bit: int
    quality: MetricQuality
    raw: int


@dataclass(frozen=True, slots=True)
class TelemBody:
    uptime_s: int
    sampled_unix_s: int
    vbat_mv: int
    battery_pct: int
    metrics: tuple[TelemMetric, ...]


@dataclass(frozen=True, slots=True)
class CmdReqBody:
    path_version: int
    issued_unix_s: int
    expires_unix_s: int
    action_code: int
    args: bytes


@dataclass(frozen=True, slots=True)
class CmdAckBody:
    path_version: int
    status: CmdAckStatus
    executed_unix_s: int
    cmd_high_water: int
    effect_count: int


@dataclass(frozen=True, slots=True)
class TimeSyncBody:
    path_version: int
    unix_s: int
    error_s: int
    max_age_s: int


@dataclass(frozen=True, slots=True)
class ProbePingBody:
    path_version: int
    nonce_u32: int
    role: NodeRoleCode


@dataclass(frozen=True, slots=True)
class ProbePongBody:
    path_version: int
    echo_nonce_u32: int
    gw_status_flags: int
    load_pct: int


@dataclass(frozen=True, slots=True)
class HandoverBody:
    new_path_version: int
    prev_gw_short: int
    reason: HandoverReason


FrameBody = (
    TelemBody
    | CmdReqBody
    | CmdAckBody
    | TimeSyncBody
    | ProbePingBody
    | ProbePongBody
    | HandoverBody
)


@dataclass(frozen=True, slots=True)
class DecodedFrame:
    header: FrameHeader
    body: FrameBody


def _require_int_range(
    value: object,
    low: int,
    high: int,
    *,
    error_cls: type[N3lWireError],
    code: str,
) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise error_cls(code)
    return value


def _require_key(key: object, *, code: str = "invalid_root_key") -> bytes:
    if not isinstance(key, bytes) or len(key) != KEY_LEN:
        raise N3lWireError(code, "root key must be 32 bytes")
    return key


def derive_subkey(
    root_key: bytes,
    purpose: str,
    system_id: str,
    scope_short: int,
    key_epoch: int,
) -> bytes:
    """Derive a 32-byte N3-L v1 subkey using HMAC-SHA256."""
    _require_key(root_key)
    if purpose not in _VALID_PURPOSES:
        raise N3lWireError("invalid_key_purpose", f"Unsupported key purpose: {purpose}")
    if not isinstance(system_id, str) or not system_id:
        raise N3lWireError("invalid_system_id", "system_id must be a non-empty ASCII string")
    try:
        system_id_bytes = system_id.encode("ascii")
    except UnicodeEncodeError as exc:
        raise N3lWireError("invalid_system_id", "system_id must be ASCII") from exc
    _require_int_range(scope_short, 0, MAX_U16, error_cls=N3lWireError, code="invalid_scope_short")
    _require_int_range(key_epoch, 1, MAX_U16, error_cls=N3lWireError, code="invalid_key_epoch")

    info = (
        b"N3L-V1|"
        + purpose.encode("ascii")
        + b"|"
        + system_id_bytes
        + b"|"
        + _SUBKEY_SCOPE_STRUCT.pack(scope_short, key_epoch)
    )
    return hmac.new(root_key, info, hashlib.sha256).digest()


def build_gcm_nonce(
    frame_type: FrameType,
    key_epoch: int,
    boot_id: int,
    seq: int,
) -> bytes:
    """Build the 12-byte AES-256-GCM nonce for N3-L v1 encrypted frames."""
    return _NONCE_STRUCT.pack(int(frame_type), 0, key_epoch, boot_id, seq)


def frame_key_domain(frame_type: FrameType) -> str:
    """Return 'node_root' for end-to-end frames or 'cluster_link' for link frames."""
    if frame_type in {
        FrameType.TELEM,
        FrameType.CMD_REQ,
        FrameType.CMD_ACK,
        FrameType.TIME_SYNC,
    }:
        return "node_root"
    return "cluster_link"


def _protection_params(header: FrameHeader) -> tuple[str, int, str]:
    ft = header.frame_type
    if ft is FrameType.TELEM:
        return ("telem", header.src_short, "gcm")
    if ft is FrameType.CMD_REQ:
        return ("cmd_req", header.dst_short, "gcm")
    if ft is FrameType.CMD_ACK:
        return ("cmd_ack", header.src_short, "gcm")
    if ft is FrameType.TIME_SYNC:
        return ("ts1", header.dst_short, "hmac")
    return ("link", UNBOUND_SHORT_ADDR, "hmac")


def _validate_header(header: FrameHeader, *, check_payload_len: bool) -> None:
    try:
        frame_type = FrameType(header.frame_type)
    except ValueError as exc:
        raise N3lFrameFormatError("invalid_frame_type") from exc

    flags = _require_int_range(
        header.flags, 0, 0xFF, error_cls=N3lFrameFormatError, code="invalid_flags"
    )
    if frame_type is FrameType.TELEM:
        if flags & ~TELEM_ALLOWED_FLAGS:
            raise N3lFrameFormatError("unknown_flags_bits")
    elif flags != 0:
        raise N3lFrameFormatError("unknown_flags_bits")

    _require_int_range(
        header.src_short,
        MIN_SHORT_ADDR,
        MAX_SHORT_ADDR,
        error_cls=N3lFrameFormatError,
        code="invalid_src_short",
    )
    dst_short = _require_int_range(
        header.dst_short,
        0,
        MAX_U16,
        error_cls=N3lFrameFormatError,
        code="invalid_dst_short",
    )
    if frame_type is FrameType.PROBE_PING:
        if dst_short != BROADCAST_SHORT_ADDR and not MIN_SHORT_ADDR <= dst_short <= MAX_SHORT_ADDR:
            raise N3lFrameFormatError("invalid_dst_short")
    elif not MIN_SHORT_ADDR <= dst_short <= MAX_SHORT_ADDR:
        raise N3lFrameFormatError("invalid_dst_short")

    _require_int_range(
        header.key_epoch, 1, MAX_U16, error_cls=N3lFrameFormatError, code="invalid_key_epoch"
    )
    _require_int_range(
        header.boot_id, 1, MAX_U32, error_cls=N3lFrameFormatError, code="invalid_boot_id"
    )
    min_seq = 1 if frame_type in {FrameType.CMD_REQ, FrameType.CMD_ACK, FrameType.TIME_SYNC} else 0
    _require_int_range(
        header.seq, min_seq, MAX_U32, error_cls=N3lFrameFormatError, code="invalid_seq"
    )

    if check_payload_len:
        _require_int_range(
            header.payload_len,
            0,
            MAX_PAYLOAD_LEN,
            error_cls=N3lFrameFormatError,
            code="invalid_payload_len",
        )


def peek_frame_header(frame: bytes) -> FrameHeader:
    """Parse and validate the 20-byte header and total length before key lookup."""
    if not isinstance(frame, (bytes, bytearray)):
        raise N3lFrameFormatError("frame_not_bytes")
    raw = bytes(frame)
    if not MIN_FRAME_LEN <= len(raw) <= MAX_FRAME_LEN:
        raise N3lFrameFormatError("frame_length_out_of_range")

    magic, ver, raw_ftype, flags, payload_len, src, dst, epoch, boot_id, seq = (
        _HEADER_STRUCT.unpack_from(raw, 0)
    )
    if magic != FRAME_MAGIC:
        raise N3lFrameFormatError("invalid_magic")
    if ver != FRAME_VERSION:
        raise N3lFrameFormatError("unsupported_version")
    if payload_len > MAX_PAYLOAD_LEN or len(raw) != HEADER_LEN + payload_len + TAG_LEN:
        raise N3lFrameFormatError("frame_length_mismatch")
    try:
        frame_type = FrameType(raw_ftype)
    except ValueError as exc:
        raise N3lFrameFormatError("invalid_frame_type") from exc

    header = FrameHeader(
        frame_type=frame_type,
        flags=flags,
        src_short=src,
        dst_short=dst,
        key_epoch=epoch,
        boot_id=boot_id,
        seq=seq,
        payload_len=payload_len,
    )
    _validate_header(header, check_payload_len=True)
    return header


def _encode_telem_body(body: TelemBody, flags: int) -> bytes:
    uptime_s = _require_int_range(
        body.uptime_s, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_uptime_s"
    )
    sampled_unix_s = _require_int_range(
        body.sampled_unix_s, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_sampled_unix_s"
    )
    clock_valid = bool(flags & TELEM_FLAG_CLOCK_VALID)
    if not clock_valid and sampled_unix_s != 0:
        raise N3lPayloadError("sampled_unix_s_nonzero_without_clock_valid")
    if clock_valid and sampled_unix_s == 0:
        raise N3lPayloadError("sampled_unix_s_zero_with_clock_valid")

    vbat_mv = _require_int_range(
        body.vbat_mv, 0, MAX_U16, error_cls=N3lPayloadError, code="invalid_vbat_mv"
    )
    battery_pct = _require_int_range(
        body.battery_pct, 0, 255, error_cls=N3lPayloadError, code="invalid_battery_pct"
    )
    if battery_pct > 100 and battery_pct != TELEM_BATTERY_PCT_UNKNOWN:
        raise N3lPayloadError("invalid_battery_pct")

    seen_bits: set[int] = set()
    ordered_metrics: list[TelemMetric] = []
    for metric in body.metrics:
        bit = _require_int_range(metric.bit, 0, 6, error_cls=N3lPayloadError, code="invalid_metric_bit")
        if bit in seen_bits:
            raise N3lPayloadError("duplicate_metric_bit")
        seen_bits.add(bit)
        try:
            quality = MetricQuality(metric.quality)
        except ValueError as exc:
            raise N3lPayloadError("invalid_metric_quality") from exc
        raw_val = _require_int_range(
            metric.raw, MIN_I32, MAX_I32, error_cls=N3lPayloadError, code="invalid_metric_raw"
        )
        if quality is not MetricQuality.OK and raw_val != 0:
            raise N3lPayloadError("nonzero_raw_for_non_ok_quality")
        ordered_metrics.append(TelemMetric(bit=bit, quality=quality, raw=raw_val))

    ordered_metrics.sort(key=lambda item: item.bit)
    presence_mask = 0
    for item in ordered_metrics:
        presence_mask |= 1 << item.bit

    parts = [
        _TELEM_HEAD_STRUCT.pack(uptime_s, sampled_unix_s, vbat_mv, battery_pct, presence_mask)
    ]
    for item in ordered_metrics:
        parts.append(_TELEM_METRIC_STRUCT.pack(int(item.quality), item.raw))
    return b"".join(parts)


def _decode_telem_body(plain: bytes, flags: int) -> TelemBody:
    if len(plain) < _TELEM_HEAD_STRUCT.size:
        raise N3lPayloadError("telem_body_truncated")
    uptime_s, sampled_unix_s, vbat_mv, battery_pct, presence_mask = (
        _TELEM_HEAD_STRUCT.unpack_from(plain, 0)
    )
    clock_valid = bool(flags & TELEM_FLAG_CLOCK_VALID)
    if not clock_valid and sampled_unix_s != 0:
        raise N3lPayloadError("sampled_unix_s_nonzero_without_clock_valid")
    if clock_valid and sampled_unix_s == 0:
        raise N3lPayloadError("sampled_unix_s_zero_with_clock_valid")
    if battery_pct > 100 and battery_pct != TELEM_BATTERY_PCT_UNKNOWN:
        raise N3lPayloadError("invalid_battery_pct")
    if presence_mask & ~TELEM_ALLOWED_MASK:
        raise N3lPayloadError("unknown_presence_mask_bits")

    present_bits = [bit for bit in range(7) if presence_mask & (1 << bit)]
    expected_len = _TELEM_HEAD_STRUCT.size + len(present_bits) * _TELEM_METRIC_STRUCT.size
    if len(plain) != expected_len:
        raise N3lPayloadError("telem_body_length_mismatch")

    metrics: list[TelemMetric] = []
    offset = _TELEM_HEAD_STRUCT.size
    for bit in present_bits:
        raw_quality, raw_val = _TELEM_METRIC_STRUCT.unpack_from(plain, offset)
        offset += _TELEM_METRIC_STRUCT.size
        try:
            quality = MetricQuality(raw_quality)
        except ValueError as exc:
            raise N3lPayloadError("invalid_metric_quality") from exc
        if quality is not MetricQuality.OK and raw_val != 0:
            raise N3lPayloadError("nonzero_raw_for_non_ok_quality")
        metrics.append(TelemMetric(bit=bit, quality=quality, raw=raw_val))

    return TelemBody(
        uptime_s=uptime_s,
        sampled_unix_s=sampled_unix_s,
        vbat_mv=vbat_mv,
        battery_pct=battery_pct,
        metrics=tuple(metrics),
    )


def _encode_cmd_req_body(body: CmdReqBody) -> bytes:
    path_version = _require_int_range(
        body.path_version, 1, MAX_U32, error_cls=N3lPayloadError, code="invalid_path_version"
    )
    issued = _require_int_range(
        body.issued_unix_s, 1, MAX_U32, error_cls=N3lPayloadError, code="invalid_issued_unix_s"
    )
    expires = _require_int_range(
        body.expires_unix_s, 1, MAX_U32, error_cls=N3lPayloadError, code="invalid_expires_unix_s"
    )
    window_s = expires - issued
    if not 0 < window_s <= CMD_MAX_WINDOW_S:
        raise N3lPayloadError("cmd_window_out_of_range")
    action_code = _require_int_range(
        body.action_code, 1, MAX_U16, error_cls=N3lPayloadError, code="invalid_action_code"
    )
    if not isinstance(body.args, bytes) or len(body.args) > CMD_MAX_ARG_LEN:
        raise N3lPayloadError("invalid_cmd_args")
    return _CMD_REQ_HEAD_STRUCT.pack(
        path_version, issued, expires, action_code, len(body.args)
    ) + body.args


def _decode_cmd_req_body(plain: bytes) -> CmdReqBody:
    if len(plain) < _CMD_REQ_HEAD_STRUCT.size:
        raise N3lPayloadError("cmd_req_body_truncated")
    path_version, issued, expires, action_code, arg_len = _CMD_REQ_HEAD_STRUCT.unpack_from(
        plain, 0
    )
    if path_version < 1:
        raise N3lPayloadError("invalid_path_version")
    if issued < 1 or expires <= issued or expires - issued > CMD_MAX_WINDOW_S:
        raise N3lPayloadError("cmd_window_out_of_range")
    if action_code < 1:
        raise N3lPayloadError("invalid_action_code")
    if arg_len > CMD_MAX_ARG_LEN or len(plain) != _CMD_REQ_HEAD_STRUCT.size + arg_len:
        raise N3lPayloadError("invalid_cmd_args")
    return CmdReqBody(
        path_version=path_version,
        issued_unix_s=issued,
        expires_unix_s=expires,
        action_code=action_code,
        args=plain[_CMD_REQ_HEAD_STRUCT.size :],
    )


def _encode_cmd_ack_body(body: CmdAckBody) -> bytes:
    path_version = _require_int_range(
        body.path_version, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_path_version"
    )
    try:
        status = CmdAckStatus(body.status)
    except ValueError as exc:
        raise N3lPayloadError("invalid_cmd_ack_status") from exc
    executed = _require_int_range(
        body.executed_unix_s, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_executed_unix_s"
    )
    if status is not CmdAckStatus.EXEC_OK and executed != 0:
        raise N3lPayloadError("executed_unix_s_nonzero_on_reject")
    cmd_hw = _require_int_range(
        body.cmd_high_water, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_cmd_high_water"
    )
    effect_count = _require_int_range(
        body.effect_count, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_effect_count"
    )
    return _CMD_ACK_STRUCT.pack(path_version, int(status), executed, cmd_hw, effect_count)


def _decode_cmd_ack_body(plain: bytes) -> CmdAckBody:
    if len(plain) != _CMD_ACK_STRUCT.size:
        raise N3lPayloadError("cmd_ack_body_length_mismatch")
    path_version, raw_status, executed, cmd_hw, effect_count = _CMD_ACK_STRUCT.unpack(plain)
    try:
        status = CmdAckStatus(raw_status)
    except ValueError as exc:
        raise N3lPayloadError("invalid_cmd_ack_status") from exc
    if status is not CmdAckStatus.EXEC_OK and executed != 0:
        raise N3lPayloadError("executed_unix_s_nonzero_on_reject")
    return CmdAckBody(
        path_version=path_version,
        status=status,
        executed_unix_s=executed,
        cmd_high_water=cmd_hw,
        effect_count=effect_count,
    )


def _encode_time_sync_body(body: TimeSyncBody) -> bytes:
    path_version = _require_int_range(
        body.path_version, 1, MAX_U32, error_cls=N3lPayloadError, code="invalid_path_version"
    )
    unix_s = _require_int_range(
        body.unix_s, 1, MAX_U64, error_cls=N3lPayloadError, code="invalid_unix_s"
    )
    error_s = _require_int_range(
        body.error_s, 0, TS1_MAX_ERROR_S, error_cls=N3lPayloadError, code="invalid_error_s"
    )
    max_age_s = _require_int_range(
        body.max_age_s,
        TS1_MIN_MAX_AGE_S,
        TS1_MAX_MAX_AGE_S,
        error_cls=N3lPayloadError,
        code="invalid_max_age_s",
    )
    return _TIME_SYNC_STRUCT.pack(path_version, unix_s, error_s, max_age_s)


def _decode_time_sync_body(plain: bytes) -> TimeSyncBody:
    if len(plain) != _TIME_SYNC_STRUCT.size:
        raise N3lPayloadError("time_sync_body_length_mismatch")
    path_version, unix_s, error_s, max_age_s = _TIME_SYNC_STRUCT.unpack(plain)
    if path_version < 1:
        raise N3lPayloadError("invalid_path_version")
    if unix_s < 1:
        raise N3lPayloadError("invalid_unix_s")
    if error_s > TS1_MAX_ERROR_S:
        raise N3lPayloadError("invalid_error_s")
    if not TS1_MIN_MAX_AGE_S <= max_age_s <= TS1_MAX_MAX_AGE_S:
        raise N3lPayloadError("invalid_max_age_s")
    return TimeSyncBody(
        path_version=path_version,
        unix_s=unix_s,
        error_s=error_s,
        max_age_s=max_age_s,
    )


def _encode_probe_ping_body(body: ProbePingBody) -> bytes:
    path_version = _require_int_range(
        body.path_version, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_path_version"
    )
    nonce_u32 = _require_int_range(
        body.nonce_u32, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_nonce_u32"
    )
    try:
        role = NodeRoleCode(body.role)
    except ValueError as exc:
        raise N3lPayloadError("invalid_role_code") from exc
    return _PROBE_PING_STRUCT.pack(path_version, nonce_u32, int(role))


def _decode_probe_ping_body(plain: bytes) -> ProbePingBody:
    if len(plain) != _PROBE_PING_STRUCT.size:
        raise N3lPayloadError("probe_ping_body_length_mismatch")
    path_version, nonce_u32, raw_role = _PROBE_PING_STRUCT.unpack(plain)
    try:
        role = NodeRoleCode(raw_role)
    except ValueError as exc:
        raise N3lPayloadError("invalid_role_code") from exc
    return ProbePingBody(path_version=path_version, nonce_u32=nonce_u32, role=role)


def _encode_probe_pong_body(body: ProbePongBody) -> bytes:
    path_version = _require_int_range(
        body.path_version, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_path_version"
    )
    echo_nonce = _require_int_range(
        body.echo_nonce_u32, 0, MAX_U32, error_cls=N3lPayloadError, code="invalid_echo_nonce_u32"
    )
    flags = _require_int_range(
        body.gw_status_flags, 0, 0xFF, error_cls=N3lPayloadError, code="invalid_gw_status_flags"
    )
    if flags & ~GW_STATUS_ALLOWED_FLAGS:
        raise N3lPayloadError("unknown_gw_status_flags")
    load_pct = _require_int_range(
        body.load_pct, 0, 100, error_cls=N3lPayloadError, code="invalid_load_pct"
    )
    return _PROBE_PONG_STRUCT.pack(path_version, echo_nonce, flags, load_pct)


def _decode_probe_pong_body(plain: bytes) -> ProbePongBody:
    if len(plain) != _PROBE_PONG_STRUCT.size:
        raise N3lPayloadError("probe_pong_body_length_mismatch")
    path_version, echo_nonce, flags, load_pct = _PROBE_PONG_STRUCT.unpack(plain)
    if flags & ~GW_STATUS_ALLOWED_FLAGS:
        raise N3lPayloadError("unknown_gw_status_flags")
    if load_pct > 100:
        raise N3lPayloadError("invalid_load_pct")
    return ProbePongBody(
        path_version=path_version,
        echo_nonce_u32=echo_nonce,
        gw_status_flags=flags,
        load_pct=load_pct,
    )


def _encode_handover_body(body: HandoverBody) -> bytes:
    new_path_version = _require_int_range(
        body.new_path_version, 1, MAX_U32, error_cls=N3lPayloadError, code="invalid_path_version"
    )
    prev_gw_short = _require_int_range(
        body.prev_gw_short, 0, MAX_SHORT_ADDR, error_cls=N3lPayloadError, code="invalid_prev_gw"
    )
    try:
        reason = HandoverReason(body.reason)
    except ValueError as exc:
        raise N3lPayloadError("invalid_handover_reason") from exc
    return _HANDOVER_STRUCT.pack(new_path_version, prev_gw_short, int(reason))


def _decode_handover_body(plain: bytes) -> HandoverBody:
    if len(plain) != _HANDOVER_STRUCT.size:
        raise N3lPayloadError("handover_body_length_mismatch")
    new_path_version, prev_gw_short, raw_reason = _HANDOVER_STRUCT.unpack(plain)
    if new_path_version < 1:
        raise N3lPayloadError("invalid_path_version")
    if prev_gw_short == BROADCAST_SHORT_ADDR:
        raise N3lPayloadError("invalid_prev_gw")
    try:
        reason = HandoverReason(raw_reason)
    except ValueError as exc:
        raise N3lPayloadError("invalid_handover_reason") from exc
    return HandoverBody(
        new_path_version=new_path_version,
        prev_gw_short=prev_gw_short,
        reason=reason,
    )


def _encode_body(header: FrameHeader, body: FrameBody) -> bytes:
    ft = header.frame_type
    if ft is FrameType.TELEM and isinstance(body, TelemBody):
        return _encode_telem_body(body, header.flags)
    if ft is FrameType.CMD_REQ and isinstance(body, CmdReqBody):
        return _encode_cmd_req_body(body)
    if ft is FrameType.CMD_ACK and isinstance(body, CmdAckBody):
        return _encode_cmd_ack_body(body)
    if ft is FrameType.TIME_SYNC and isinstance(body, TimeSyncBody):
        return _encode_time_sync_body(body)
    if ft is FrameType.PROBE_PING and isinstance(body, ProbePingBody):
        return _encode_probe_ping_body(body)
    if ft is FrameType.PROBE_PONG and isinstance(body, ProbePongBody):
        return _encode_probe_pong_body(body)
    if ft is FrameType.HANDOVER and isinstance(body, HandoverBody):
        return _encode_handover_body(body)
    raise N3lPayloadError("body_type_mismatch")


def _decode_body(header: FrameHeader, plain: bytes) -> FrameBody:
    ft = header.frame_type
    if ft is FrameType.TELEM:
        return _decode_telem_body(plain, header.flags)
    if ft is FrameType.CMD_REQ:
        return _decode_cmd_req_body(plain)
    if ft is FrameType.CMD_ACK:
        return _decode_cmd_ack_body(plain)
    if ft is FrameType.TIME_SYNC:
        return _decode_time_sync_body(plain)
    if ft is FrameType.PROBE_PING:
        return _decode_probe_ping_body(plain)
    if ft is FrameType.PROBE_PONG:
        return _decode_probe_pong_body(plain)
    if ft is FrameType.HANDOVER:
        return _decode_handover_body(plain)
    raise N3lFrameFormatError("invalid_frame_type")


def encode_frame(
    *,
    header: FrameHeader,
    body: FrameBody,
    system_id: str,
    root_key: bytes,
) -> bytes:
    """Encode, encrypt/authenticate, and validate one gh-n3l-wire-v1 frame."""
    _validate_header(header, check_payload_len=False)
    plain = _encode_body(header, body)
    if len(plain) > MAX_PAYLOAD_LEN:
        raise N3lFrameFormatError("payload_exceeds_max_len")

    header_bytes = _HEADER_STRUCT.pack(
        FRAME_MAGIC,
        FRAME_VERSION,
        int(header.frame_type),
        header.flags,
        len(plain),
        header.src_short,
        header.dst_short,
        header.key_epoch,
        header.boot_id,
        header.seq,
    )
    purpose, scope_short, mode = _protection_params(header)
    subkey = derive_subkey(root_key, purpose, system_id, scope_short, header.key_epoch)

    if mode == "gcm":
        nonce = build_gcm_nonce(header.frame_type, header.key_epoch, header.boot_id, header.seq)
        ciphertext_and_tag = AESGCM(subkey).encrypt(nonce, plain, header_bytes)
        frame = header_bytes + ciphertext_and_tag
    else:
        tag = hmac.new(subkey, header_bytes + plain, hashlib.sha256).digest()[:TAG_LEN]
        frame = header_bytes + plain + tag

    if len(frame) > MAX_FRAME_LEN:
        raise N3lFrameFormatError("frame_exceeds_max_len")
    return frame


def decode_frame(
    frame: bytes,
    *,
    system_id: str,
    root_key: bytes,
) -> DecodedFrame:
    """Authenticate, decrypt (if applicable), and strictly decode one wire frame."""
    header = peek_frame_header(frame)
    raw = bytes(frame)
    header_bytes = raw[:HEADER_LEN]
    payload_bytes = raw[HEADER_LEN : HEADER_LEN + header.payload_len]
    tag_bytes = raw[HEADER_LEN + header.payload_len :]

    purpose, scope_short, mode = _protection_params(header)
    subkey = derive_subkey(root_key, purpose, system_id, scope_short, header.key_epoch)

    if mode == "gcm":
        nonce = build_gcm_nonce(header.frame_type, header.key_epoch, header.boot_id, header.seq)
        try:
            plain = AESGCM(subkey).decrypt(nonce, payload_bytes + tag_bytes, header_bytes)
        except InvalidTag as exc:
            raise N3lAuthError("gcm_auth_failed") from exc
    else:
        expected_tag = hmac.new(subkey, header_bytes + payload_bytes, hashlib.sha256).digest()[
            :TAG_LEN
        ]
        if not hmac.compare_digest(expected_tag, tag_bytes):
            raise N3lAuthError("hmac_auth_failed")
        plain = payload_bytes

    body = _decode_body(header, plain)
    return DecodedFrame(header=header, body=body)


def decode_frame_with_keys(
    frame: bytes,
    *,
    system_id: str,
    node_root_key: bytes | None = None,
    cluster_link_key: bytes | None = None,
) -> DecodedFrame:
    """Decode one frame by selecting the appropriate key domain from its header."""
    header = peek_frame_header(frame)
    domain = frame_key_domain(header.frame_type)
    root_key = node_root_key if domain == "node_root" else cluster_link_key
    if root_key is None:
        raise N3lAuthError("missing_key_for_domain", f"Missing {domain} key")
    return decode_frame(frame, system_id=system_id, root_key=root_key)


def telem_to_canonical_payload(
    *,
    node_id: str,
    header: FrameHeader,
    body: TelemBody,
    cap_hash: str | None = None,
    fw_version: str | None = None,
) -> dict[str, Any]:
    """Map an authenticated TELEM frame into a canonical gh.telemetry/1 dict."""
    if header.frame_type is not FrameType.TELEM:
        raise N3lPayloadError("not_a_telem_frame")

    measurements: dict[str, int | float | None] = {}
    quality: dict[str, str] = {}
    presence_mask = 0

    for metric in body.metrics:
        field_name, scale = TELEM_METRIC_SPECS[metric.bit]
        presence_mask |= 1 << metric.bit
        quality[field_name] = QUALITY_NAMES[metric.quality]
        if metric.quality is MetricQuality.OK:
            measurements[field_name] = metric.raw if scale == 1 else metric.raw / scale
        else:
            measurements[field_name] = None

    mains_powered = bool(header.flags & TELEM_FLAG_MAINS_POWERED)
    battery_v = round(body.vbat_mv / 1000.0, 3) if body.vbat_mv > 0 else None
    battery_pct = body.battery_pct if body.battery_pct <= 100 else None
    if mains_powered:
        power_source = "main"
        power_low = False
    elif battery_v is not None or battery_pct is not None:
        power_source = "battery"
        power_low = (battery_pct is not None and battery_pct <= 20) or (
            battery_v is not None and battery_v < 3.4
        )
    else:
        power_source = "unknown"
        power_low = False

    document: dict[str, Any] = {
        "schema": "gh.telemetry/1",
        "node_id": node_id,
        "boot_id": f"boot_{header.boot_id:016x}",
        "seq": header.seq,
        "uptime_ms": body.uptime_s * 1000,
        "cap_hash": cap_hash if cap_hash is not None else f"n3l_v1_{presence_mask:04x}",
        "measurements": measurements,
        "quality": quality,
        "power": {
            "source": power_source,
            "battery_v": battery_v,
            "battery_pct": battery_pct,
            "low": power_low,
        },
    }

    if (header.flags & TELEM_FLAG_CLOCK_VALID) and body.sampled_unix_s > 0:
        document["sampled_at"] = (
            datetime.fromtimestamp(body.sampled_unix_s, tz=UTC)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
    if fw_version is not None:
        document["fw_version"] = fw_version

    return document

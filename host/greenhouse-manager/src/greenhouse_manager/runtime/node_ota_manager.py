from __future__ import annotations

import contextlib
import hashlib
import hmac
import logging
import os
import secrets
import shutil
import sqlite3
import ssl
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .ingest import PublishMessage
from .node_ota_contract import (
    COMMAND_SCHEMA,
    FIRMWARE_MAX_BYTES,
    INDEX_MAX_BYTES,
    RELEASE_MAX_BYTES,
    NodeOtaContractError,
    NodeOtaEligibility,
    NodeOtaRelease,
    NodeOtaTrustPolicy,
    NodeUpgradeDecision,
    canonical_json_bytes,
    evaluate_node_upgrade_eligibility,
    parse_trust_policy,
    validate_node_ota_command,
    validate_node_ota_status,
    verify_node_ota_firmware_file,
    verify_node_ota_index,
    verify_node_ota_release,
)
from .topics import node_ota_command_topic

_LOGGER = logging.getLogger(__name__)

DEFAULT_HARDWARE_MODEL = "greenhouse-wifi-c6"
ACTIVE_JOB_STATES = frozenset(
    {
        "DISPATCHED",
        "ACCEPTED",
        "DOWNLOADING",
        "VERIFYING",
        "FLASHING",
        "REBOOTING",
    }
)
TERMINAL_JOB_STATES = frozenset(
    {
        "SUCCEEDED",
        "ALREADY_INSTALLED",
        "REJECTED",
        "FAILED",
        "ROLLED_BACK",
    }
)
ALLOWED_ARTIFACTS = frozenset(
    {
        "release.json",
        "release.json.sig",
        "firmware.ota.bin",
    }
)


class NodeOtaManagerError(RuntimeError):
    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


class NodeOtaDownloadForbidden(NodeOtaManagerError):
    pass


@dataclass(frozen=True, slots=True)
class CachedNodeOtaRelease:
    release: NodeOtaRelease
    release_sha256: str
    release_json_path: Path
    release_sig_path: Path
    firmware_bin_path: Path


@dataclass(frozen=True, slots=True)
class NodeOtaRecord:
    node_id: str
    hardware_model: str
    current_fw_version: str
    current_fw_build_seq: int
    last_ingress_source: str
    state: str
    progress_pct: int
    error_code: str | None
    active_job_id: str | None
    target_fw_version: str | None
    target_fw_build_seq: int | None
    target_release_sha256: str | None
    job_started_at_unix: int | None
    queued_at_unix: int | None
    updated_at_unix: int


@dataclass(frozen=True, slots=True)
class NodeOtaProjection:
    record: NodeOtaRecord
    cached_release: CachedNodeOtaRelease | None
    eligibility: NodeOtaEligibility | None
    relay_only: bool
    in_progress: bool
    installable: bool
    notice: str | None


@dataclass(frozen=True, slots=True)
class NodeOtaActionResult:
    status: str
    node_id: str
    job_id: str | None = None
    reason: str | None = None
    messages: tuple[PublishMessage, ...] = ()
    affected_nodes: tuple[str, ...] = ()


@dataclass(slots=True)
class _DownloadGrant:
    token: str
    job_id: str
    node_id: str
    release_sha256: str
    expires_at_unix: int
    firmware_downloads: int = 0
    manifest_downloads: int = 0


def _default_https_fetch(url: str, max_bytes: int, timeout_s: float = 20.0) -> bytes:
    if not url.startswith("https://"):
        raise NodeOtaManagerError("channel_url_must_be_https")
    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "greenhouse-manager-node-ota/1"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s, context=ctx) as resp:
            if getattr(resp, "status", 200) != 200:
                raise NodeOtaManagerError("channel_http_status_error")
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = resp.read(16384)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise NodeOtaManagerError("channel_payload_too_large")
                chunks.append(chunk)
            return b"".join(chunks)
    except NodeOtaManagerError:
        raise
    except Exception as exc:
        raise NodeOtaManagerError("channel_fetch_failed", str(exc)) from exc


def _write_readonly(path: Path, data: bytes) -> None:
    if path.exists():
        os.chmod(path, 0o644)
    path.write_bytes(data)
    os.chmod(path, 0o444)


def _join_url(base_url: str, relative_path: str) -> str:
    return f"{base_url.rstrip('/')}/{relative_path.lstrip('/')}"


class NodeOtaManager:
    """Global Ed25519-verified node release cache, per-node ledger, and concurrency=1 scheduler."""

    def __init__(
        self,
        *,
        system_id: str,
        trust_path: str | Path,
        cache_dir: str | Path,
        db_path: str | Path,
        advertised_host: str,
        http_port: int = 47115,
        max_concurrent_jobs: int = 1,
        job_timeout_s: int = 600,
        download_token_ttl_s: int = 300,
        clock: Callable[[], int] | None = None,
        https_fetcher: Callable[[str, int], bytes] | None = None,
    ) -> None:
        self.system_id = system_id
        self.trust_path = Path(trust_path).expanduser()
        self.cache_dir = Path(cache_dir).expanduser()
        self.db_path = Path(db_path).expanduser()
        self.advertised_host = advertised_host.strip()
        self.http_port = http_port
        self.max_concurrent_jobs = max(1, max_concurrent_jobs)
        self.job_timeout_s = max(60, job_timeout_s)
        self.download_token_ttl_s = max(60, download_token_ttl_s)
        self._clock = clock or (lambda: int(time.time()))
        self._https_fetcher = https_fetcher or _default_https_fetch
        self._lock = threading.RLock()

        self.cache_dir.mkdir(parents=True, exist_ok=True, mode=0o750)
        self.db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        with contextlib.suppress(OSError):
            os.chmod(self.db_path, 0o600)
        self._init_schema()

        self._trust: NodeOtaTrustPolicy | None = None
        self._cached_by_model: dict[str, CachedNodeOtaRelease] = {}
        self._cached_by_sha: dict[str, CachedNodeOtaRelease] = {}
        self._grants_by_token: dict[str, _DownloadGrant] = {}
        self._load_trust_if_present()
        self._load_existing_cache()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS channel_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS node_ota_state (
                    node_id TEXT PRIMARY KEY,
                    hardware_model TEXT NOT NULL,
                    current_fw_version TEXT NOT NULL,
                    current_fw_build_seq INTEGER NOT NULL,
                    last_ingress_source TEXT NOT NULL,
                    state TEXT NOT NULL,
                    progress_pct INTEGER NOT NULL,
                    error_code TEXT,
                    active_job_id TEXT,
                    target_fw_version TEXT,
                    target_fw_build_seq INTEGER,
                    target_release_sha256 TEXT,
                    job_started_at_unix INTEGER,
                    queued_at_unix INTEGER,
                    updated_at_unix INTEGER NOT NULL
                );
                """
            )

    def _get_meta_int(self, key: str, default: int = 0) -> int:
        row = self._conn.execute(
            "SELECT value FROM channel_meta WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return default
        try:
            return int(row["value"])
        except (TypeError, ValueError):
            return default

    def _set_meta(self, key: str, value: str) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO channel_meta(key, value) VALUES(?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def _load_trust_if_present(self) -> None:
        if not self.trust_path.is_file():
            return
        self._trust = parse_trust_policy(self.trust_path.read_bytes())

    def _require_trust(self) -> NodeOtaTrustPolicy:
        if self._trust is None:
            self._load_trust_if_present()
        if self._trust is None:
            raise NodeOtaManagerError("trust_policy_missing")
        return self._trust

    def _load_existing_cache(self) -> None:
        if self._trust is None:
            return
        index_path = self.cache_dir / "index.json"
        index_sig_path = self.cache_dir / "index.json.sig"
        if not index_path.is_file() or not index_sig_path.is_file():
            return
        try:
            self._activate_channel_dir_locked(self.cache_dir, promote_copy=False)
        except (NodeOtaContractError, NodeOtaManagerError, OSError) as exc:
            _LOGGER.warning("Ignoring stale or invalid cached node OTA channel: %s", exc)

    def sync_from_local_channel(self, channel_dir: str | Path) -> dict[str, CachedNodeOtaRelease]:
        """Verify an Ed25519-signed local channel directory and populate the read-only cache."""
        with self._lock:
            return self._activate_channel_dir_locked(
                Path(channel_dir).expanduser(),
                promote_copy=True,
            )

    def sync_from_remote(self) -> dict[str, CachedNodeOtaRelease]:
        """Fetch /node/ index + releases over HTTPS, verify Ed25519 + SHA-256, and cache read-only."""
        with self._lock:
            trust = self._require_trust()
            now_unix = self._clock()
            highest_seq = self._get_meta_int("highest_index_sequence", 0)

            index_raw = self._https_fetcher(
                _join_url(trust.base_url, "index.json"), INDEX_MAX_BYTES
            )
            index_sig = self._https_fetcher(
                _join_url(trust.base_url, "index.json.sig"), 128
            )
            index = verify_node_ota_index(
                trust,
                index_raw,
                index_sig,
                now_unix=now_unix,
                highest_observed_sequence=highest_seq,
            )

            with tempfile.TemporaryDirectory(prefix="node-ota-stage-") as tmp:
                stage_dir = Path(tmp)
                (stage_dir / "index.json").write_bytes(index_raw)
                (stage_dir / "index.json.sig").write_bytes(index_sig)

                for entry in index.entries:
                    rel_raw = self._https_fetcher(
                        _join_url(trust.base_url, entry.release_path), RELEASE_MAX_BYTES
                    )
                    rel_sig = self._https_fetcher(
                        _join_url(trust.base_url, f"{entry.release_path}.sig"), 128
                    )
                    release = verify_node_ota_release(
                        trust,
                        entry,
                        rel_raw,
                        rel_sig,
                        now_unix=now_unix,
                    )
                    fw_raw = self._https_fetcher(
                        _join_url(trust.base_url, release.firmware.path),
                        FIRMWARE_MAX_BYTES,
                    )

                    rel_dest = stage_dir / entry.release_path
                    rel_dest.parent.mkdir(parents=True, exist_ok=True)
                    rel_dest.write_bytes(rel_raw)
                    rel_dest.with_name(f"{rel_dest.name}.sig").write_bytes(rel_sig)

                    fw_dest = stage_dir / release.firmware.path
                    fw_dest.parent.mkdir(parents=True, exist_ok=True)
                    fw_dest.write_bytes(fw_raw)

                return self._activate_channel_dir_locked(stage_dir, promote_copy=True)

    def _activate_channel_dir_locked(
        self,
        source_dir: Path,
        *,
        promote_copy: bool,
    ) -> dict[str, CachedNodeOtaRelease]:
        trust = self._require_trust()
        now_unix = self._clock()
        highest_seq = self._get_meta_int("highest_index_sequence", 0)

        index_path = source_dir / "index.json"
        index_sig_path = source_dir / "index.json.sig"
        if not index_path.is_file() or not index_sig_path.is_file():
            raise NodeOtaManagerError("channel_index_missing")
        index_raw = index_path.read_bytes()
        index_sig = index_sig_path.read_bytes()
        index = verify_node_ota_index(
            trust,
            index_raw,
            index_sig,
            now_unix=now_unix,
            highest_observed_sequence=highest_seq,
        )

        verified_models: dict[str, CachedNodeOtaRelease] = {}
        verified_by_sha: dict[str, CachedNodeOtaRelease] = {}
        staged_payloads: list[tuple[str, bytes, bytes, Path, NodeOtaRelease]] = []

        for entry in index.entries:
            rel_src = (source_dir / entry.release_path).resolve()
            rel_sig_src = rel_src.with_name(f"{rel_src.name}.sig")
            if not rel_src.is_file() or not rel_sig_src.is_file():
                raise NodeOtaManagerError("channel_release_missing")
            rel_raw = rel_src.read_bytes()
            rel_sig = rel_sig_src.read_bytes()
            release = verify_node_ota_release(
                trust,
                entry,
                rel_raw,
                rel_sig,
                now_unix=now_unix,
            )
            fw_src = (source_dir / release.firmware.path).resolve()
            verify_node_ota_firmware_file(release, fw_src)
            staged_payloads.append((entry.release_sha256, rel_raw, rel_sig, fw_src, release))

        releases_root = self.cache_dir / "releases"
        releases_root.mkdir(parents=True, exist_ok=True, mode=0o750)

        for rel_sha, rel_raw, rel_sig, fw_src, release in staged_payloads:
            rel_dir = releases_root / rel_sha
            rel_dir.mkdir(parents=True, exist_ok=True, mode=0o750)
            rel_json_dst = rel_dir / "release.json"
            rel_sig_dst = rel_dir / "release.json.sig"
            fw_bin_dst = rel_dir / "firmware.ota.bin"
            if promote_copy:
                _write_readonly(rel_json_dst, rel_raw)
                _write_readonly(rel_sig_dst, rel_sig)
                if fw_src.resolve() != fw_bin_dst.resolve():
                    if fw_bin_dst.exists():
                        os.chmod(fw_bin_dst, 0o644)
                    shutil.copyfile(fw_src, fw_bin_dst)
                    os.chmod(fw_bin_dst, 0o444)
            cached = CachedNodeOtaRelease(
                release=release,
                release_sha256=rel_sha,
                release_json_path=rel_json_dst,
                release_sig_path=rel_sig_dst,
                firmware_bin_path=fw_bin_dst,
            )
            verified_models[release.hardware_model] = cached
            verified_by_sha[rel_sha] = cached

        if promote_copy:
            _write_readonly(self.cache_dir / "index.json", index_raw)
            _write_readonly(self.cache_dir / "index.json.sig", index_sig)

        self._cached_by_model = verified_models
        self._cached_by_sha.update(verified_by_sha)
        if index.sequence > highest_seq:
            self._set_meta("highest_index_sequence", str(index.sequence))
        self._set_meta("last_sync_unix", str(now_unix))
        return dict(self._cached_by_model)

    def cached_release_for_model(self, hardware_model: str) -> CachedNodeOtaRelease | None:
        with self._lock:
            return self._cached_by_model.get(hardware_model)

    def _row_to_record(self, row: sqlite3.Row) -> NodeOtaRecord:
        return NodeOtaRecord(
            node_id=str(row["node_id"]),
            hardware_model=str(row["hardware_model"]),
            current_fw_version=str(row["current_fw_version"]),
            current_fw_build_seq=int(row["current_fw_build_seq"]),
            last_ingress_source=str(row["last_ingress_source"]),
            state=str(row["state"]),
            progress_pct=int(row["progress_pct"]),
            error_code=row["error_code"],
            active_job_id=row["active_job_id"],
            target_fw_version=row["target_fw_version"],
            target_fw_build_seq=(
                int(row["target_fw_build_seq"])
                if row["target_fw_build_seq"] is not None
                else None
            ),
            target_release_sha256=row["target_release_sha256"],
            job_started_at_unix=(
                int(row["job_started_at_unix"])
                if row["job_started_at_unix"] is not None
                else None
            ),
            queued_at_unix=(
                int(row["queued_at_unix"]) if row["queued_at_unix"] is not None else None
            ),
            updated_at_unix=int(row["updated_at_unix"]),
        )

    def _get_record_locked(self, node_id: str) -> NodeOtaRecord | None:
        row = self._conn.execute(
            "SELECT * FROM node_ota_state WHERE node_id = ?", (node_id,)
        ).fetchone()
        return None if row is None else self._row_to_record(row)

    def _upsert_record_locked(self, record: NodeOtaRecord) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO node_ota_state (
                    node_id, hardware_model, current_fw_version, current_fw_build_seq,
                    last_ingress_source, state, progress_pct, error_code,
                    active_job_id, target_fw_version, target_fw_build_seq,
                    target_release_sha256, job_started_at_unix, queued_at_unix,
                    updated_at_unix
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    hardware_model = excluded.hardware_model,
                    current_fw_version = excluded.current_fw_version,
                    current_fw_build_seq = excluded.current_fw_build_seq,
                    last_ingress_source = excluded.last_ingress_source,
                    state = excluded.state,
                    progress_pct = excluded.progress_pct,
                    error_code = excluded.error_code,
                    active_job_id = excluded.active_job_id,
                    target_fw_version = excluded.target_fw_version,
                    target_fw_build_seq = excluded.target_fw_build_seq,
                    target_release_sha256 = excluded.target_release_sha256,
                    job_started_at_unix = excluded.job_started_at_unix,
                    queued_at_unix = excluded.queued_at_unix,
                    updated_at_unix = excluded.updated_at_unix
                """,
                (
                    record.node_id,
                    record.hardware_model,
                    record.current_fw_version,
                    record.current_fw_build_seq,
                    record.last_ingress_source,
                    record.state,
                    record.progress_pct,
                    record.error_code,
                    record.active_job_id,
                    record.target_fw_version,
                    record.target_fw_build_seq,
                    record.target_release_sha256,
                    record.job_started_at_unix,
                    record.queued_at_unix,
                    record.updated_at_unix,
                ),
            )

    def list_node_ids(self) -> tuple[str, ...]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT node_id FROM node_ota_state ORDER BY node_id ASC"
            ).fetchall()
            return tuple(str(r["node_id"]) for r in rows)

    def clear_node_state(self, node_id: str) -> None:
        with self._lock:
            self._revoke_grants_for_node_locked(node_id)
            with self._conn:
                self._conn.execute(
                    "DELETE FROM node_ota_state WHERE node_id = ?", (node_id,)
                )

    def observe_node_telemetry(
        self,
        node_id: str,
        *,
        fw_version: str | None,
        ingress_source: str,
    ) -> NodeOtaRecord:
        """Record latest telemetry firmware display string and Direct vs Relay ingress path."""
        source = "relay" if ingress_source == "relay" else "direct"
        now_unix = self._clock()
        with self._lock:
            existing = self._get_record_locked(node_id)
            if existing is None:
                record = NodeOtaRecord(
                    node_id=node_id,
                    hardware_model=DEFAULT_HARDWARE_MODEL,
                    current_fw_version=(fw_version or "unknown"),
                    current_fw_build_seq=0,
                    last_ingress_source=source,
                    state="IDLE",
                    progress_pct=0,
                    error_code=None,
                    active_job_id=None,
                    target_fw_version=None,
                    target_fw_build_seq=None,
                    target_release_sha256=None,
                    job_started_at_unix=None,
                    queued_at_unix=None,
                    updated_at_unix=now_unix,
                )
            else:
                updated_fw = fw_version if fw_version else existing.current_fw_version
                record = NodeOtaRecord(
                    node_id=existing.node_id,
                    hardware_model=existing.hardware_model,
                    current_fw_version=updated_fw,
                    current_fw_build_seq=existing.current_fw_build_seq,
                    last_ingress_source=source,
                    state=existing.state,
                    progress_pct=existing.progress_pct,
                    error_code=existing.error_code,
                    active_job_id=existing.active_job_id,
                    target_fw_version=existing.target_fw_version,
                    target_fw_build_seq=existing.target_fw_build_seq,
                    target_release_sha256=existing.target_release_sha256,
                    job_started_at_unix=existing.job_started_at_unix,
                    queued_at_unix=existing.queued_at_unix,
                    updated_at_unix=now_unix,
                )
            self._upsert_record_locked(record)
            return record

    def _revoke_grants_for_node_locked(self, node_id: str) -> None:
        stale_tokens = [
            tok for tok, g in self._grants_by_token.items() if g.node_id == node_id
        ]
        for tok in stale_tokens:
            self._grants_by_token.pop(tok, None)

    def _count_active_jobs_locked(self) -> int:
        placeholders = ",".join("?" for _ in ACTIVE_JOB_STATES)
        row = self._conn.execute(
            f"SELECT COUNT(*) AS cnt FROM node_ota_state WHERE state IN ({placeholders})",
            tuple(ACTIVE_JOB_STATES),
        ).fetchone()
        return 0 if row is None else int(row["cnt"])

    def _dispatch_job_locked(
        self,
        record: NodeOtaRecord,
        cached: CachedNodeOtaRelease,
        *,
        now_unix: int,
    ) -> tuple[NodeOtaRecord, PublishMessage]:
        job_id = f"ota_{now_unix}_{secrets.token_hex(6)}"
        token = secrets.token_urlsafe(24)
        expires_at = now_unix + self.download_token_ttl_s
        base = f"https://{self.advertised_host}:{self.http_port}/api/v1/node-ota/releases/{cached.release_sha256}"
        cmd_doc = {
            "schema": COMMAND_SCHEMA,
            "job_id": job_id,
            "node_id": record.node_id,
            "hardware_model": cached.release.hardware_model,
            "fw_version": cached.release.fw_version,
            "fw_build_seq": cached.release.fw_build_seq,
            "expires_at_unix": expires_at,
            "release_url": f"{base}/release.json",
            "release_sig_url": f"{base}/release.json.sig",
            "firmware_url": f"{base}/firmware.ota.bin",
            "firmware_sha256": cached.release.firmware.sha256,
            "firmware_size_bytes": cached.release.firmware.size_bytes,
            "download_token": token,
        }
        # Self-validate against Stage 1 command schema contract before publishing!
        validate_node_ota_command(canonical_json_bytes(cmd_doc), now_unix=now_unix)

        self._revoke_grants_for_node_locked(record.node_id)
        self._grants_by_token[token] = _DownloadGrant(
            token=token,
            job_id=job_id,
            node_id=record.node_id,
            release_sha256=cached.release_sha256,
            expires_at_unix=expires_at,
        )

        updated = NodeOtaRecord(
            node_id=record.node_id,
            hardware_model=record.hardware_model,
            current_fw_version=record.current_fw_version,
            current_fw_build_seq=record.current_fw_build_seq,
            last_ingress_source=record.last_ingress_source,
            state="DISPATCHED",
            progress_pct=0,
            error_code=None,
            active_job_id=job_id,
            target_fw_version=cached.release.fw_version,
            target_fw_build_seq=cached.release.fw_build_seq,
            target_release_sha256=cached.release_sha256,
            job_started_at_unix=now_unix,
            queued_at_unix=None,
            updated_at_unix=now_unix,
        )
        self._upsert_record_locked(updated)

        msg = PublishMessage(
            topic=node_ota_command_topic(self.system_id, record.node_id),
            payload=cmd_doc,
            qos=1,
            retain=False,
        )
        return updated, msg

    def _drain_queue_locked(self, *, now_unix: int) -> tuple[list[PublishMessage], list[str]]:
        messages: list[PublishMessage] = []
        affected: list[str] = []
        while self._count_active_jobs_locked() < self.max_concurrent_jobs:
            row = self._conn.execute(
                """
                SELECT * FROM node_ota_state
                WHERE state = 'QUEUED'
                ORDER BY COALESCE(queued_at_unix, updated_at_unix) ASC, node_id ASC
                LIMIT 1
                """
            ).fetchone()
            if row is None:
                break
            rec = self._row_to_record(row)
            cached = self._cached_by_model.get(rec.hardware_model)
            if rec.last_ingress_source == "relay" or cached is None:
                reason = (
                    "relay_only_ota_unsupported"
                    if rec.last_ingress_source == "relay"
                    else "release_not_cached"
                )
                failed = NodeOtaRecord(
                    node_id=rec.node_id,
                    hardware_model=rec.hardware_model,
                    current_fw_version=rec.current_fw_version,
                    current_fw_build_seq=rec.current_fw_build_seq,
                    last_ingress_source=rec.last_ingress_source,
                    state="REJECTED",
                    progress_pct=0,
                    error_code=reason,
                    active_job_id=None,
                    target_fw_version=None,
                    target_fw_build_seq=None,
                    target_release_sha256=None,
                    job_started_at_unix=None,
                    queued_at_unix=None,
                    updated_at_unix=now_unix,
                )
                self._upsert_record_locked(failed)
                affected.append(rec.node_id)
                continue

            elig = evaluate_node_upgrade_eligibility(
                node_hardware_model=rec.hardware_model,
                node_fw_version=rec.current_fw_version,
                node_fw_build_seq=rec.current_fw_build_seq,
                release=cached.release,
            )
            if not elig.eligible:
                state = (
                    "ALREADY_INSTALLED"
                    if elig.decision is NodeUpgradeDecision.ALREADY_UP_TO_DATE
                    else "REJECTED"
                )
                done = NodeOtaRecord(
                    node_id=rec.node_id,
                    hardware_model=rec.hardware_model,
                    current_fw_version=rec.current_fw_version,
                    current_fw_build_seq=rec.current_fw_build_seq,
                    last_ingress_source=rec.last_ingress_source,
                    state=state,
                    progress_pct=100 if state == "ALREADY_INSTALLED" else 0,
                    error_code=None if state == "ALREADY_INSTALLED" else elig.reason,
                    active_job_id=None,
                    target_fw_version=cached.release.fw_version,
                    target_fw_build_seq=cached.release.fw_build_seq,
                    target_release_sha256=cached.release_sha256,
                    job_started_at_unix=None,
                    queued_at_unix=None,
                    updated_at_unix=now_unix,
                )
                self._upsert_record_locked(done)
                affected.append(rec.node_id)
                continue

            _, msg = self._dispatch_job_locked(rec, cached, now_unix=now_unix)
            messages.append(msg)
            affected.append(rec.node_id)
        return messages, affected

    def request_node_upgrade(
        self,
        node_id: str,
        *,
        expected_fw_version: str | None = None,
        expected_fw_build_seq: int | None = None,
    ) -> NodeOtaActionResult:
        """Handle a Home Assistant user click to upgrade one specific node."""
        now_unix = self._clock()
        with self._lock:
            record = self._get_record_locked(node_id)
            if record is None:
                return NodeOtaActionResult(
                    status="rejected", node_id=node_id, reason="node_unknown"
                )
            if record.last_ingress_source == "relay":
                return NodeOtaActionResult(
                    status="rejected",
                    node_id=node_id,
                    reason="relay_only_ota_unsupported",
                )
            if record.state in ACTIVE_JOB_STATES or record.state == "QUEUED":
                return NodeOtaActionResult(
                    status="already_in_progress",
                    node_id=node_id,
                    job_id=record.active_job_id,
                    reason="ota_in_progress",
                )
            cached = self._cached_by_model.get(record.hardware_model)
            if cached is None:
                return NodeOtaActionResult(
                    status="rejected",
                    node_id=node_id,
                    reason="release_not_cached",
                )
            if (
                expected_fw_version is not None
                and cached.release.fw_version != expected_fw_version
            ) or (
                expected_fw_build_seq is not None
                and cached.release.fw_build_seq != expected_fw_build_seq
            ):
                return NodeOtaActionResult(
                    status="rejected",
                    node_id=node_id,
                    reason="target_release_changed",
                )

            elig = evaluate_node_upgrade_eligibility(
                node_hardware_model=record.hardware_model,
                node_fw_version=record.current_fw_version,
                node_fw_build_seq=record.current_fw_build_seq,
                release=cached.release,
            )
            if elig.decision is NodeUpgradeDecision.ALREADY_UP_TO_DATE:
                return NodeOtaActionResult(
                    status="already_installed",
                    node_id=node_id,
                    reason="already_up_to_date",
                )
            if not elig.eligible:
                return NodeOtaActionResult(
                    status="rejected",
                    node_id=node_id,
                    reason=elig.reason,
                )

            if self._count_active_jobs_locked() >= self.max_concurrent_jobs:
                queued = NodeOtaRecord(
                    node_id=record.node_id,
                    hardware_model=record.hardware_model,
                    current_fw_version=record.current_fw_version,
                    current_fw_build_seq=record.current_fw_build_seq,
                    last_ingress_source=record.last_ingress_source,
                    state="QUEUED",
                    progress_pct=0,
                    error_code=None,
                    active_job_id=None,
                    target_fw_version=cached.release.fw_version,
                    target_fw_build_seq=cached.release.fw_build_seq,
                    target_release_sha256=cached.release_sha256,
                    job_started_at_unix=None,
                    queued_at_unix=now_unix,
                    updated_at_unix=now_unix,
                )
                self._upsert_record_locked(queued)
                return NodeOtaActionResult(
                    status="queued",
                    node_id=node_id,
                    affected_nodes=(node_id,),
                )

            updated, msg = self._dispatch_job_locked(record, cached, now_unix=now_unix)
            return NodeOtaActionResult(
                status="dispatched",
                node_id=node_id,
                job_id=updated.active_job_id,
                messages=(msg,),
                affected_nodes=(node_id,),
            )

    def handle_node_status(
        self,
        topic_node_id: str,
        raw_payload: bytes,
    ) -> NodeOtaActionResult:
        """Process uplink `gh.node-ota.status/1` from a node and advance the rolling queue."""
        try:
            doc = validate_node_ota_status(raw_payload)
        except NodeOtaContractError as exc:
            return NodeOtaActionResult(
                status="rejected",
                node_id=topic_node_id,
                reason=exc.code,
            )

        if doc["node_id"] != topic_node_id:
            return NodeOtaActionResult(
                status="rejected",
                node_id=topic_node_id,
                reason="node_id_topic_mismatch",
            )

        now_unix = self._clock()
        with self._lock:
            existing = self._get_record_locked(topic_node_id)
            state = str(doc["state"])
            job_id = doc["job_id"]
            error_code = doc["error_code"]
            progress_pct = int(doc["progress_pct"])
            target_ver = doc["target_fw_version"]
            target_seq = doc["target_fw_build_seq"]

            # Ignore stale non-terminal progress for a different job_id if an active job differs.
            if (
                existing is not None
                and existing.active_job_id is not None
                and job_id is not None
                and job_id != existing.active_job_id
                and state not in {"IDLE", "SUCCEEDED", "ROLLED_BACK"}
            ):
                return NodeOtaActionResult(
                    status="ignored",
                    node_id=topic_node_id,
                    reason="stale_job_id",
                )

            ingress_source = "direct"
            active_job_id = existing.active_job_id if existing else None
            target_sha = existing.target_release_sha256 if existing else None
            job_started = existing.job_started_at_unix if existing else None
            queued_at = existing.queued_at_unix if existing else None

            if state in TERMINAL_JOB_STATES or state == "IDLE":
                self._revoke_grants_for_node_locked(topic_node_id)
                active_job_id = None
                job_started = None
                queued_at = None
                if state == "IDLE" and existing is not None and existing.state == "QUEUED":
                    # Preserve QUEUED state while node merely reports boot/heartbeat IDLE.
                    state = "QUEUED"
                    queued_at = existing.queued_at_unix
                    target_ver = existing.target_fw_version
                    target_seq = existing.target_fw_build_seq
            else:
                if job_id is not None:
                    active_job_id = job_id

            record = NodeOtaRecord(
                node_id=topic_node_id,
                hardware_model=str(doc["hardware_model"]),
                current_fw_version=str(doc["current_fw_version"]),
                current_fw_build_seq=int(doc["current_fw_build_seq"]),
                last_ingress_source=ingress_source,
                state=state,
                progress_pct=progress_pct,
                error_code=error_code,
                active_job_id=active_job_id,
                target_fw_version=target_ver,
                target_fw_build_seq=target_seq,
                target_release_sha256=target_sha,
                job_started_at_unix=job_started,
                queued_at_unix=queued_at,
                updated_at_unix=now_unix,
            )
            self._upsert_record_locked(record)

            queued_msgs: list[PublishMessage] = []
            affected = [topic_node_id]
            if state in TERMINAL_JOB_STATES or state == "IDLE":
                next_msgs, next_nodes = self._drain_queue_locked(now_unix=now_unix)
                queued_msgs.extend(next_msgs)
                for n in next_nodes:
                    if n not in affected:
                        affected.append(n)

            return NodeOtaActionResult(
                status="accepted",
                node_id=topic_node_id,
                job_id=job_id,
                messages=tuple(queued_msgs),
                affected_nodes=tuple(affected),
            )

    def expire_stale_jobs(self) -> NodeOtaActionResult:
        """Fail timed-out active OTA jobs, revoke their tokens, and advance queued nodes."""
        now_unix = self._clock()
        with self._lock:
            # Prune expired tokens.
            expired_tokens = [
                tok
                for tok, grant in self._grants_by_token.items()
                if grant.expires_at_unix <= now_unix
            ]
            for tok in expired_tokens:
                self._grants_by_token.pop(tok, None)

            placeholders = ",".join("?" for _ in ACTIVE_JOB_STATES)
            rows = self._conn.execute(
                f"SELECT * FROM node_ota_state WHERE state IN ({placeholders})",
                tuple(ACTIVE_JOB_STATES),
            ).fetchall()

            affected: list[str] = []
            for row in rows:
                rec = self._row_to_record(row)
                started = rec.job_started_at_unix or rec.updated_at_unix
                if now_unix - started < self.job_timeout_s:
                    continue
                self._revoke_grants_for_node_locked(rec.node_id)
                timed_out = NodeOtaRecord(
                    node_id=rec.node_id,
                    hardware_model=rec.hardware_model,
                    current_fw_version=rec.current_fw_version,
                    current_fw_build_seq=rec.current_fw_build_seq,
                    last_ingress_source=rec.last_ingress_source,
                    state="FAILED",
                    progress_pct=rec.progress_pct,
                    error_code="job_timeout",
                    active_job_id=None,
                    target_fw_version=rec.target_fw_version,
                    target_fw_build_seq=rec.target_fw_build_seq,
                    target_release_sha256=rec.target_release_sha256,
                    job_started_at_unix=None,
                    queued_at_unix=None,
                    updated_at_unix=now_unix,
                )
                self._upsert_record_locked(timed_out)
                affected.append(rec.node_id)

            next_msgs, next_nodes = self._drain_queue_locked(now_unix=now_unix)
            for n in next_nodes:
                if n not in affected:
                    affected.append(n)
            return NodeOtaActionResult(
                status="expired" if affected else "noop",
                node_id=affected[0] if affected else "",
                messages=tuple(next_msgs),
                affected_nodes=tuple(affected),
            )

    def authorize_download(
        self,
        *,
        bearer_token: str,
        release_sha256: str,
        artifact_name: str,
    ) -> Path:
        """Validate a scoped download_token and return the verified read-only cached file."""
        if artifact_name not in ALLOWED_ARTIFACTS:
            raise NodeOtaDownloadForbidden("artifact_not_allowed")
        if not bearer_token or len(bearer_token) > 128:
            raise NodeOtaDownloadForbidden("token_missing")

        now_unix = self._clock()
        with self._lock:
            matched: _DownloadGrant | None = None
            for tok, grant in self._grants_by_token.items():
                if hmac.compare_digest(tok, bearer_token):
                    matched = grant
                    break
            if matched is None:
                raise NodeOtaDownloadForbidden("token_invalid")
            if matched.expires_at_unix <= now_unix:
                self._grants_by_token.pop(matched.token, None)
                raise NodeOtaDownloadForbidden("token_expired")
            if not hmac.compare_digest(matched.release_sha256, release_sha256):
                raise NodeOtaDownloadForbidden("release_scope_mismatch")

            cached = self._cached_by_sha.get(release_sha256)
            if cached is None:
                raise NodeOtaDownloadForbidden("release_not_cached")

            if artifact_name == "firmware.ota.bin":
                if matched.firmware_downloads >= 1:
                    raise NodeOtaDownloadForbidden("firmware_download_limit_reached")
                matched.firmware_downloads += 1
                path = cached.firmware_bin_path
            elif artifact_name == "release.json":
                if matched.manifest_downloads >= 4:
                    raise NodeOtaDownloadForbidden("manifest_download_limit_reached")
                matched.manifest_downloads += 1
                path = cached.release_json_path
            else:
                if matched.manifest_downloads >= 4:
                    raise NodeOtaDownloadForbidden("manifest_download_limit_reached")
                matched.manifest_downloads += 1
                path = cached.release_sig_path

            if not path.is_file():
                raise NodeOtaDownloadForbidden("cached_file_missing")
            return path

    def project_node(self, node_id: str) -> NodeOtaProjection | None:
        with self._lock:
            rec = self._get_record_locked(node_id)
            if rec is None:
                return None
            cached = self._cached_by_model.get(rec.hardware_model)
            elig: NodeOtaEligibility | None = None
            if cached is not None:
                elig = evaluate_node_upgrade_eligibility(
                    node_hardware_model=rec.hardware_model,
                    node_fw_version=rec.current_fw_version,
                    node_fw_build_seq=rec.current_fw_build_seq,
                    release=cached.release,
                )
            relay_only = rec.last_ingress_source == "relay"
            in_progress = rec.state in ACTIVE_JOB_STATES or rec.state == "QUEUED"
            installable = (
                cached is not None
                and elig is not None
                and elig.eligible
                and not relay_only
                and not in_progress
            )
            notice: str | None = None
            if relay_only:
                notice = "当前节点通过中继接入，V1 需直连 Wi-Fi 后方可 OTA 升级。"
            elif rec.state == "QUEUED":
                notice = "已有其他节点正在升级，本节点已自动排队等待逐台滚动更新。"
            elif rec.state == "ROLLED_BACK":
                notice = "新固件启动健康检查未通过，节点已自动回滚至原版本。"
            elif rec.state == "REJECTED" and rec.error_code == "low_battery":
                notice = "节点当前电量偏低，已拒绝刷写；请接入电源或充电后重试。"
            elif rec.state in {"FAILED", "REJECTED"} and rec.error_code:
                notice = f"上次升级未完成（{rec.error_code}）。"
            elif elig is not None and elig.decision is NodeUpgradeDecision.INCOMPATIBLE_SOURCE_SEQ:
                notice = "当前固件版本过旧，需先升级过渡版本。"

            return NodeOtaProjection(
                record=rec,
                cached_release=cached,
                eligibility=elig,
                relay_only=relay_only,
                in_progress=in_progress,
                installable=installable,
                notice=notice,
            )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(16384)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()

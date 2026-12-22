from __future__ import annotations

import base64
import hashlib
import re
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .dynsec_plan import (
    GatewayCredentials,
    GatewayProvisioningPlan,
    build_gateway_provisioning_plan,
    generate_gateway_credentials,
)
from .n3l_router import DEFAULT_LORA_CHANNEL, VALID_LORA_ROLES
from .n3l_store import N3lSqliteStore
from .pairing_service import NodeIdentityProvisioner
from .registration import RegistrationRegistry

ALLOWED_LORA_MODELS = frozenset({"greenhouse-lora-c6"})
PROXY_REGISTRATION_CAPABILITY = "lora-proxy-registration"
_ROLE_CAPABILITY_MAP = {
    "lora-sensor-battery": "sensor_battery",
    "lora-control-mains": "control_mains",
    "lora-mixed-mains": "mixed_mains",
    "lora-gateway-mains": "gateway_mains",
}
_GATEWAY_ID_SANITIZE_RE = re.compile(r"[^a-z0-9_-]+")
DEFAULT_GATEWAY_LEASE_TTL_S = 30 * 86400


class N3lRegistrationError(RuntimeError):
    """Fail-closed N3-L first-registration classification or provisioning error."""


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _generate_non_zero_root_key(
    random_bytes: Callable[[int], bytes] = secrets.token_bytes,
) -> bytes:
    for _ in range(8):
        key = random_bytes(32)
        if isinstance(key, bytes) and len(key) == 32 and any(key):
            return key
    raise N3lRegistrationError("lora_root_key_generation_failed")


def derive_gateway_id(node_id: str) -> str:
    """Deterministically derive a valid gw_n3l_* gateway_id from a node_id."""
    cleaned = _GATEWAY_ID_SANITIZE_RE.sub("_", node_id.lower()).strip("_-")
    if not cleaned:
        cleaned = hashlib.sha256(node_id.encode("utf-8")).hexdigest()[:12]
    if len(cleaned) > 36:
        digest = hashlib.sha256(node_id.encode("utf-8")).hexdigest()[:8]
        cleaned = f"{cleaned[:27]}_{digest}"
    if len(cleaned) < 3:
        digest = hashlib.sha256(node_id.encode("utf-8")).hexdigest()[:6]
        cleaned = f"{cleaned}_{digest}"
    return f"gw_n3l_{cleaned}"


@dataclass(frozen=True, slots=True)
class LoraRegistrationProfile:
    transport: str
    lora_role: str
    gateway_authorized: bool = False


def classify_lora_registration(
    *,
    model: str,
    capabilities: Sequence[str],
    allow_gateway_auto_grant: bool = False,
) -> LoraRegistrationProfile | None:
    """Classify an authenticated Wi-Fi registration hello into a LoRa profile.

    - Rejects any LoRa proxy registration attempt fail-closed (ADR-0012 #1).
    - Unknown models receive zero LoRa or gateway privileges (returns None).
    - Gateway forwarding authority is never implicitly granted without explicit
      authorization (`allow_gateway_auto_grant=True`, ADR-0012 #3).
    """
    cap_set = {str(cap) for cap in capabilities}
    if PROXY_REGISTRATION_CAPABILITY in cap_set:
        raise N3lRegistrationError("lora_proxy_registration_forbidden")

    if model not in ALLOWED_LORA_MODELS:
        return None

    matched_roles = [
        role for cap, role in _ROLE_CAPABILITY_MAP.items() if cap in cap_set
    ]
    if len(matched_roles) > 1:
        raise N3lRegistrationError("ambiguous_lora_role")

    role = matched_roles[0] if matched_roles else "sensor_battery"
    if role not in VALID_LORA_ROLES:
        raise N3lRegistrationError("unsupported_lora_role")

    if role == "gateway_mains":
        if not allow_gateway_auto_grant:
            return None
        return LoraRegistrationProfile(
            transport="lora",
            lora_role="gateway_mains",
            gateway_authorized=True,
        )

    return LoraRegistrationProfile(
        transport="lora",
        lora_role=role,
        gateway_authorized=False,
    )


@dataclass(frozen=True, slots=True, repr=False)
class LoraProvisioningPayload:
    """Encrypted LoRa provisioning section attached to gh.pair.credentials/2."""

    transport: str
    lora_role: str
    lora_short_addr: int
    lora_key_epoch: int
    channel: int
    node_root_key: bytes | None = field(default=None, repr=False)
    cluster_link_key: bytes | None = field(default=None, repr=False)
    gateway_id: str | None = None
    gateway_lease_expires_at: str | None = None
    gateway_mqtt_username: str | None = None
    gateway_mqtt_client_id: str | None = None
    gateway_mqtt_password: str | None = field(default=None, repr=False)
    gateway_credential_generation: int | None = None

    def to_document(self) -> dict[str, object]:
        doc: dict[str, object] = {
            "channel": self.channel,
            "lora_key_epoch": self.lora_key_epoch,
            "lora_role": self.lora_role,
            "lora_short_addr": self.lora_short_addr,
            "transport": self.transport,
        }
        if self.node_root_key is not None:
            doc["node_root_key"] = _b64url(self.node_root_key)
        if self.cluster_link_key is not None:
            doc["cluster_link_key"] = _b64url(self.cluster_link_key)
        if self.gateway_id is not None:
            doc["gateway_id"] = self.gateway_id
            doc["gateway_lease_expires_at"] = self.gateway_lease_expires_at
            doc["gateway_mqtt_username"] = self.gateway_mqtt_username
            doc["gateway_mqtt_client_id"] = self.gateway_mqtt_client_id
            doc["gateway_mqtt_password"] = self.gateway_mqtt_password
            doc["gateway_credential_generation"] = self.gateway_credential_generation
        return doc

    def __repr__(self) -> str:
        return (
            "LoraProvisioningPayload("
            f"transport={self.transport!r}, lora_role={self.lora_role!r}, "
            f"lora_short_addr={self.lora_short_addr!r}, "
            f"lora_key_epoch={self.lora_key_epoch!r}, channel={self.channel!r}, "
            f"gateway_id={self.gateway_id!r}, "
            "node_root_key=<redacted>, cluster_link_key=<redacted>, "
            "gateway_mqtt_password=<redacted>)"
        )


@dataclass(slots=True)
class StagedN3lRegistration:
    """Reversible staged N3-L node or gateway lease allocation."""

    system_id: str
    hardware_id: str
    node_id: str
    payload: LoraProvisioningPayload
    store: N3lSqliteStore
    registration_registry: RegistrationRegistry | None
    identity_provisioner: NodeIdentityProvisioner
    gateway_plan: GatewayProvisioningPlan | None = None
    gateway_credentials: GatewayCredentials | None = None
    on_commit: Callable[[], None] | None = None
    committed: bool = False
    rolled_back: bool = False

    def commit(self) -> None:
        if self.rolled_back:
            raise N3lRegistrationError("n3l registration stage already rolled back")
        if self.committed:
            return
        if self.registration_registry is not None:
            self.registration_registry.set_lora_profile(
                self.hardware_id,
                lora_short_addr=self.payload.lora_short_addr,
                lora_role=self.payload.lora_role,
                lora_key_epoch=self.payload.lora_key_epoch,
                lora_gateway_id=self.payload.gateway_id,
            )
        self.committed = True
        if self.on_commit is not None:
            self.on_commit()

    def rollback(self) -> None:
        if self.committed or self.rolled_back:
            return
        failures: list[Exception] = []
        try:
            if self.payload.gateway_id is not None:
                self.store.delete_gateway_lease_stage(
                    self.system_id, self.payload.gateway_id
                )
            else:
                self.store.delete_node_stage(self.system_id, self.node_id)
        except Exception as error:
            failures.append(error)
        if self.gateway_plan is not None:
            try:
                self.identity_provisioner.deprovision(self.gateway_plan)
            except Exception as error:
                failures.append(error)
        self.rolled_back = True
        if failures:
            raise N3lRegistrationError("n3l registration rollback failed") from failures[0]


class N3lRegistrationProvisioner:
    """Auto-provision LoRa short addresses, root keys, and gateway leases during Wi-Fi registration."""

    def __init__(
        self,
        *,
        system_id: str,
        state_db_path: str | Path,
        allow_gateway_auto_grant: bool = False,
        gateway_lease_ttl_s: int = DEFAULT_GATEWAY_LEASE_TTL_S,
        channel: int = DEFAULT_LORA_CHANNEL,
        cluster_link_key: bytes | None = None,
        on_commit: Callable[[], None] | None = None,
        random_bytes: Callable[[int], bytes] = secrets.token_bytes,
    ) -> None:
        if gateway_lease_ttl_s < 60:
            raise ValueError("gateway_lease_ttl_s must be at least 60 seconds")
        if cluster_link_key is not None and (
            not isinstance(cluster_link_key, bytes)
            or len(cluster_link_key) != 32
            or not any(cluster_link_key)
        ):
            raise ValueError("cluster_link_key must be 32 non-zero bytes")
        self.system_id = system_id
        self.store = N3lSqliteStore(state_db_path)
        self.allow_gateway_auto_grant = allow_gateway_auto_grant
        self.gateway_lease_ttl = timedelta(seconds=gateway_lease_ttl_s)
        self.channel = channel
        self.cluster_link_key = cluster_link_key
        self.on_commit = on_commit
        self.random_bytes = random_bytes

    def close(self) -> None:
        self.store.close()

    def stage_for_registration(
        self,
        *,
        hardware_id: str,
        node_id: str,
        model: str,
        capabilities: Sequence[str],
        identity_provisioner: NodeIdentityProvisioner,
        registration_registry: RegistrationRegistry | None = None,
        now: datetime | None = None,
    ) -> StagedN3lRegistration | None:
        profile = classify_lora_registration(
            model=model,
            capabilities=capabilities,
            allow_gateway_auto_grant=self.allow_gateway_auto_grant,
        )
        if profile is None:
            return None

        observed_at = (now or datetime.now(UTC)).astimezone(UTC)

        if profile.lora_role == "gateway_mains":
            gateway_id = derive_gateway_id(node_id)
            gw_plan = build_gateway_provisioning_plan(
                system_id=self.system_id,
                gateway_id=gateway_id,
                generation=1,
            )
            gw_creds = generate_gateway_credentials(gw_plan)
            expires_at = observed_at + self.gateway_lease_ttl
            identity_provisioner.provision(gw_plan, gw_creds)
            try:
                short_addr = self.store.allocate_and_save_gateway_lease(
                    self.system_id,
                    gateway_id=gateway_id,
                    expires_at=expires_at,
                    channel=self.channel,
                )
            except Exception:
                identity_provisioner.deprovision(gw_plan)
                raise
            payload = LoraProvisioningPayload(
                transport="lora",
                lora_role="gateway_mains",
                lora_short_addr=short_addr,
                lora_key_epoch=1,
                channel=self.channel,
                cluster_link_key=self.cluster_link_key,
                gateway_id=gateway_id,
                gateway_lease_expires_at=(
                    expires_at.isoformat(timespec="seconds").replace("+00:00", "Z")
                ),
                gateway_mqtt_username=gw_creds.username,
                gateway_mqtt_client_id=gw_creds.client_id,
                gateway_mqtt_password=gw_creds.password,
                gateway_credential_generation=gw_creds.generation,
            )
            return StagedN3lRegistration(
                system_id=self.system_id,
                hardware_id=hardware_id,
                node_id=node_id,
                payload=payload,
                store=self.store,
                registration_registry=registration_registry,
                identity_provisioner=identity_provisioner,
                gateway_plan=gw_plan,
                gateway_credentials=gw_creds,
                on_commit=self.on_commit,
            )

        root_key = _generate_non_zero_root_key(self.random_bytes)
        short_addr = self.store.allocate_and_save_node(
            self.system_id,
            node_id=node_id,
            lora_role=profile.lora_role,
            lora_key_epoch=1,
            node_root_key=root_key,
            channel=self.channel,
        )
        payload = LoraProvisioningPayload(
            transport="lora",
            lora_role=profile.lora_role,
            lora_short_addr=short_addr,
            lora_key_epoch=1,
            channel=self.channel,
            node_root_key=root_key,
            cluster_link_key=self.cluster_link_key,
        )
        return StagedN3lRegistration(
            system_id=self.system_id,
            hardware_id=hardware_id,
            node_id=node_id,
            payload=payload,
            store=self.store,
            registration_registry=registration_registry,
            identity_provisioner=identity_provisioner,
            on_commit=self.on_commit,
        )

    def cleanup_uncommitted(
        self,
        *,
        node_id: str,
        identity_provisioner: NodeIdentityProvisioner,
    ) -> None:
        """Best-effort idempotent cleanup for crashed/uncommitted first registrations."""
        self.store.delete_node_stage(self.system_id, node_id)
        gateway_id = derive_gateway_id(node_id)
        if self.store.delete_gateway_lease_stage(self.system_id, gateway_id):
            gw_plan = build_gateway_provisioning_plan(
                system_id=self.system_id,
                gateway_id=gateway_id,
                generation=1,
            )
            identity_provisioner.deprovision(gw_plan)

from __future__ import annotations

import contextlib
import os
import stat
from pathlib import Path

from .c06b2_runtime_wiring import run_manager_service as run_c06b2_manager_service
from .config import Settings
from .credential_lifecycle import CredentialLifecycleStore
from .mqtt_service import ManagerMqttService
from .n3w_dynamic_pairing_window import (
    DynamicPairingWindowController,
    DynamicPairingWindowControlServer,
    N3wSimplifiedProductPairingWorker,
    dynamic_pairing_control_socket_path,
)
from .n3w_first_registration_intent import (
    FirstRegistrationIntentStore,
)
from .n3w_first_registration_reconciliation import (
    FirstRegistrationReconciler,
)
from .n3w_first_registration_transaction import (
    FirstRegistrationTransactionService,
)
from .n3w_node_application_keys import (
    SqliteNodeApplicationKeyAdmin,
    SqliteNodeApplicationKeyProvider,
)
from .n3w_node_identity_provisioner import (
    PahoNodeIdentityProvisioner,
)
from .n3w_peer_trust_store import SystemPeerTrustStore
from .n3w_registration_runtime import (
    RegistrationNetworkRuntime,
    RegistrationNetworkSettings,
    assemble_registration_network_runtime,
)
from .n3w_simplified_isolated_mqtt_service import N3wSimplifiedIsolatedMqttService
from .n3w_simplified_product_runtime import (
    SimplifiedProductPairingComposition,
    build_simplified_product_config_from_settings,
    build_simplified_product_pairing_composition,
)
from .node_ota_http import NodeOtaDownloadServer
from .node_ota_manager import NodeOtaManager
from .registration import RegistrationRegistry
from .replay_registry import ReplayRegistry
from .t1_ota_ipc import ApprovedManifestFileProvider, UnixSocketOtaBridge
from .t1_ota_manager import T1OtaManager


class N3wSimplifiedManagerRuntimeError(RuntimeError):
    """Production-shaped simplified N3-W Manager state is not safely composable."""


def _path_contains_symlink(path: Path) -> bool:
    current = path
    while True:
        if current.is_symlink():
            return True
        if current == current.parent:
            return False
        current = current.parent


def _require_existing_regular_file(path: Path, *, code: str) -> Path:
    if not path.is_absolute() or _path_contains_symlink(path):
        raise N3wSimplifiedManagerRuntimeError(code)
    try:
        info = path.stat()
    except OSError as error:
        raise N3wSimplifiedManagerRuntimeError(code) from error
    if not stat.S_ISREG(info.st_mode):
        raise N3wSimplifiedManagerRuntimeError(code)
    return path


def _require_existing_private_file(path: Path, *, code: str) -> Path:
    _require_existing_regular_file(path, code=code)
    info = path.stat()
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise N3wSimplifiedManagerRuntimeError(code)
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise N3wSimplifiedManagerRuntimeError(code)
    return path


class N3wSimplifiedManagerMqttService(N3wSimplifiedIsolatedMqttService):
    """Own simplified N3-W MQTT ingress plus its replay/key readers."""

    def __init__(
        self,
        settings: Settings,
        *,
        registration: RegistrationRegistry,
        replay: ReplayRegistry,
        keys: SqliteNodeApplicationKeyProvider,
        ota_manager: T1OtaManager | None = None,
        node_ota_manager: NodeOtaManager | None = None,
        node_ota_server: NodeOtaDownloadServer | None = None,
    ) -> None:
        self._owned_replay = replay
        self._owned_keys = keys
        super().__init__(
            settings,
            registration=registration,
            replay=replay,
            keys=keys,
            ota_manager=ota_manager,
            node_ota_manager=node_ota_manager,
            node_ota_server=node_ota_server,
        )

    def run(self) -> None:
        try:
            super().run()
        finally:
            self._owned_keys.close()
            self._owned_replay.close()


class N3wSimplifiedProductManagerMqttService(
    N3wSimplifiedManagerMqttService
):
    """Own normal N3-W MQTT plus simplified first-registration runtime."""

    def __init__(
        self,
        settings: Settings,
        *,
        registration: RegistrationRegistry,
        replay: ReplayRegistry,
        keys: SqliteNodeApplicationKeyProvider,
        pairing: SimplifiedProductPairingComposition,
        ota_manager: T1OtaManager | None = None,
        node_ota_manager: NodeOtaManager | None = None,
        node_ota_server: NodeOtaDownloadServer | None = None,
    ) -> None:
        self._product_pairing = pairing
        self._product_pairing_worker = (
            N3wSimplifiedProductPairingWorker(
                pairing
            )
        )

        super().__init__(
            settings,
            registration=registration,
            replay=replay,
            keys=keys,
            ota_manager=ota_manager,
            node_ota_manager=node_ota_manager,
            node_ota_server=node_ota_server,
        )
        if (
            self.n3l_ingress is not None
            and pairing.n3l_provisioner is not None
            and pairing.n3l_provisioner.on_commit is None
        ):
            pairing.n3l_provisioner.on_commit = (
                self.n3l_ingress.router.refresh_from_store
            )

    def run(self) -> None:
        self._product_pairing_worker.start()

        try:
            super().run()
        finally:
            self._product_pairing_worker.stop()


class N3wDynamicPairingManagerMqttService(
    N3wSimplifiedManagerMqttService
):
    """Own normal N3-W MQTT plus registration and dynamic pairing authority."""

    def __init__(
        self,
        settings: Settings,
        *,
        registration: RegistrationRegistry,
        replay: ReplayRegistry,
        keys: SqliteNodeApplicationKeyProvider,
        ota_manager: T1OtaManager | None = None,
        node_ota_manager: NodeOtaManager | None = None,
        node_ota_server: NodeOtaDownloadServer | None = None,
    ) -> None:
        self._settings = settings
        self._dynamic_pairing = (
            DynamicPairingWindowController(
                settings,
                registration=registration,
            )
        )
        self._pairing_control = (
            DynamicPairingWindowControlServer(
                self._dynamic_pairing,
                dynamic_pairing_control_socket_path(
                    settings
                ),
            )
        )
        self._first_registration_intents = (
            FirstRegistrationIntentStore()
        )
        self._registration_network: (
            RegistrationNetworkRuntime | None
        ) = None
        self._registration_credential_store: (
            CredentialLifecycleStore | None
        ) = None
        self._registration_key_admin: (
            SqliteNodeApplicationKeyAdmin | None
        ) = None
        self._registration_failure: Exception | None = None
        self._registration_ready = False

        super().__init__(
            settings,
            registration=registration,
            replay=replay,
            keys=keys,
            ota_manager=ota_manager,
            node_ota_manager=node_ota_manager,
            node_ota_server=node_ota_server,
        )

    @property
    def registration_ready(self) -> bool:
        return self._registration_ready

    @property
    def registration_failure_type(self) -> str | None:
        failure = self._registration_failure
        return None if failure is None else type(failure).__name__

    def _close_registration_resources(self) -> None:
        network = self._registration_network
        self._registration_network = None
        if network is not None:
            with contextlib.suppress(Exception):
                network.close()

        self._dynamic_pairing.set_registration_discovery_external(
            False
        )
        self._first_registration_intents.close_active()

        key_admin = self._registration_key_admin
        self._registration_key_admin = None
        if key_admin is not None:
            with contextlib.suppress(Exception):
                key_admin.close()

        credential_store = self._registration_credential_store
        self._registration_credential_store = None
        if credential_store is not None:
            with contextlib.suppress(Exception):
                credential_store.close()

        self._registration_ready = False

    def _start_registration_if_ready(self) -> bool:
        settings = self._settings
        credential_store: CredentialLifecycleStore | None = None
        key_admin: SqliteNodeApplicationKeyAdmin | None = None
        network: RegistrationNetworkRuntime | None = None

        try:
            if (
                settings.n3w_pairing_manager_id
                == "manager-disabled"
            ):
                raise N3wSimplifiedManagerRuntimeError(
                    "n3w_registration_manager_id_unavailable"
                )

            certificate = _require_existing_regular_file(
                Path(
                    settings
                    .n3w_registration_certificate_file
                ).expanduser(),
                code="n3w_registration_certificate_unavailable",
            )
            private_key = _require_existing_private_file(
                Path(
                    settings
                    .n3w_registration_private_key_file
                ).expanduser(),
                code="n3w_registration_private_key_unavailable",
            )

            peer_trust_path = Path(
                settings.n3w_peer_trust_db_path
            ).expanduser()
            peer_trust_path.parent.mkdir(
                parents=True,
                exist_ok=True,
                mode=0o700,
            )
            with SystemPeerTrustStore(
                peer_trust_path
            ) as peer_trust:
                peer_trust.initialize_baseline(
                    settings.system_id
                )
            os.chmod(
                peer_trust_path,
                0o600,
            )

            for value in (
                settings.n3w_provisioning_username,
                settings.n3w_provisioning_password,
                settings.n3w_provisioning_client_id,
            ):
                if value is None or not value:
                    raise N3wSimplifiedManagerRuntimeError(
                        "n3w_registration_provisioning_identity_unavailable"
                    )

            credential_store = CredentialLifecycleStore(
                settings.n3w_credential_lifecycle_db_path
            )
            key_admin = SqliteNodeApplicationKeyAdmin(
                settings.n3w_relay_authorization_db_path,
                settings.n3w_relay_key_dir,
                node_state=self.registration_registry.node_id_lease_state,
                recover_on_open=False,
            )
            identity = PahoNodeIdentityProvisioner(
                host=settings.mqtt_host,
                port=settings.mqtt_port,
                username=settings.n3w_provisioning_username,
                password=settings.n3w_provisioning_password,
                client_id=settings.n3w_provisioning_client_id,
                tls_enabled=settings.mqtt_tls,
                ca_file=settings.mqtt_ca_file,
            )
            reconciler = FirstRegistrationReconciler(
                registry=self.registration_registry,
                credential_store=credential_store,
                application_keys=key_admin,
                dynsec=identity,
                system_id=settings.system_id,
            )

            reconciler.reconcile_startup()

            transaction = FirstRegistrationTransactionService(
                registry=self.registration_registry,
                intents=self._first_registration_intents,
                window=self._dynamic_pairing,
                manager_id=settings.n3w_pairing_manager_id,
                system_id=settings.system_id,
                reconciler=reconciler,
            )
            self._dynamic_pairing.set_first_registration_close_callback(
                transaction.window_closed
            )

            network = assemble_registration_network_runtime(
                RegistrationNetworkSettings(
                    manager_id=settings.n3w_pairing_manager_id,
                    system_id=settings.system_id,
                    certificate_file=str(certificate),
                    private_key_file=str(private_key),
                ),
                transaction_service=transaction,
            )
            network.start()
            self._dynamic_pairing.set_registration_discovery_external(
                True
            )

            self._registration_credential_store = (
                credential_store
            )
            self._registration_key_admin = key_admin
            self._registration_network = network
            self._registration_failure = None
            self._registration_ready = True
            return True
        except Exception as error:
            if network is not None:
                with contextlib.suppress(Exception):
                    network.close()
            if key_admin is not None:
                with contextlib.suppress(Exception):
                    key_admin.close()
            if credential_store is not None:
                with contextlib.suppress(Exception):
                    credential_store.close()
            self._dynamic_pairing.set_first_registration_close_callback(
                None
            )
            self._dynamic_pairing.set_registration_discovery_external(
                False
            )
            self._first_registration_intents.close_active()
            self._registration_failure = error
            self._registration_ready = False
            return False

    def run(self) -> None:
        self._pairing_control.start()
        self._start_registration_if_ready()
        try:
            super().run()
        finally:
            try:
                self._close_registration_resources()
            finally:
                try:
                    self._pairing_control.stop()
                finally:
                    self._dynamic_pairing.stop()


def build_n3w_simplified_manager_service(
    settings: Settings,
    *,
    ota_manager: T1OtaManager | None = None,
    node_ota_manager: NodeOtaManager | None = None,
    node_ota_server: NodeOtaDownloadServer | None = None,
) -> N3wSimplifiedManagerMqttService:
    """Compose the Phase-4-proven Direct/Relay path for normal Manager startup.

    The transitional application-key database/key directory are reused read-only,
    but gateway grants and Manager PATH ownership are not consulted.
    """

    if not settings.n3w_runtime_enabled:
        raise N3wSimplifiedManagerRuntimeError("n3w_simplified_runtime_not_enabled")

    registration_path = _require_existing_regular_file(
        Path(settings.pairing_db_path).expanduser(),
        code="n3w_registration_store_unavailable",
    )
    replay_path = _require_existing_private_file(
        Path(settings.n3w_replay_db_path).expanduser(),
        code="n3w_replay_store_unavailable",
    )

    registration: RegistrationRegistry | None = None
    replay: ReplayRegistry | None = None
    keys: SqliteNodeApplicationKeyProvider | None = None
    try:
        registration = RegistrationRegistry(
            registration_path,
            pending_ttl_s=settings.pairing_pending_ttl_s,
        )
        replay = ReplayRegistry(replay_path)
        keys = SqliteNodeApplicationKeyProvider(
            settings.n3w_relay_authorization_db_path,
            settings.n3w_relay_key_dir,
        )
        keys.audit()
        return N3wDynamicPairingManagerMqttService(
            settings,
            registration=registration,
            replay=replay,
            keys=keys,
            ota_manager=ota_manager,
            node_ota_manager=node_ota_manager,
            node_ota_server=node_ota_server,
        )
    except Exception as error:
        if keys is not None:
            keys.close()
        if replay is not None:
            replay.close()
        if registration is not None:
            registration.close()
        if isinstance(error, N3wSimplifiedManagerRuntimeError):
            raise
        raise N3wSimplifiedManagerRuntimeError(
            "n3w_simplified_runtime_wiring_unavailable"
        ) from error


def build_n3w_simplified_product_manager_service(
    settings: Settings,
    *,
    ota_manager: T1OtaManager | None = None,
    node_ota_manager: NodeOtaManager | None = None,
    node_ota_server: NodeOtaDownloadServer | None = None,
) -> N3wSimplifiedProductManagerMqttService:
    """Compose final product first-registration and Direct/Relay runtime."""

    if (
        not settings.n3w_runtime_enabled
        or not settings.n3w_product_pairing_enabled
    ):
        raise N3wSimplifiedManagerRuntimeError(
            "n3w_product_pairing_runtime_not_enabled"
        )

    pairing: SimplifiedProductPairingComposition | None = None
    registration: RegistrationRegistry | None = None
    replay: ReplayRegistry | None = None
    keys: SqliteNodeApplicationKeyProvider | None = None

    try:
        product_config = (
            build_simplified_product_config_from_settings(
                settings
            )
        )

        pairing = (
            build_simplified_product_pairing_composition(
                settings,
                product_config,
            )
        )

        registration_path = (
            _require_existing_private_file(
                Path(
                    settings.pairing_db_path
                ).expanduser(),
                code=(
                    "n3w_registration_store_unavailable"
                ),
            )
        )

        replay_path = (
            _require_existing_private_file(
                Path(
                    settings.n3w_replay_db_path
                ).expanduser(),
                code="n3w_replay_store_unavailable",
            )
        )

        registration = RegistrationRegistry(
            registration_path,
            pending_ttl_s=(
                settings.pairing_pending_ttl_s
            ),
        )

        replay = ReplayRegistry(
            replay_path
        )

        keys = SqliteNodeApplicationKeyProvider(
            settings.n3w_relay_authorization_db_path,
            settings.n3w_relay_key_dir,
        )

        keys.audit()

        return N3wSimplifiedProductManagerMqttService(
            settings,
            registration=registration,
            replay=replay,
            keys=keys,
            pairing=pairing,
            ota_manager=ota_manager,
            node_ota_manager=node_ota_manager,
            node_ota_server=node_ota_server,
        )

    except Exception as error:
        if keys is not None:
            keys.close()

        if replay is not None:
            replay.close()

        if registration is not None:
            registration.close()

        if pairing is not None:
            pairing.close()

        if isinstance(
            error,
            N3wSimplifiedManagerRuntimeError,
        ):
            raise

        raise N3wSimplifiedManagerRuntimeError(
            "n3w_product_pairing_runtime_wiring_unavailable"
        ) from error


def build_t1_ota_manager(settings: Settings) -> T1OtaManager | None:
    """Build the opt-in non-privileged OTA bridge without host privileges."""

    if not getattr(settings, "n3w_t1_ota_enabled", False):
        return None
    manifest_provider = ApprovedManifestFileProvider(
        settings.n3w_t1_ota_manifest_path
    )
    bridge = UnixSocketOtaBridge(settings.n3w_t1_ota_socket_path)
    return T1OtaManager(
        installed_version=settings.n3w_t1_ota_installed_version or "",
        manifest_provider=manifest_provider,
        intent_sink=bridge,
        runtime_state_provider=bridge,
        product_status_provider=bridge,
        product_intent_provider=bridge,
    )


def build_node_ota_runtime(
    settings: Settings,
) -> tuple[NodeOtaManager | None, NodeOtaDownloadServer | None]:
    """Build the opt-in Node OTA verified cache, ledger, and LAN HTTPS server."""

    if not getattr(settings, "node_ota_enabled", False):
        return None, None
    manager = NodeOtaManager(
        system_id=settings.system_id,
        trust_path=settings.node_ota_trust_path,
        cache_dir=settings.node_ota_cache_dir,
        db_path=settings.node_ota_db_path,
        advertised_host=settings.node_ota_advertised_host,
        http_port=settings.node_ota_http_port,
        max_concurrent_jobs=settings.node_ota_max_concurrent_jobs,
        job_timeout_s=settings.node_ota_job_timeout_s,
    )
    server: NodeOtaDownloadServer | None = None
    if settings.node_ota_tls_cert_file and settings.node_ota_tls_key_file:
        try:
            server = NodeOtaDownloadServer(
                manager,
                bind_host=settings.node_ota_bind_host,
                port=settings.node_ota_http_port,
                cert_file=settings.node_ota_tls_cert_file,
                key_file=settings.node_ota_tls_key_file,
            )
        except Exception:
            manager.close()
            raise
    return manager, server


def build_manager_mqtt_service(settings: Settings) -> ManagerMqttService:
    """Select simplified N3-W when enabled; preserve the normal base otherwise."""

    ota_manager = build_t1_ota_manager(settings)
    node_ota_manager, node_ota_server = build_node_ota_runtime(settings)
    extra: dict[str, object] = {}
    if ota_manager is not None:
        extra["ota_manager"] = ota_manager
    if node_ota_manager is not None:
        extra["node_ota_manager"] = node_ota_manager
    if node_ota_server is not None:
        extra["node_ota_server"] = node_ota_server

    try:
        if settings.n3w_runtime_enabled:
            if settings.n3w_product_pairing_enabled:
                return build_n3w_simplified_product_manager_service(
                    settings,
                    **extra,  # type: ignore[arg-type]
                )
            return build_n3w_simplified_manager_service(
                settings,
                **extra,  # type: ignore[arg-type]
            )
        return ManagerMqttService(settings, **extra)  # type: ignore[arg-type]
    except Exception:
        if node_ota_server is not None:
            with contextlib.suppress(Exception):
                node_ota_server.close()
        if node_ota_manager is not None:
            with contextlib.suppress(Exception):
                node_ota_manager.close()
        raise


def run_manager_service(settings: Settings) -> None:
    """Run Manager/C06-B2 with the Phase 5-A N3-W service selector."""

    run_c06b2_manager_service(
        settings,
        service_factory=build_manager_mqtt_service,
    )

from __future__ import annotations

import array
import fcntl
import os
import re
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from n3w_t1_core_updater_ha_mounted_media import (
    _cached_bound_usb_inventory, _visible_disk_mounts, observe_bound_usb_presence,
)
from n3w_t1_core_updater_ha_usb_media import USB_FILESYSTEM
from n3w_t1_core_updater_ha_usb_state import HA_USB_TERMINAL_STATUSES, HaUsbStateStore
from n3w_t1_core_updater_v2_common import SHA256, UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore

EJECT_CONFIRMATION = "T1_OTA_EJECT_BOUND_DISK"
# Linux _IOR(0x12, 128, __u64) on the T1 Linux arm64 ABI.
_BLKGETDISKSEQ = 0x80081280
_SYS_BLOCK = Path("/sys/dev/block")
_SYS_DEVICES = Path("/sys/devices")
_DISK_NAME = re.compile(r"/dev/sd[a-z]+")
_DEVICE_NUMBER = re.compile(r"[0-9]{1,7}:[0-9]{1,7}")
_RECEIPT = "usb_safe_eject_receipt"
_FAILURES = (UpdaterV2Error, OSError, ValueError, TypeError)


@dataclass(frozen=True)
class Attachment:
    name: str
    device: str
    sequence: int
    block_path: Path
    domain: Path
    filesystem_name: str
    filesystem_device: str


def _boot_id() -> str:
    value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    if re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value) is None:
        raise UpdaterV2Error("ha_usb_eject_boot_identity_unavailable")
    return value


def _sequence(block: Path) -> int:
    raw = (block / "diskseq").read_text(encoding="ascii").strip()
    if re.fullmatch(r"[1-9][0-9]{0,19}", raw) is None:
        raise UpdaterV2Error("ha_usb_eject_disk_generation_unavailable")
    return int(raw)


def _usb_domain(path: Path) -> Path | None:
    for parent in path.parents:
        if (parent / "subsystem").resolve() == Path("/sys/bus/usb"):
            if "DEVTYPE=usb_device" in (parent / "uevent").read_text(encoding="ascii").splitlines():
                return parent
    return None


def _bound_attachment(uuid: str, root: Path) -> Attachment:
    matched, inventory = _cached_bound_usb_inventory(uuid, root)
    if matched is None:
        raise UpdaterV2Error("ha_usb_eject_media_not_observed")
    device = next(parent for row, _, parent in inventory if row is matched)
    if device is None or _DEVICE_NUMBER.fullmatch(device) is None:
        raise UpdaterV2Error("ha_usb_eject_disk_identity_unavailable")
    disks = [
        row for row, usb, parent in inventory
        if usb and parent == device and row["type"] == "disk" and row["maj:min"] == device
    ]
    if len(disks) != 1 or _DISK_NAME.fullmatch(disks[0]["name"]) is None:
        raise UpdaterV2Error("ha_usb_eject_disk_identity_unavailable")
    name = disks[0]["name"]
    metadata = os.stat(name, follow_symlinks=False)
    if not stat.S_ISBLK(metadata.st_mode) or f"{os.major(metadata.st_rdev)}:{os.minor(metadata.st_rdev)}" != device:
        raise UpdaterV2Error("ha_usb_eject_disk_identity_unavailable")
    block = (_SYS_BLOCK / device).resolve(strict=True)
    domain = _usb_domain(block)
    if domain is None:
        raise UpdaterV2Error("ha_usb_eject_disk_identity_unavailable")

    # Removing a USB device detaches all its interfaces. Restrict this to one
    # mass storage interface and one disk with no other block users in its domain.
    interfaces = [entry for entry in domain.iterdir() if (entry / "bInterfaceClass").exists()]
    if len(interfaces) != 1 or (interfaces[0] / "bInterfaceClass").read_text(encoding="ascii").strip() != "08":
        raise UpdaterV2Error("ha_usb_eject_shared_power_domain")
    for entry in _SYS_BLOCK.iterdir():
        other = entry.resolve(strict=True)
        if other == block or block in other.parents:
            continue
        if domain in other.parents:
            raise UpdaterV2Error("ha_usb_eject_shared_power_domain")
    descendants = set()
    for row, _, parent in inventory:
        if parent == device:
            member = row.get("maj:min")
            if not isinstance(member, str) or _DEVICE_NUMBER.fullmatch(member) is None:
                raise UpdaterV2Error("ha_usb_eject_disk_identity_unavailable")
            if row["type"] not in ("disk", "part"):
                raise UpdaterV2Error("ha_usb_eject_disk_in_use")
            descendants.add(member.encode("ascii"))
    if _visible_disk_mounts(descendants) != "NO_MOUNT_SEEN":
        raise UpdaterV2Error("ha_usb_eject_mounts_not_excluded")
    return Attachment(name, device, _sequence(block), block, domain, matched["name"], matched["maj:min"])


def _require_generation(descriptor: int, device: str, expected_sequence: int) -> None:
    metadata = os.fstat(descriptor)
    if not stat.S_ISBLK(metadata.st_mode) or f"{os.major(metadata.st_rdev)}:{os.minor(metadata.st_rdev)}" != device:
        raise UpdaterV2Error("ha_usb_eject_disk_generation_changed")
    sequence = array.array("Q", [0])
    fcntl.ioctl(descriptor, _BLKGETDISKSEQ, sequence)
    if sequence[0] != expected_sequence:
        raise UpdaterV2Error("ha_usb_eject_disk_generation_changed")


def _verify_bound_filesystem(attachment: Attachment, disk: int, uuid: str) -> None:
    descriptor = disk
    if attachment.filesystem_device != attachment.device:
        descriptor = os.open(attachment.filesystem_name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        _require_generation(descriptor, attachment.filesystem_device, attachment.sequence)
        probe = subprocess.run(
            ("blkid", "--probe", "--match-tag", "UUID", "--match-tag", "TYPE", "--output", "export",
             f"/proc/self/fd/{descriptor}"),
            check=True, capture_output=True, timeout=4, pass_fds=(descriptor,),
        )
        entries = probe.stdout.decode("ascii").splitlines()
        identities = [line.lower() for line in entries if line.startswith("UUID=")]
        formats = [line for line in entries if line.startswith("TYPE=")]
        if identities != [f"uuid={uuid}"] or formats != [f"TYPE={USB_FILESYSTEM}"]:
            raise UpdaterV2Error("ha_usb_eject_filesystem_identity_changed")
    finally:
        if descriptor != disk:
            os.close(descriptor)


def _release_attachment(attachment: Attachment, uuid: str, root: Path) -> None:
    # Take the kernel whole-disk claim independently of the sampled mount table.
    # Keep it held across the durable flush and USB removal so no filesystem
    # mount or device-mapper holder can slip in between those operations.
    disk = os.open(attachment.name, os.O_RDONLY | os.O_EXCL | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        _require_generation(disk, attachment.device, attachment.sequence)
        _verify_bound_filesystem(attachment, disk, uuid)
        # Pin the removal attribute to this sysfs object. A new USB device at
        # the same bus address cannot inherit this descriptor.
        descriptor = os.open(attachment.domain / "remove", os.O_WRONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "wb", buffering=0) as removal:
            if not os.path.samestat(os.stat(attachment.domain / "remove"), os.fstat(removal.fileno())):
                raise UpdaterV2Error("ha_usb_eject_disk_generation_changed")
            if _bound_attachment(uuid, root) != attachment:
                raise UpdaterV2Error("ha_usb_eject_disk_generation_changed")
            os.fsync(disk)
            if _sequence(_SYS_BLOCK / attachment.device) != attachment.sequence:
                raise UpdaterV2Error("ha_usb_eject_disk_generation_changed")
            if removal.write(b"1") != 1:
                raise UpdaterV2Error("ha_usb_eject_backend_failed")
    finally:
        os.close(disk)


def _receipt_current(receipt: dict[str, Any], root: Path) -> bool:
    disk = _SYS_BLOCK / receipt["device_number"]
    domain = _SYS_DEVICES / receipt["usb_sysfs_device"]
    return (
        receipt["boot_id"] == _boot_id()
        and not os.path.lexists(disk) and not os.path.lexists(domain)
        and observe_bound_usb_presence(receipt["usb_filesystem_uuid"], root) == "NOT_OBSERVED"
        and receipt["boot_id"] == _boot_id()
        and not os.path.lexists(disk) and not os.path.lexists(domain)
    )


def read_eject_state(store: V2StateStore) -> str:
    try:
        before = store.read_ha_usb_guard()
        if before is None or before.get("usb_filesystem_uuid") is None:
            return "NOT_BOUND"
        receipt = before.get(_RECEIPT)
        if receipt is not None and _receipt_current(receipt, store.root) and store.read_ha_usb_guard() == before:
            return "SAFE_TO_REMOVE"
    except _FAILURES:
        return "UNKNOWN"
    return "EJECT_NOT_VERIFIED"


def eject_bound_disk(store: V2StateStore, transaction_id: str, confirmation: str) -> str:
    if SHA256.fullmatch(transaction_id) is None or confirmation != EJECT_CONFIRMATION:
        raise UpdaterV2Error("ha_usb_eject_confirmation_invalid")
    with store.lock():
        document = store.require_idle()["ha"]
        if (
            document is None or document["transaction_id_sha256"] != transaction_id
            or document["status"] not in HA_USB_TERMINAL_STATUSES or document["recovery_required"] is not False
            or document.get("usb_filesystem_uuid") is None
        ):
            raise UpdaterV2Error("ha_usb_eject_terminal_binding_required")
        previous = document.get(_RECEIPT)
        if previous is not None and _receipt_current(previous, store.root):
            return "SAFE_TO_REMOVE"
        if previous is not None:
            # Revoke a receipt before trying a new attachment. A failed retry
            # must never make an earlier successful eject appear current again.
            del document[_RECEIPT]
            HaUsbStateStore(store.root).write(document)
        uuid = document["usb_filesystem_uuid"]
        boot = _boot_id()
        attachment = _bound_attachment(uuid, store.root)
        receipt = {
            "backend": "LINUX_EXCLUSIVE_FLUSH_USB_REMOVE", "boot_id": boot, "usb_filesystem_uuid": uuid,
            "transaction_id_sha256": transaction_id, "device_number": attachment.device,
            "disk_sequence": attachment.sequence,
            "usb_sysfs_device": attachment.domain.relative_to(_SYS_DEVICES).as_posix(),
        }
        try:
            _release_attachment(attachment, uuid, store.root)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise UpdaterV2Error("ha_usb_eject_backend_failed") from error
        for _ in range(10):
            if _receipt_current(receipt, store.root):
                document[_RECEIPT] = receipt
                HaUsbStateStore(store.root).write(document)
                return "SAFE_TO_REMOVE"
            time.sleep(0.1)
        raise UpdaterV2Error("ha_usb_eject_release_unverified")

# T1 Core Updater release archive contract

This directory defines the immutable release-archive model for T1_Core_Updater.

The updater is independently versioned from T1_Core_Stack.

```text
UPDATER_VERSION_AXIS=INDEPENDENT
STACK_VERSION_AXIS=INDEPENDENT
```

## Version policy

Updater versions use strict semantic versioning:

```text
MAJOR.MINOR.PATCH
```

The current development line is:

```text
CURRENT_UPDATER_DEVELOPMENT_VERSION=0.1.0
CURRENT_UPDATER_PRODUCTION_1_0_RELEASED=false
```

The project does not declare production `1.0.0` until Manager, Home Assistant and Broker
upgrade paths, rollback, interruption/recovery behavior, and Stack-release consumption have all
closed product-grade acceptance.

## Immutable archive

Formal releases are append-only:

```text
infra/n3w-t1/updater-releases/
  0.1.0/
    manifest.json
  0.2.0/
    manifest.json
  1.0.0/
    manifest.json
```

Freeze:

```text
UPDATER_RELEASE_STORAGE_MODEL=APPEND_ONLY
OLD_UPDATER_RELEASE_MUTATION_FORBIDDEN=true
SAME_UPDATER_VERSION_REPUBLISH_FORBIDDEN=true
LATEST_MUTABLE_UPDATER_BINARY_AUTHORITY=false
```

A newer updater release MUST NOT overwrite, replace, edit, or delete an older formal release.

The exact pyz binary does not need to be committed to Git. A release manifest may bind the
corresponding GitHub artifact and exact executable digest.

## Required release identity

A formal updater release manifest binds:

```text
updater_version
source_head
updater_pyz_sha256
checker_version
checker_sha256
recovery_manifest_sha256
artifact_id
artifact_digest_sha256
artifact_size_bytes
artifact_name
supported_target_schemas
supported_transaction_schemas
supported_stack_release_schemas
capabilities
release_state
predecessor
expires_at_unix
```

These identities are intentionally distinct:

```text
updater_version      = product/human version
source_head          = exact source authority
updater_pyz_sha256   = exact executable-byte identity
schema versions      = data-contract versions
```

None substitutes for another.

## Historical artifacts

Existing historical updater packages and closed Manager U1 evidence keep their current provenance:
artifact ID/digest, source head and pyz SHA256.

This architecture gate does not retroactively mint semantic versions for every historical updater
artifact and does not rewrite historical transaction records.

## Stack compatibility

T1_Core_Stack releases do not share the updater version number.

Compatibility is expressed primarily through required capabilities, for example:

```text
STACK_RELEASE_V1
HA_IMAGE_UPGRADE_V1
HA_RUNTIME_BINDING_MIGRATION_V1
STACK_ROLLBACK_V1
```

A minimum updater version may additionally be recorded for operator-facing checks, but capability
requirements remain the preferred compatibility authority.

## Signed Updater package

The local offer directory contains the original signed `manifest.json`, its raw 64-byte
detached Ed25519 signature `manifest.sig`, and the original recovery installation
ZIP as `recovery.zip`. The signed JSON schema is
`gh.n3w-t1-core-updater-release/1`. The candidate must be `APPROVED` in the manifest
and within its signed expiry. Verify the exact signed bytes without reserializing the JSON.

The manifest binds the original ZIP digest and length, GitHub artifact ID and name, and
the SHA-256 of the embedded recovery manifest. That embedded manifest binds the source
commit and every installable payload. The signed Updater manifest independently binds the
PYZ and the exact checker module bytes inside it. The checker version and declared backward
compatibility remain subject to candidate self-tests in the following UOTA stage.
The verifier reads a bounded ZIP and returns the exact verified payload bytes without extracting or executing them.

The protected host state directory provides two local inputs.

| File | Schema and fields |
| --- | --- |
| `updater-trust.json` | `gh.n3w-t1-core-updater-trust/1` with `public_key_der_base64` as an Ed25519 DER SubjectPublicKeyInfo. Only the separately enrolled Updater trust policy authorizes this verification. |
| `updater-installed.json` | `gh.n3w-t1-core-updater-installed/1` with `updater_version`, `updater_pyz_sha256`, and `highest_accepted_version`. The declared predecessor version and digest must match this record and the actual installed executable. The candidate version must exceed the high-water version. |

The protected files must be mode `0600` and owned by the verifying host account. The
signed `predecessor` object contains `updater_version` and `updater_pyz_sha256`.
The installed record is supplied by trusted host enrollment or later maintenance
commit. The verifier leaves it unchanged. The switching executor must revalidate
under the maintenance lock and preserve the high-water mark across recovery.

The installed bundle exposes the read-only host check
`ha-recovery.pyz check-updater-release --package <directory>` using the fixed host
state directory and installed PYZ. The source engineering CLI also exposes
`check-updater-release` with explicit `--state-root` and `--installed-pyz` for an
isolated verification case. Its `archive-updater-release` command accepts the same
inputs and an explicit `--archive-root`. It atomically publishes the original
manifest and signature under `<archive-root>/<updater_version>/`. A byte-identical
retry leaves the directory and files intact. Conflicting bytes for an archived
version are rejected.

UOTA-02 establishes offline verification and append-only metadata publication.
Host enrollment, actual switching and recovery behavior use their respective
authorization and acceptance stages.

## Fresh Install and Option C

PR #856 targets fresh installations only. The [offline spare kit](SPARE_TEST_ONLY.md)
uses temporary test trust and grants no trial or production authority. Both slots
must support the shipped IPC unit's `Type=notify` and `WatchdogSec=30s`.
Verify the four Updater records (`updater-bootstrap.json`, `updater-trust.json`,
`updater-installed.json` and `updater-activation.json`) and separate business trust.
Factory enrollment binds the initial accepted slot and sets its version as the
initial high-water mark.

Build the root-managed launcher and its independent service/timer using the
recovery builder's `--updater-bootstrap` option. This separate source-bound
enrollment artifact uses `gh.n3w-t1-updater-bootstrap-install/1`. The trusted
host enrollment binds the installed launcher and units in mode-0600
`updater-bootstrap.json`. Ordinary Updater offers keep the 13 recovery files
plus their manifest. They can stage the PYZ in a versioned slot while the
remaining installed recovery files and systemd units must still match.

When the protected business `signed-releases/trust.json` is present, Updater
verification requires a different decoded Ed25519 key. An unreadable or
invalid registered business policy prevents admission.

`arm-updater-trial --package <directory>` uses the protected
`updater-trial-authorization.json` policy with schema
`gh.n3w-t1-core-updater-trial-authorization/1`, exact `manifest_sha256`,
`predecessor_pyz_sha256`, and `expires_at_unix`. The [issuing core](../../../tools/n3w_t1_core_updater_self_update.py)
checks the grant and both slots under the maintenance and state directory locks.
It persists the higher watermark before publishing the ticket and appends the
authorization digest to `consumed_authorizations` in the same activation update
as the ticket. A raised watermark alone grants no execution.

For `gh.n3w-t1-core-updater-activation/2`, derive the logical state on read.
There is no persisted phase or state field.

| Logical state | Record | Admission |
| --- | --- | --- |
| `NORMAL` | `trial == null` | Select the verified `accepted` slot. |
| `PENDING_TRIAL` | `trial.remaining_attempts == 1` | Only the official IPC launch may consume a valid same-boot ticket. Persist 1 → 0 before execution. |
| `TRIAL_AWAITING_DECISION` | `trial.remaining_attempts == 0` | No further candidate launch. This includes revocation or interruption before execution. |

The trial permits only approved read-only operations. Recheck the transaction,
deadline, running identity and IPC health before accepting the same process.
The controller result `COMMITTED` selects the candidate. On failed trial,
independent recovery can revoke the ticket without waiting for the maintenance
lock, restart and verify the predecessor, then clear the trial (`ROLLED_BACK`).
Both terminal outcomes return to `NORMAL` and preserve the high-water mark and
consumption history. Neither outcome is a v2 state field. Reboot never renews
a ticket. Later startup failures after commit cannot authorize a downgrade.
Legacy records remain subject to their own recovery checks.

## HA recovery installation candidate

The HA target-binding workflow builds the recovery package from the exact checked-out
commit. Its source job publishes the candidate artifact and reports the SHA-256 of
`manifest.json`. The artifact binds the isolated recovery executable, boot service,
retry service and timer, application start condition, host IPC units and the staged
Compose candidate with the HA monitoring component and its configuration. A candidate is a source-level
installation artifact. Formal updater releases still follow the archive contract above.

Build the independent installer from the same verified commit with
`tools/n3w_t1_core_updater_ha_recovery_deploy.py --installer --source-head <commit> --destination installer.pyz`.
Keep it outside the recovery package. Verify the installer separately before using
`python3 -I installer.pyz install --package <directory> --manifest-sha256 <digest>`.
Obtain the package digest from the trusted workflow record. Factory builds bind
`installer.pyz` in the outer manifest and invoke its `factory-install` command.
Neither installation command is available through the running slot or launcher.
The installer enables persistence and reloads systemd definitions without starting units.
The first quiesce requires the boot service to be enabled and the retry timer to be
enabled and active. Initial installation and byte-identical retries use the same artifact.

The package builder derives `ha-ota-candidate.compose.yml` from the exact fresh
stack template. The installer stages it under `/opt/n3w-t1-core-updater`.
The candidate enables OTA in Manager and binds the host's `/run/n3w/t1-ota`
directory read-only. It also binds the packaged monitoring integration and a copy of
the approved HA configuration with monitoring enabled. Both services use the same
`GH_SYSTEM_ID`. Mounting the OTA directory lets Manager see socket recreation
and atomic replacement of the approved manifest. The mount requires the host
directory to exist. The candidate also requires
`GH_N3W_T1_OTA_INSTALLED_VERSION` to be supplied from the observed predecessor.
During an OTA transaction, the host status is the version authority for Manager.
Trial startup and acceptance keep the predecessor version visible until commit.
A rollback keeps the predecessor version, and a committed transaction reports
the accepted target even if its approved manifest is later removed.
The verified recovery bundle exposes `check-candidate-activation --manifest-sha256
<digest>`. It checks the installed bundle, the idle transaction store, the
running predecessor, the armed recovery timer and the Manager socket. It
compares rendered Compose using the host environment file and accepts only the
Manager OTA settings, the read-only OTA directory mount and the packaged HA monitoring
bindings. It checks the unmodified base HA configuration and inspects the running
Manager for the maintenance publisher. The frozen initial Manager image predates the
publisher. A compatible exact Manager image must be established separately before
HA activation. A successful check is evidence for a separate activation. The
recovery installer stages the files. After activation, the install worker proves
that a challenge crosses the active Manager and Broker and is received by HA
before stopping any service. Natural telemetry takes priority during target
acceptance and rollback, with the preverified challenge path available during
node silence.

The recovery bundle exposes the root-only `materialize-candidate` command for
an externally approved engineering candidate. It takes absolute paths via
`--approved-manifest` and `--target-archive`, an independently supplied
`--approved-manifest-sha256`, and `--expires-at-unix`. The host checks the
approved bytes, the running predecessor and the archive size, digest, tag
and ARM64 image format. It retains the incoming file and stages a mode-0600
copy in the private updater state directory, so allow disk space for that
copy. The result includes the verified `target_source` for a later preparation
approval. A retry reuses the exact staged copy.

The host writes the private release pin and then publishes the exact
approved manifest to Manager. Both operations share the transaction lock
used by new OTA requests. After an interruption, a mismatched pin and
manifest block new requests until the command is retried. This operation
stages engineering inputs only. Signed distribution and separate transaction
approvals apply at their respective stages.

### Signed HA-only distribution check

The recovery bundle exposes `check-signed-release --trust-policy ABSOLUTE_PATH`.
Provision the local policy independently of the release server. It has schema
`gh.n3w-t1-ota-release-trust/1` and fields `base_url`, `minimum_index_sequence`,
and `public_key_der_base64` (an Ed25519 public key in SubjectPublicKeyInfo DER).
The updater uses normal HTTPS certificate verification, one configured origin
and relative paths, with redirects and compressed metadata responses rejected.

`index.json` and its referenced release document each have a detached raw
64-byte signature in a sibling `.sig` file. Sign the exact file bytes.
The index schema `gh.n3w-t1-ota-release-index/1` carries `sequence`,
`expires_at_unix`, `release_id`, `release_path` and `release_sha256`. The
distribution schema `gh.n3w-t1-ota-ha-release-distribution/1` carries
`expires_at_unix`, `predecessor`, `target`, `minimum_updater_version`,
`required_updater_capabilities`, `ha_candidate`, `archive_path` and
`predecessor_runtime_image_ids`.
The predecessor and target use the existing Stack release schema. For this
HA-only contract, Manager, Broker and the runtime contract must have identical
signed declarations. The target HA Stack identity uses the archive SHA-256.
The embedded HA candidate retains the Manager approval-manifest schema and
binds the same Stack release ID, HA predecessor, target image and archive.

This command checks signed metadata and reports the exact identities it verified.
The `materialize-signed-candidate --trust-policy ABSOLUTE_PATH` command additionally
downloads to private staging, verifies the single HA load archive and binds the
observed three-service predecessor. It publishes the approved manifest after
retaining the accepted sequence and index digest. Production key provisioning
and release publication follow separate approvals.

For the controlled candidate, the root-owned recovery entry also exposes
`--issue-prepare-authority PRIVATE_REQUEST` and
`--issue-install-authority PRIVATE_REQUEST`. The two inputs are separate absolute
paths to host-owned mode-0600 files. Each input names the observed transaction
with `transaction_id_sha256` and supplies `expires_at_unix`. Preparation also
requires `usb_filesystem_uuid`, `target_source`, `max_predecessor_bytes` and
`usb_reserve_bytes`. Installation requires the approved `binding_sha256`,
one-use `authorization_id` and `space` budgets. The host revalidates the pinned
release and derives the launch identity. The issuer saves only the selected
private grant. The existing worker separately processes the durable request.
Keep candidate requests and grants out of the exported Manager directory.

### Manager and Broker product delivery

The existing host recovery timer discovers approved single-component updates
even on a host with no prior OTA journal. Configure the already trusted HTTPS
origin and Ed25519 key in the private updater state directory under
`signed-releases/trust.json`. The origin serves the S1-02 single-component
`index.json`, each indexed manifest and its detached signature, and the
archive at the manifest's relative path. The compatibility review envelope
is served at the manifest path with `.compatibility.json` appended. Its
canonical payload SHA-256 must match the signed manifest and local target.

The release approver provides a host-owned mode-0600
`signed-releases/<component>-product-approval.json` for each approved
Manager or Broker migration. Its schema is
`gh.n3w-t1-ota-product-release-approval/1`. It binds the exact
`manifest_sha256`, `expires_at_unix`, existing V2 `target` and `baseline`
documents. The host also needs its previously accepted combination in
`signed-releases/accepted-release.json`. Provision all authority inputs
through the trusted host administration channel. Release HTTPS responses
and Manager IPC cannot create or change these approvals. Ordinary HA users
select an available update and click **升级** once.

The timer independently checks the signed index and manifest, accepted and
observed predecessor, review evidence, archive bytes and storage capacity.
It promotes verified files from private staging before advertising an offer.
The user request carries only the component, offer ID and `UPGRADE` action.
The worker rechecks the approval, issues an expiring single-use grant bound
to the exact transaction and invokes the existing component engine. Later
timer runs resume an unaccepted matching Broker preparation or recover an
accepted transaction through the engine ledger. A committed ledger and
matching observed image identities update the accepted combination before
another product migration can be offered. Removing or expiring approval
before install admission prevents new installation and leaves existing
engine recovery in charge of any previously accepted transaction.

# InvestKitchen Synology reference deployment

This profile runs the InvestKitchen compatibility runtime continuously on a Synology NAS so
ChatGPT access does not depend on the development Mac being online.

The existing `/volume1/docker/trademind/...`, `TRADEMIND_*`, and
`trademind-runtime:*` names are retained as rollback-safe operational
compatibility identifiers. They are not the current product name.

## Runtime layout

```text
/volume1/docker/trademind/
  runtime-data/
    personal/       # migrated Portfolio + Knowledge bundle, read-only to MCP
    state/          # native write + approval + Portfolio checkpoint state
    backups/
  secrets/
    trademind-runtime-api-key
    toss-market-readonly.json
```

The InvestKitchen source repository contains no real personal data or secret values.

Portfolio authority remains an explicit deployment flag. The currently verified
production profile uses checkpoint authority; `personal-data` remains the rollback
mode:

```text
INVESTKITCHEN_PORTFOLIO_AUTHORITY=personal-data  # rollback
INVESTKITCHEN_PORTFOLIO_AUTHORITY=checkpoint     # current production authority
INVESTKITCHEN_CONNECTOR_WRITES=disabled          # MCP read-only surface
INVESTKITCHEN_CONNECTOR_WRITES=enabled           # bounded Knowledge/Portfolio write actions
INVESTKITCHEN_MARKET_PROVIDER=none               # market handler disabled
INVESTKITCHEN_MARKET_PROVIDER=toss-native-subprocess  # read-only quote/OHLCV
```

## First deployment

1. Copy this repository to the NAS or clone the private deployment repository.
2. Run `deploy/synology/bootstrap.sh` as the NAS deployment account. The script
   uses that account's numeric UID/GID by default and does not require `chown`
   unless it is executed as root.
3. Copy the verified personal-data bundle into
   `/volume1/docker/trademind/runtime-data/personal`.
4. Put the Tunnel runtime API key in
   `/volume1/docker/trademind/secrets/trademind-runtime-api-key` with mode `0600`.
5. For market reads, put the Toss read-only credential JSON at
   `/volume1/docker/trademind/secrets/toss-market-readonly.json` with only
   `client_id` and `client_secret`, mode `0600`, and set
   `INVESTKITCHEN_MARKET_PROVIDER=toss-native-subprocess`. The secret value is
   never placed in MCP arguments or environment variables.
6. Set `TRADEMIND_RUNTIME_UID` and `TRADEMIND_RUNTIME_GID` in the external deploy
   env to the NAS account that owns the runtime files. On the currently verified
   NAS account this is `1026:100`; do not assume `1000:1000` on every Synology.
7. Copy `deploy.env.example` outside Git and replace the Tunnel ID. Do not
   `source` the file before `sudo`; Synology sudo may drop exported variables.
   Use the wrapper, which passes the env file directly to Compose:

Production NAS deployment does not build images. Build and verify the exact
`linux/amd64` image on a trusted builder first:

```sh
./deploy/synology/build-image.sh
```

The script pins the source commit into the image label, verifies the image
platform and Tunnel runtime version, and writes an archive plus SHA-256 sidecar
under `dist/`. Transfer that exact archive to
`/volume1/docker/trademind/runtime-images/`, then install it:

```sh
sudo ./deploy/synology/install-image.sh /volume1/docker/trademind/runtime-images/trademind-runtime.tar
```

Only after the Mac Tunnel has been stopped, perform the actual cutover:

```sh
sudo ./deploy/synology/cutover.sh
```

For the one-time Portfolio authority migration, first update
`TRADEMIND_RUNTIME_IMAGE_REF` to the newly built exact image while leaving
`INVESTKITCHEN_PORTFOLIO_AUTHORITY=personal-data`. Then one root command performs
image installation, idempotent checkpoint seed/verification, a pre-cutover v2
backup, and the authority restart:

```sh
sudo ./deploy/synology/deploy-portfolio-authority.sh \
  /volume1/docker/trademind/runtime-images/trademind-runtime-<commit>.tar
```

The seed refuses divergent production shadow state, a changed personal snapshot,
or a native Transaction delta that appeared during cutover preparation. On a
runtime health failure the cutover restores the previous deploy env. After a
healthy cutover, this explicit command returns Portfolio reads to the unchanged
personal-data path without deleting the checkpoint journal:

```sh
sudo ./deploy/synology/portfolio-authority-rollback.sh
```

The Compose profile publishes no host port. The Tunnel client makes the outbound
connection to OpenAI and its health endpoint is used only inside the container.
The service uses `restart: unless-stopped`, so after a successful Container
Manager deployment it is intended to return automatically after a NAS reboot.

## Read-only market provider

The production market path is deliberately separate from the Portfolio and
Knowledge authority paths:

```text
ChatGPT / Codex
  → market.quote / market.ohlcv
  → scrubbed provider subprocess
  → Toss Securities Open API
```

The provider supports bounded current quotes plus OHLCV through Toss's unified
security-symbol namespace: Korean numeric symbols, Korean alphanumeric ETF
identifiers, U.S. tickers, and the supported Korean index symbols. Quote results
that include USD instruments also carry a synchronized USD/KRW exchange-rate
observation when available. It has no account, order, execution, or mutation
method. Provider or FX failures are returned as partial/unavailable capability
results rather than fabricated prices or silently mixed fallback data.

The Toss credential is mounted as a Compose secret for the ChatGPT Tunnel
runtime. The Codex host launcher reads the same private host secret file and only
passes its path to the provider subprocess. This is still a personal single-host
trust boundary, not OS-level secret isolation; the current container/host-user
boundaries must not be described as stronger than they are.

When `INVESTKITCHEN_CONNECTOR_WRITES=enabled`, the entrypoint derives the allowed
Portfolio scope from the private personal-data manifest, creates a private
server-side write principal/grant on tmpfs, and enables only the native Knowledge
and Portfolio observation preview/apply actions. It does not expose Decision,
Transaction, order, execution, or market-data writes. The control-plane key is
still never forwarded to the MCP child.

For ChatGPT plans that do not expose custom MCP write actions, use the host
fallback without Docker/root access:

```sh
/volume1/docker/trademind/advisory-write.sh knowledge-preview --input -
/volume1/docker/trademind/advisory-write.sh knowledge-apply --pending-id <id> --confirmation '<phrase>'
/volume1/docker/trademind/advisory-write.sh portfolio-preview --input -
/volume1/docker/trademind/advisory-write.sh portfolio-apply --pending-id <id> --confirmation '<phrase>'
```

The wrapper runs Synology Python 3.10 against a pinned InvestKitchen source tree
and the live state root. Pending previews are private, one-shot, and stale-checked.

## On-demand Core releases

The workstation CLI starts the existing Synology release workflow on demand.
After GitHub packages a successful Core run, the workstation calls the fixed NAS
poll command once. The NAS deployment controller still checks protected main,
the trusted actor, the package and image digests, Core preflight, and readiness.
It restores the retained version if cutover fails. Leave any existing scheduled
Core release poll disabled when using this mode.

### One-time NAS setup

1. Stage the reviewed `deploy/synology` release tools outside a writable
   checkout in a root-owned directory. Use physical paths with root-owned
   ancestors and Linux permissions. Use a root-controlled Python 3.10 or newer,
   Docker CLI and Compose installation. The installer checks the full symlink
   chain for the Docker CLI, sudo and the sudoers validator, then uses the
   checked executable paths. Keep the Core config, Compose env file, token
   and control directory private to root. Place a root-owned `0600` copy of
   the Compose env file outside writable shares if needed. Adopt the
   existing Core through the root deployment controller if it has no verified
   baseline. This initializes the private control files and deployment lock.
   On DSM, if the Core data root is under an ACL-managed share, set
   `core_data_owner_uid` in the private Core config to the numeric UID of the
   existing Core data owner. The installer checks physical data paths and limits
   writes to the approved owner, host administrators, root and the DSM
   Container Manager service. The share ancestors above the Core data root
   must be root-owned and allow writes only to these host authorities apart
   from the data owner. This setting keeps the existing ownership and DSM ACLs
   in place. Store the Compose env file and privileged control files separately
   from the data tree.
2. To allow ordinary NAS accounts to read a status snapshot directly, create a
   dedicated root-owned, traversable directory with mode `0755` and no group
   or other write access. Keep it separate from the release tools, secret,
   configuration, and control directories. Set the optional `status_file`
   in the existing Core JSON config to an unused absolute filename in that
   directory, for example `/volume1/investkitchen-status/core.json`. The
   controller creates and atomically updates the root-owned `0644` JSON.
   It contains source SHAs, a relative bundle identifier, run ID, timestamp,
   and fixed result codes. A status query initializes or refreshes the
   snapshot from the private state.
3. As the NAS administrator, install and verify the fixed commands for the
   intended non-root local SSH account. The active sudoers configuration must
   include `/etc/sudoers.d`. Substitute the actual canonical Python,
   release tools directory, and Core config paths.

   ```sh
   sudo sh /volume1/investkitchen-admin/release-tools/install-ondemand-wrappers.sh \
     core-operator /path/to/python3.10 \
     /volume1/investkitchen-admin/release-tools /volume1/investkitchen-admin/core.json

   sudo sh /volume1/investkitchen-admin/release-tools/install-ondemand-wrappers.sh \
     --verify core-operator /path/to/python3.10 \
     /volume1/investkitchen-admin/release-tools /volume1/investkitchen-admin/core.json
   ```

   The installer checks the sudoers rule with `visudo` and verifies that the
   operator can query status without a password. It uses `/usr/sbin/visudo`
   by default. On hosts with a separate sudoers validator, pass its absolute
   path to both commands with `--visudo /usr/local/sbin/ik-visudo`. Use an
   executable with a sudoers grammar compatible with the host `sudo`. Keep the
   validator and all its parent directories root-owned and protected from
   non-root writes. The installer uses the host `/usr/bin/sudo` for permission
   and argument checks.

   The two `NOPASSWD` commands
   are `/usr/local/sbin/ik-deploy-core-status` and
   `/usr/local/sbin/ik-deploy-core-poll`, each with zero arguments.
   Operational recovery, explicit run selection, and environment transitions
   remain root operator procedures.

### Workstation release commands

Authenticate `gh` as a release operator. Configure a private SSH alias for the
designated NAS account and verify its host key. Pass `--repo OWNER/REPO` and
`--nas SSH_ALIAS` before the subcommand, or set `IK_RELEASE_REPO` and
`IK_RELEASE_NAS`. With those variables set, run from the repository root.

```sh
python deploy/synology/ik_release.py tier docs/example.md
python deploy/synology/ik_release.py tier --pr 123
python deploy/synology/ik_release.py status
python deploy/synology/ik_release.py ship 123 --dry-run
python deploy/synology/ik_release.py ship 123
python deploy/synology/ik_release.py apply --run-id 456
```

- **Tier 1** allows a same-repository PR into protected `main` when all changed
  paths match the [allowlist](release_tier.py). `ship` waits for hosted PR CI
  and merges the verified PR head. It checks the merged range from the running
  NAS SHA, waits for main CI and packaging, and verifies the SHA and release run
  after one NAS poll.
- **Tier 2** covers unlisted paths, including deployment, CI, security, write
  approval, and persistence changes. Incomplete change listings also block
  autonomous release. Review and merge Tier 2 changes manually and dispatch the
  existing Core workflow as the approved operator with the reviewed
  `source_sha` and the observed `rollback_from`. Use `apply --run-id` only
  for a successful, approved workflow run. The NAS independently validates its
  authorization and artifact.
- The NAS selects the next eligible approved transition under its existing
  deployment lock. Keep one intended Core release staged at a time. If the
  poll selects another approved run, the CLI reports the observed state and
  exits. A pending cutover or recorded retry requires operator review. After
  a failed or interrupted command, check the PR, workflow and NAS status
  before taking another action.

The PR test workflow records the tier and its reasons in the job summary.
The [release skill](../../skills/investkitchen-release/SKILL.md) gives agents
the same release entry points and approval boundary.

## Gemini and Codex on-demand releases

The Synology release workflow's `clients` target packages the reviewed source
for the Gemini HTTP service and the Codex SSH launcher. The NAS applies the
specified GitHub Actions run ID once. The receiver database, Core containers,
and personal stores keep their separate deployment and data paths.

For one-time registration, use the existing root-controlled Python and install
the reviewed release tools in a root-controlled directory. Create a
root-owned Linux-mode runtime directory with mode `0755`, a `releases` child
with mode `0755`, and a `control` child with mode `0700` containing a
mode `0600` `deploy.lock`. Create a separate root-private configuration file
with the keys `core_config` (absolute path to the installed Core release JSON),
`operator` (the existing non-root Gemini and Codex account), and
`runtime_root` (the new runtime directory). Use root for this registration.

```sh
sh install-ondemand-wrappers.sh --clients --visudo "$VISUDO" \
  "$OPERATOR" "$PYTHON" "$RELEASE_TOOLS" "$CLIENTS_CONFIG"
```

The installer grants the chosen operator the argument-free clients status and
apply commands. Apply reads one numeric run ID from standard input and
verifies its workflow, actor, protected main history, artifact and rollback
baseline. Use `rollback_from=none` for the first managed clients release and
the status's current SHA for subsequent releases. Dispatch on protected main
and wait for the selected run to succeed.

```sh
python deploy/synology/ik_release.py status --target clients
python deploy/synology/ik_release.py apply --target clients --run-id "$RUN_ID"
```

The existing HTTP unit must run as the configured non-root operator with
`NoNewPrivileges=yes`. The operator must have read access to the existing Core
edition database without write access to the database or its directory. The
controller checks the scoped report and candidate evidence using both client
surfaces. It checks Gemini's approval route and repeats the read checks against
the live bindings. It retains the previous launchers and restores them if a
cutover check fails. If status reports a pending cutover after an interruption,
reissue the same run ID to restore the verified baseline before retrying.

## Core preopen edition reader

To enable the preopen tools on the private Core tunnel, set `INVESTKITCHEN_MARKET_EDITION_READ=enabled`,
`INVESTKITCHEN_MARKET_EDITION_STATE_HOST` to the receiver's existing database directory, and
`INVESTKITCHEN_MARKET_EDITION_GRANT_HOST_DIR` to a separate Core-readable directory containing `read-grant.json`.
Set the grant's `instance_id` to the Core instance, `scope_id` to the approved publication scope,
and `permissions` to `["market_edition.read"]`. Keep the grant on the NAS. Replace it atomically or
remove it to revoke the tools. Core mounts both directories read-only and the installer checks them
under the runtime UID before cutover. The existing receiver continues to own database writes and recovery.

For an adopted Core, use the verified controller from this release and select the approved Core
run explicitly with `deploy-release.py CONFIG poll --run-id RUN_ID --allow-core-edition-env`.
This allows only the three listed settings to be added. The controller checks that the retained
Compose configuration renders identically and that the candidate uses both intended read-only
bind mounts. The original environment stays with the retained release for rollback. If cutover
fails and the baseline is restored, use `retry --allow-core-edition-env` after addressing the failure.
Before releasing a different candidate after rollback, restore the operator environment to match
the running release. Regular deployments continue to require matching configured environments.

Intraday reads require a separate companion grant named by replacing `.json` on the existing read
grant with `.intraday.json`. Use the same `instance_id` and `scope_id`, with `permissions` set to
`["market_edition.intraday.read"]`. Core and Codex each look next to their own preopen grant. Removing
the companion withdraws intraday reads. Keep the original grant for preopen reads and rollback.

## Core strategy draft enablement

Verify the independent HTTP browser approval service before enabling strategy drafts in Core.
Store its approved account bindings outside Git in a private access file readable by the runtime
user. The services share the configured bindings and pending review directory. Core owns the
saved strategy draft store.

For an existing native HTTP service, retain its exact source, service unit and
drop-ins as the rollback baseline. Run the candidate's `--check-config` under
the service identity with the existing arguments, including any opaque-token
introspection and JSON-string input settings. Verify its existing approval and
Knowledge registration profiles alongside the separate draft review before
enabling the Core tools.

For an adopted Core, use `deploy-release.py CONFIG poll --run-id RUN_ID --allow-core-draft-env`
with the approved release. This permits adding the two strategy draft settings and verifies that
the retained Compose configuration still renders identically. Preflight the access file in the
candidate image as the runtime user. The retained release keeps its original environment for rollback.
A retry of this transition uses `retry --allow-core-draft-env`.

## Codex MCP client

Codex can use the same authoritative state without enabling writes in the
ChatGPT Tunnel container. `codex-mcp.sh` is a separate host-side stdio launcher
intended to be invoked over private SSH:

```sh
ssh -T -o BatchMode=yes -o ClearAllForwardings=yes \
  user@nas /volume1/docker/trademind/codex-mcp.sh
```

The launcher creates a short-lived server-owned Codex Principal/Grant with only
`knowledge.commit`, `portfolio.update`, and `operation.approve`, derives Portfolio
scope from the private manifest, requires the checkpoint journal, and reuses the
native Knowledge/write/checkpoint/approval stores. It does not need Docker or
sudo and does not change the running ChatGPT container.

InvestKitchen speaks modern MCP `2026-07-28`. Current Codex requires explicit
opt-in for modern stdio MCP:

```toml
[features]
mcp_2026_07_28 = true

[mcp_servers.investkitchen]
command = "ssh"
args = ["-T", "-o", "BatchMode=yes", "-o", "ClearAllForwardings=yes", "user@nas", "/volume1/docker/trademind/codex-mcp.sh"]
env = { CODEX_MCP_PROTOCOL_VERSION = "2026-07-28" }
default_tools_approval_mode = "writes"
```

Keep Codex write-tool approval enabled. The server confirmation phrase binds an
apply call to an exact preview but is not a substitute for the client's human
approval UI. The UI gate is not a server-verifiable human-attestation; the server
independently enforces preview binding, scope, freshness, expiry, and replay
checks. The current private SSH account is a trusted personal operator boundary;
use a dedicated forced-command SSH key for a hardened Codex-specific boundary.
See `docs/codex-client-usage.md` for the full operating contract.

For preopen edition reads, set `INVESTKITCHEN_CODEX_MARKET_EDITION_READ=enabled` and
`INVESTKITCHEN_CODEX_MARKET_EDITION_GRANT_HOST_FILE` in the private launcher configuration.
Use the existing `INVESTKITCHEN_MARKET_EDITION_STATE_HOST` receiver directory. The Codex grant uses
the same format as the Core read grant and identifies the instance in the Codex launcher manifest.
Give the SSH runtime user read access to the dedicated grant and receiver DB and check that its
receiver directory and DB permissions deny writes. Disable this opt-in to restore the previous Codex tool set.

When migrating an existing Codex SSH runtime that already supports monitor edits or
session materialization, opt in with `INVESTKITCHEN_CODEX_MONITOR_WRITES=enabled`
or `INVESTKITCHEN_CODEX_SESSION_MATERIALIZATION=enabled` respectively. Both still
require `INVESTKITCHEN_CONNECTOR_WRITES=enabled` and the existing approval checks.
Session materialization uses the existing `session-exchange` directory under the
configured state root. Keep these settings separate from the edition read grant.

DSM/Container Manager may bind-mount Compose secrets without applying requested
`uid`/`gid` metadata. Keep the host secret owned by the same numeric UID/GID used
for the runtime container and mode `0600`; the runtime user is configurable for
that reason.

## Important current security boundary

The current MCP transport is stdio, so the OpenAI Tunnel runtime and the
InvestKitchen Python MCP child share one container. The control-plane key is passed
to tunnel-client only as a secret-file reference and is not placed in the MCP
command or environment. However, this is not yet an OS-level secret isolation
boundary because both processes share the same container filesystem. Before
third-party Extensions are allowed, move Tunnel and MCP into separate containers
using an authenticated HTTP/Unix-socket MCP transport or another enforceable
sandbox boundary.

## Cutover rule

Only one active `tunnel-client` instance may use a Tunnel ID with a stdio MCP
binding. Stop the Mac runtime before starting the Synology runtime; do not use a
rolling overlap. After Synology is ready, verify a ChatGPT Tool call before
considering the Mac runtime retired.

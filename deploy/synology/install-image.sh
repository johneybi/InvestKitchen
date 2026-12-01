#!/bin/sh
set -eu

resolve_docker_bin() {
  if [ -n "${INVESTKITCHEN_DOCKER_BIN:-}" ]; then
    [ -x "$INVESTKITCHEN_DOCKER_BIN" ] || { echo "Configured Docker binary is not executable: $INVESTKITCHEN_DOCKER_BIN" >&2; exit 2; }
    printf '%s\n' "$INVESTKITCHEN_DOCKER_BIN"
    return
  fi
  for candidate in /usr/local/bin/docker /var/packages/ContainerManager/target/usr/bin/docker /usr/bin/docker; do
    if [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return
    fi
  done
  echo "Synology Docker CLI was not found in known locations." >&2
  exit 2
}

DOCKER_BIN=$(resolve_docker_bin)

ROOT=${TRADEMIND_SYNOLOGY_ROOT:-/volume1/docker/trademind}
ENV_FILE=${TRADEMIND_RUNTIME_ENV_FILE:-$ROOT/runtime-deploy.env}
REPO_ROOT=${TRADEMIND_RUNTIME_REPO_ROOT:-$ROOT/runtime-repo}
ARCHIVE=${1:-$ROOT/runtime-images/trademind-runtime.tar}
DOCKER_TIMEOUT=${INVESTKITCHEN_DOCKER_TIMEOUT_SECONDS:-120}
DOCKER_LOAD_TIMEOUT=${INVESTKITCHEN_DOCKER_LOAD_TIMEOUT_SECONDS:-300}

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this installer with sudo/root so it can access the Docker daemon." >&2
  exit 2
fi
if [ ! -r "$ENV_FILE" ]; then
  echo "TradeMind runtime deploy env is missing: $ENV_FILE" >&2
  exit 2
fi
if [ ! -r "$ARCHIVE" ]; then
  echo "TradeMind runtime image archive is missing: $ARCHIVE" >&2
  exit 2
fi
if [ ! -r "$ROOT/runtime-data/personal/personal-data-manifest.json" ]; then
  echo "TradeMind personal-data manifest is missing." >&2
  exit 2
fi

IMAGE_REF=$(sed -n 's/^TRADEMIND_RUNTIME_IMAGE_REF=//p' "$ENV_FILE" | tail -n 1)
RUNTIME_UID=$(sed -n 's/^TRADEMIND_RUNTIME_UID=//p' "$ENV_FILE" | tail -n 1)
RUNTIME_GID=$(sed -n 's/^TRADEMIND_RUNTIME_GID=//p' "$ENV_FILE" | tail -n 1)
PORTFOLIO_AUTHORITY=$(sed -n 's/^INVESTKITCHEN_PORTFOLIO_AUTHORITY=//p' "$ENV_FILE" | tail -n 1)
MARKET_PROVIDER=$(sed -n 's/^INVESTKITCHEN_MARKET_PROVIDER=//p' "$ENV_FILE" | tail -n 1)
MARKET_SECRET_HOST_FILE=$(sed -n 's/^INVESTKITCHEN_TOSS_MARKET_SECRET_HOST_FILE=//p' "$ENV_FILE" | tail -n 1)
RUNTIME_UID=${RUNTIME_UID:-1000}
RUNTIME_GID=${RUNTIME_GID:-1000}
PORTFOLIO_AUTHORITY=${PORTFOLIO_AUTHORITY:-personal-data}
MARKET_PROVIDER=${MARKET_PROVIDER:-none}
MARKET_SECRET_HOST_FILE=${MARKET_SECRET_HOST_FILE:-$ROOT/secrets/toss-market-readonly.json}
if [ -z "$IMAGE_REF" ]; then
  echo "TRADEMIND_RUNTIME_IMAGE_REF is missing from $ENV_FILE" >&2
  exit 2
fi

read_literal_setting() {
  value=$(sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1)
  case "$value" in
    \'*\') value=${value#\'}; value=${value%\'} ;;
    \"*\") value=${value#\"}; value=${value%\"} ;;
  esac
  printf '%s\n' "$value"
}

# The exchange survives image changes and must use its own existing directory.
SESSION_MODE=$(read_literal_setting INVESTKITCHEN_SESSION_MATERIALIZATION)
EXCHANGE=$(read_literal_setting INVESTKITCHEN_SESSION_EXCHANGE_HOST_ROOT)
if [ "$SESSION_MODE" = "enabled" ] || [ -n "$EXCHANGE" ]; then
  case "$EXCHANGE" in
    /*) ;;
    *) echo "Core session exchange requires a separate absolute host directory." >&2; exit 2 ;;
  esac
  EXCHANGE_REAL=$(CDPATH='' cd "$EXCHANGE" 2>/dev/null && pwd -P) || {
    echo "Core session exchange host directory does not exist." >&2
    exit 2
  }
  [ "$EXCHANGE_REAL" != "/" ] || {
    echo "Core session exchange must be a dedicated directory." >&2
    exit 2
  }
  for kind in PERSONAL_DATA STATE BACKUP; do
    STORE=$(read_literal_setting "TRADEMIND_${kind}_ROOT")
    if [ -z "$STORE" ]; then
      case "$kind" in
        PERSONAL_DATA) STORE="$ROOT/runtime-data/personal" ;;
        STATE) STORE="$ROOT/runtime-data/state" ;;
        BACKUP) STORE="$ROOT/runtime-data/backups" ;;
      esac
    fi
    STORE_REAL=$(CDPATH='' cd "$STORE" 2>/dev/null && pwd -P) || exit 2
    [ "$STORE_REAL" != "/" ] || exit 2
    case "$EXCHANGE_REAL/|$STORE_REAL/" in
      "$STORE_REAL/"*'|'*|*'|'"$EXCHANGE_REAL/"*)
        echo "Core session exchange overlaps a protected store." >&2
        exit 2
        ;;
    esac
  done
fi

edition_host_directory() {
  case "$1" in /*) ;; *) return 1 ;; esac
  resolved=$(CDPATH='' cd "$1" 2>/dev/null && pwd -P) || return 1
  [ "$resolved" != / ] || return 1
  printf '%s\n' "$resolved"
}

directories_overlap() {
  case "$1/" in "$2/"*) return 0 ;; esac
  case "$2/" in "$1/"*) return 0 ;; esac
  return 1
}

EDITION_MODE=$(read_literal_setting INVESTKITCHEN_MARKET_EDITION_READ)
case "${EDITION_MODE:-disabled}" in
  disabled) ;;
  enabled)
    EDITION_SOURCE=$(edition_host_directory "$(read_literal_setting INVESTKITCHEN_MARKET_EDITION_STATE_HOST)") &&
    EDITION_GRANTS=$(edition_host_directory "$(read_literal_setting INVESTKITCHEN_MARKET_EDITION_GRANT_HOST_DIR)") || {
      echo "Core market edition inputs require existing absolute directories." >&2; exit 2;
    }
    if directories_overlap "$EDITION_SOURCE" "$EDITION_GRANTS"; then
      echo "Core market edition data and grant directories must be separate." >&2; exit 2
    fi
    for kind in STATE BACKUP SESSION_EXCHANGE; do
      case "$kind" in
        STATE) STORE=$(read_literal_setting TRADEMIND_STATE_ROOT); STORE=${STORE:-$ROOT/runtime-data/state} ;;
        BACKUP) STORE=$(read_literal_setting TRADEMIND_BACKUP_ROOT); STORE=${STORE:-$ROOT/runtime-data/backups} ;;
        SESSION_EXCHANGE) STORE=$EXCHANGE; [ -n "$STORE" ] || continue ;;
      esac
      STORE_REAL=$(edition_host_directory "$STORE") || exit 2
      if directories_overlap "$EDITION_GRANTS" "$STORE_REAL"; then
        echo "Core market edition grant overlaps a writable Core mount." >&2; exit 2
      fi
      # The read-only child mount covers this one historical state location.
      if [ "$kind" = STATE ] && [ "$EDITION_SOURCE" = "$STORE_REAL/market-edition" ]; then
        continue
      fi
      if directories_overlap "$EDITION_SOURCE" "$STORE_REAL"; then
        echo "Core market edition data overlaps a writable Core mount." >&2; exit 2
      fi
    done
    ;;
  *) echo "Unsupported Core market edition read mode." >&2; exit 2 ;;
esac

# Load the exact prebuilt image; production Synology does not build it.
LOAD_OUT=$(mktemp /tmp/trademind-docker-load.XXXXXX)
PREFLIGHT_OUT=$(mktemp /tmp/trademind-mcp-preflight.XXXXXX)
trap 'rm -f "$LOAD_OUT" "$PREFLIGHT_OUT"' EXIT HUP INT TERM
if [ -n "${INVESTKITCHEN_PREFLIGHT_IMAGE_ID:-}" ]; then
  LOADED_ID=$(timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" image inspect --format '{{.Id}}' "$IMAGE_REF")
  [ "$LOADED_ID" = "$INVESTKITCHEN_PREFLIGHT_IMAGE_ID" ] || {
    echo "Loaded image ID does not match the verified release." >&2
    exit 2
  }
else
  timeout "${DOCKER_LOAD_TIMEOUT}s" "$DOCKER_BIN" load -i "$ARCHIVE" >"$LOAD_OUT"
fi
if ! timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" image inspect "$IMAGE_REF" >/dev/null 2>&1; then
  cat "$LOAD_OUT" >&2 || true
  echo "Loaded archive did not provide expected image: $IMAGE_REF" >&2
  exit 2
fi

PLATFORM=$(timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" image inspect --format '{{.Architecture}}/{{.Os}}' "$IMAGE_REF")
if [ "$PLATFORM" != "amd64/linux" ]; then
  echo "Unexpected image platform: $PLATFORM" >&2
  exit 2
fi

VERSION=$(timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" run --rm --entrypoint /usr/bin/tunnel-client-runtime "$IMAGE_REF" --version)
case "$VERSION" in
  0.0.14*) ;;
  *) echo "Unexpected tunnel-client-runtime version: $VERSION" >&2; exit 2 ;;
esac

MARKET_ARGS="--market-provider none"
MARKET_MOUNT_ARGS=""
case "$MARKET_PROVIDER" in
  none)
    ;;
  toss-native-subprocess)
    if [ ! -s "$MARKET_SECRET_HOST_FILE" ]; then
      echo "Toss market provider is enabled but its secret file is missing." >&2
      exit 2
    fi
    MARKET_ARGS="--market-provider toss-native-subprocess --market-secret-file /run/secrets/toss_market_readonly"
    MARKET_MOUNT_ARGS="-v $MARKET_SECRET_HOST_FILE:/run/secrets/toss_market_readonly:ro"
    ;;
  *)
    echo "Unsupported INVESTKITCHEN_MARKET_PROVIDER: $MARKET_PROVIDER" >&2
    exit 2
    ;;
esac

REVISION=$(timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$IMAGE_REF")
case "$IMAGE_REF" in
  *"$REVISION"*) ;;
  *)
    echo "Image revision label does not match image tag: $REVISION vs $IMAGE_REF" >&2
    exit 2
    ;;
esac

cd "$REPO_ROOT"
timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" compose --env-file "$ENV_FILE" -f deploy/synology/compose.yml config --quiet

if [ "$EDITION_MODE" = enabled ]; then
  CORE_INSTANCE=$(read_literal_setting INVESTKITCHEN_INSTANCE_ID)
  timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" run --rm --network none --read-only \
    --user "$RUNTIME_UID:$RUNTIME_GID" --entrypoint python3 \
    -v "$EDITION_SOURCE:/var/lib/trademind/state/market-edition:ro" \
    -v "$EDITION_GRANTS:/run/investkitchen/market-edition:ro" \
    "$IMAGE_REF" -c '
from pathlib import Path
import sys
from protocol.v1.runtime.market_edition_reader import MarketEditionAccess

access = MarketEditionAccess(Path("/run/investkitchen/market-edition/read-grant.json"),
                             Path("/var/lib/trademind/state/market-edition/editions.sqlite"),
                             sys.argv[1])
if not access.verify_deployment():
    raise SystemExit("Core market edition database or instance grant unavailable")
' "${CORE_INSTANCE:-investkitchen-personal-production}"
fi

DRAFT_MODE=$(read_literal_setting INVESTKITCHEN_STRATEGY_DRAFTS)
case "${DRAFT_MODE:-disabled}" in
  disabled) ;;
  enabled)
    DRAFT_FILE=$(read_literal_setting INVESTKITCHEN_STRATEGY_DRAFT_CONFIG_HOST_FILE)
    case "$DRAFT_FILE" in /*) ;; *) echo "Core draft access requires an absolute file path." >&2; exit 2 ;; esac
    if [ ! -s "$DRAFT_FILE" ]; then
      echo "Core draft access configuration is missing." >&2; exit 2
    fi
    timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" run --rm --network none --read-only \
      --user "$RUNTIME_UID:$RUNTIME_GID" --entrypoint python3 \
      -v "$DRAFT_FILE:/run/strategy-draft-access.json:ro" "$IMAGE_REF" \
      -m protocol.v1.deployment.strategy_draft_tunnel check-config \
      --config /run/strategy-draft-access.json --state-root /var/lib/trademind/state
    ;;
  *) echo "Unsupported Core strategy drafts mode." >&2; exit 2 ;;
esac

CHECKPOINT_ARGS=""
case "$PORTFOLIO_AUTHORITY" in
  personal-data)
    ;;
  checkpoint)
    if [ ! -s "$ROOT/runtime-data/state/portfolio-checkpoints/checkpoints.jsonl" ]; then
      echo "Portfolio checkpoint authority is enabled but no checkpoint journal exists." >&2
      exit 2
    fi
    CHECKPOINT_ARGS="--portfolio-checkpoint-root /var/lib/trademind/state/portfolio-checkpoints"
    ;;
  *)
    echo "Unsupported INVESTKITCHEN_PORTFOLIO_AUTHORITY: $PORTFOLIO_AUTHORITY" >&2
    exit 2
    ;;
esac

# Validate the exact image against the mounted native personal-data store without
# contacting OpenAI or reading the runtime API key.
timeout "${DOCKER_TIMEOUT}s" "$DOCKER_BIN" run --rm \
  --user "$RUNTIME_UID:$RUNTIME_GID" \
  --entrypoint python3 \
  -v "$ROOT/runtime-data/personal:/var/lib/trademind/personal:ro" \
  -v "$ROOT/runtime-data/state:/var/lib/trademind/state" \
  $MARKET_MOUNT_ARGS \
  "$IMAGE_REF" \
  /app/protocol/v1/deployment/secure_tunnel.py preflight \
  --runtime-root /app \
  --personal-data-root /var/lib/trademind/personal \
  --native-store-root /var/lib/trademind/state/native-write \
  --advisory-state-root /var/lib/trademind/state/advisory-state \
  --historical-decision-root /var/lib/trademind/state/historical-decisions \
  --historical-transaction-root /var/lib/trademind/state/historical-transactions \
  $CHECKPOINT_ARGS \
  --manifest /app/protocol/v1/fixtures/full-reference.instance.json \
  $MARKET_ARGS \
  >"$PREFLIGHT_OUT"

grep -Eq '"ok"[[:space:]]*:[[:space:]]*true' "$PREFLIGHT_OUT" || {
  cat "$PREFLIGHT_OUT" >&2
  echo "MCP preflight failed." >&2
  exit 2
}
for tool in get_capabilities get_portfolio_state get_open_items get_current_policy get_active_plans get_current_knowledge search_knowledge build_decision_context start_reflection get_decision_history get_transactions; do
  grep -q "\"$tool\"" "$PREFLIGHT_OUT" || {
    cat "$PREFLIGHT_OUT" >&2
    echo "MCP preflight missing tool: $tool" >&2
    exit 2
  }
done
if [ "$MARKET_PROVIDER" != "none" ]; then
  for tool in get_market_quote get_market_ohlcv; do
    grep -q "\"$tool\"" "$PREFLIGHT_OUT" || {
      cat "$PREFLIGHT_OUT" >&2
      echo "MCP preflight missing market tool: $tool" >&2
      exit 2
    }
  done
fi
echo "TradeMind image install preflight: PASS"

echo "image=$IMAGE_REF"
echo "platform=$PLATFORM"
echo "revision=$REVISION"
echo "tunnel_runtime=0.0.14"
echo "portfolio_authority=$PORTFOLIO_AUTHORITY"
echo "market_provider=$MARKET_PROVIDER"

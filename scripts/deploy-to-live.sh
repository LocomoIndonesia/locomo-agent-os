#!/usr/bin/env bash
# deploy-to-live.sh — Locomo Agent OS v12.5 Dev-to-Live Promotion Pipeline (Q2 + Q8)
#
# Modes:
#   ./scripts/deploy-to-live.sh --dry-run    (default: safe preview, zero side effects)
#   ./scripts/deploy-to-live.sh --execute    (performs backup, migrations, tagged swap, verify, auto-rollback)
#   Optional env:
#     LOCOMO_ROTATE_LIVE_KEY=1               (force generating a fresh LIVE COGNITIVE_API_KEY)
#     LOCOMO_VERSION_TAG=v12.5.0-<sha>       (override image tag)

set -euo pipefail

MODE="dry-run"
SKIP_BACKUP="${LOCOMO_SKIP_BACKUP:-0}"
for arg in "$@"; do
  case "$arg" in
    --dry-run) MODE="dry-run" ;;
    --execute) MODE="execute" ;;
    --skip-backup) SKIP_BACKUP="1" ;;
    *) echo "[ERROR] Unknown argument: $arg (use --dry-run, --execute, or --skip-backup)"; exit 2 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
DEV_SOURCE="${DEV_SOURCE:-${REPO_ROOT}/drivers/api}"
LIVE_ENV_FILE="${LIVE_ENV_FILE:-${HOME}/.locomo.agent/drivers/.env}"
LIVE_COMPOSE_FILE="${LIVE_COMPOSE_FILE:-${HOME}/.locomo.agent/drivers/docker-compose.yml}"
DB_CONTAINER="${DB_CONTAINER:-locomo-pgvector-db}"
DB_USER="${POSTGRES_USER:-locomo}"
DB_NAME="${POSTGRES_DB:-locomo_memory}"
LIVE_CONTAINER="${LIVE_CONTAINER:-locomo-gateway}"
DEV_GATEWAY="${DEV_GATEWAY:-http://127.0.0.1:8100}"
LIVE_GATEWAY="${LIVE_GATEWAY:-http://127.0.0.1:8000}"
IMAGE_REPO="${LOCOMO_IMAGE_REPO:-locomo-gateway}"
GIT_SHA="$(git -C "${REPO_ROOT}" rev-parse --short HEAD 2>/dev/null || echo 'nogit')"
VERSION_TAG="${LOCOMO_VERSION_TAG:-v12.5.0-${GIT_SHA}}"
NEW_IMAGE="${IMAGE_REPO}:${VERSION_TAG}"
ROLLBACK_IMAGE="${IMAGE_REPO}:rollback"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_BASE="${LOCOMO_BACKUP_DIR:-${HOME}/.locomo.agent/backups}"
BACKUP_DIR="${BACKUP_BASE}/${TIMESTAMP}"
ACTOR="${LOCOMO_DEPLOY_ACTOR:-$(whoami)}"
ROTATE_KEY="${LOCOMO_ROTATE_LIVE_KEY:-0}"

MIGRATIONS=(
  "migrate_p0_file_locks_scope.sql"
  "migrate_v12_6_identity_policy_kernel.sql"
  "migrate_v12_6_multi_workspace_hierarchy.sql"
  "migrate_v12_7_apache_age_graph.sql"
  "migrate_v12_8_skills_smart_brain.sql"
  "migrate_v12_9_cleanup_empty_legacy_tables.sql"
)

echo "========================================================"
echo " [DEPLOY] Locomo Agent OS Promotion Pipeline (Q2 + Q8)"
echo " [DEPLOY] Mode:           ${MODE}"
echo " [DEPLOY] Target Image:   ${NEW_IMAGE}"
echo " [DEPLOY] Rollback Image: ${ROLLBACK_IMAGE}"
echo " [DEPLOY] Live DB:        ${DB_CONTAINER}/${DB_NAME}"
echo " [DEPLOY] Backup Dir:     ${BACKUP_DIR}"
echo "========================================================"

if [ "${MODE}" = "dry-run" ]; then
  echo "[DRY-RUN] 1. Pre-flight check DEV ${DEV_GATEWAY}/health"
  curl -sf "${DEV_GATEWAY}/health" >/dev/null && echo "          -> DEV healthy" || echo "          -> [WARN] DEV unreachable"
  echo "[DRY-RUN] 2. Clean previous backups in ${BACKUP_BASE} (retention=1), then backup live DB (gzip) -> ${BACKUP_DIR}/live_db_${TIMESTAMP}.sql.gz"
  echo "[DRY-RUN] 3. Retag current LIVE image -> ${ROLLBACK_IMAGE}"
  echo "[DRY-RUN] 4. Build tagged image ${NEW_IMAGE} from ${DEV_SOURCE}"
  echo "[DRY-RUN] 5. Ensure LIVE COGNITIVE_API_KEY in ${LIVE_ENV_FILE} (chmod 0600, rotate=${ROTATE_KEY}, zero plaintext logged)"
  echo "[DRY-RUN] 6. Apply idempotent migrations: ${MIGRATIONS[*]}"
  echo "[DRY-RUN] 7. Recreate ${LIVE_CONTAINER} using ${NEW_IMAGE} (no repo bind-mount)"
  echo "[DRY-RUN] 8. Verify /health (200), /system/overview (401 w/o key, 200+audit_valid w/ key), AD-015 dim=1024"
  echo "[DRY-RUN] Complete. Re-run with --execute after explicit owner confirmation."
  exit 0
fi

# --- EXECUTE MODE ---
echo "[STEP 1] Pre-flight DEV health check..."
curl -sf "${DEV_GATEWAY}/health" >/dev/null || {
  echo "[ERROR] DEV gateway (${DEV_GATEWAY}) unhealthy. Aborting."
  exit 1
}

if [ "${SKIP_BACKUP}" = "1" ]; then
  echo "[STEP 2] Skipping DB backup (--skip-backup requested)."
else
  echo "[STEP 2] Cleaning previous backups in ${BACKUP_BASE} (retention=1) and creating compressed backup..."
  if [ -n "${BACKUP_BASE}" ] && [ "${BACKUP_BASE}" != "/" ] && [ -d "${BACKUP_BASE}" ]; then
    find "${BACKUP_BASE}" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
  fi
  mkdir -p "${BACKUP_DIR}"
  BACKUP_FILE="${BACKUP_DIR}/live_db_${TIMESTAMP}.sql.gz"
  docker exec "${DB_CONTAINER}" pg_dump -U "${DB_USER}" "${DB_NAME}" | gzip > "${BACKUP_FILE}"
  echo "[STEP 2] Saved ${BACKUP_FILE} ($(du -h "${BACKUP_FILE}" | cut -f1))"
fi

echo "[STEP 3] Tagging current LIVE image as ${ROLLBACK_IMAGE}..."
CURRENT_IMAGE="$(docker inspect "${LIVE_CONTAINER}" --format '{{.Config.Image}}' 2>/dev/null || true)"
if [ -n "${CURRENT_IMAGE}" ]; then
  docker tag "${CURRENT_IMAGE}" "${ROLLBACK_IMAGE}"
fi

echo "[STEP 4] Building tagged image ${NEW_IMAGE}..."
docker build -t "${NEW_IMAGE}" "${DEV_SOURCE}"

echo "[STEP 5] Ensuring LIVE COGNITIVE_API_KEY (Q2: strict, chmod 0600, never echoed)..."
python3 - <<PY
import os, secrets, pathlib
env_path = pathlib.Path("${LIVE_ENV_FILE}")
env_path.parent.mkdir(parents=True, exist_ok=True)
lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
rotate = "${ROTATE_KEY}" == "1"
has_nonempty = any(l.startswith("COGNITIVE_API_KEY=") and l.split("=", 1)[1].strip() for l in lines)
if rotate or not has_nonempty:
    new_key = "lcm_live_" + secrets.token_urlsafe(32)
    lines = [l for l in lines if not l.startswith("COGNITIVE_API_KEY=")]
    lines.append(f"COGNITIVE_API_KEY={new_key}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(env_path, 0o600)
    print("[STEP 5] Generated fresh LIVE COGNITIVE_API_KEY (stored in 0600 .env; not printed).")
else:
    print("[STEP 5] Existing non-empty COGNITIVE_API_KEY retained (use LOCOMO_ROTATE_LIVE_KEY=1 to rotate).")
PY

echo "[STEP 6] Applying idempotent expand-only migrations to ${DB_NAME}..."
for mig in "${MIGRATIONS[@]}"; do
  mig_path="${DEV_SOURCE}/${mig}"
  if [ -f "${mig_path}" ]; then
    echo "          -> ${mig}"
    docker exec -i "${DB_CONTAINER}" psql -v ON_ERROR_STOP=1 -U "${DB_USER}" -d "${DB_NAME}" < "${mig_path}"
  fi
done

echo "[STEP 7] Swapping ${LIVE_CONTAINER} to ${NEW_IMAGE}..."
export LOCOMO_GATEWAY_IMAGE="${NEW_IMAGE}"
if [ -f "${LIVE_COMPOSE_FILE}" ]; then
  docker compose -f "${LIVE_COMPOSE_FILE}" --env-file "${LIVE_ENV_FILE}" up -d --no-deps --force-recreate gateway
else
  echo "[ERROR] LIVE compose file not found: ${LIVE_COMPOSE_FILE}"
  exit 1
fi
for _i in $(seq 1 25); do
  if curl -sf "${LIVE_GATEWAY}/health" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

echo "[STEP 8] Verifying LIVE gateway (fail-closed 401 + authenticated /system/overview + AD-015)..."
LIVE_KEY="$(grep '^COGNITIVE_API_KEY=' "${LIVE_ENV_FILE}" | head -n1 | cut -d= -f2-)"
UNAUTH_CODE="$(curl -sS -o /dev/null -w '%{http_code}' "${LIVE_GATEWAY}/system/overview" || echo '000')"
OK=1
curl -sf "${LIVE_GATEWAY}/health" >/dev/null || OK=0
[ "${UNAUTH_CODE}" = "401" ] || { echo "[VERIFY] Expected 401 without key, got ${UNAUTH_CODE}"; OK=0; }
AUTH_CHECK="$(curl -sf -H "Authorization: Bearer ${LIVE_KEY}" "${LIVE_GATEWAY}/system/overview" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('audit',{}).get('valid'), d.get('kernel',{}).get('embedding_dim'))" 2>/dev/null || echo 'ERR')"
[ "${AUTH_CHECK}" = "True 1024" ] || { echo "[VERIFY] Expected 'True 1024', got '${AUTH_CHECK}'"; OK=0; }

if [ "${OK}" = "1" ]; then
  echo "[SUCCESS] LIVE ${LIVE_GATEWAY} promoted to ${NEW_IMAGE} (fail-closed 401 OK, audit_valid=True, dim=1024)."
  docker exec "${DB_CONTAINER}" psql -U "${DB_USER}" -d "${DB_NAME}" -c \
    "INSERT INTO deployment_history (from_env, to_env, version_tag, triggered_by, trigger_method, status, changes_summary, backup_path) \
     VALUES ('dev', 'live', '${VERSION_TAG}', '${ACTOR}', 'cli', 'SUCCESS', 'Q2+Q8 tagged image promotion', '${BACKUP_DIR}');" 2>/dev/null || true
else
  echo "[ROLLBACK] Verification failed! Restoring DB (if backed up) and ${ROLLBACK_IMAGE}..."
  if [ "${SKIP_BACKUP}" != "1" ] && [ -n "${BACKUP_FILE:-}" ] && [ -f "${BACKUP_FILE}" ]; then
    gunzip -c "${BACKUP_FILE}" | docker exec -i "${DB_CONTAINER}" psql -U "${DB_USER}" -d "${DB_NAME}" || true
  fi
  if docker image inspect "${ROLLBACK_IMAGE}" >/dev/null 2>&1; then
    export LOCOMO_GATEWAY_IMAGE="${ROLLBACK_IMAGE}"
    docker compose -f "${LIVE_COMPOSE_FILE}" --env-file "${LIVE_ENV_FILE}" up -d --no-deps --force-recreate gateway || true
  fi
  exit 1
fi

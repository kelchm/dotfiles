#!/bin/bash
set -euo pipefail

# Daily online compressed backup of high-churn live SQLite databases that are
# excluded from hourly Time Machine runs. Writes immutable daily `.sqlite.zst`
# archives into ~/Backups/sqlite-daily/ (which stays [Included] in Time Machine).

umask 077
export LC_ALL=C

log_info() {
  printf '[%s] %s\n' "$(date +%Y-%m-%dT%H:%M:%S)" "$*"
}

log_err() {
  printf '[%s] backup-sqlite-dbs: %s\n' "$(date +%Y-%m-%dT%H:%M:%S)" "$*" >&2
}

sqlite_uri() {
  local p="$1"
  p="${p//%/%25}"
  p="${p//\?/%3F}"
  p="${p//\#/%23}"
  printf 'file:%s?mode=rw' "$p"
}

home_dir="${HOME:-}"
if [ -z "$home_dir" ]; then
  log_err "HOME is unset."
  exit 1
fi
if [ -d "$home_dir" ]; then
  home_dir="$(cd "$home_dir" && pwd -P)"
fi

backup_dir="${SQLITE_BACKUP_DIR:-$home_dir/Backups/sqlite-daily}"
retention=7
timeout_ms=30000
today="${SQLITE_BACKUP_DATE:-$(date +%Y-%m-%d)}"

if ! [[ "$today" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  log_err "SQLITE_BACKUP_DATE must match YYYY-MM-DD (got '$today')."
  exit 1
fi

if ! command -v sqlite3 >/dev/null 2>&1; then
  log_err "sqlite3 not found on PATH."
  exit 1
fi
if ! command -v zstd >/dev/null 2>&1; then
  log_err "zstd not found on PATH (install with 'brew install zstd')."
  exit 1
fi

mkdir -p "$backup_dir"
chmod 0700 "$backup_dir"

# Acquire a single-instance lock so overlapping runs cannot collide or delete
# each other's staging directories, then sweep any stale `.tmp.*` dirs left
# behind if an earlier run was SIGKILL'd during launchd teardown or logout.
lock_dir="$backup_dir/.lock"
lock_acquired=0
tmp_dir=""

cleanup() {
  if [ -n "${tmp_dir:-}" ] && [ -d "$tmp_dir" ]; then
    rm -rf "$tmp_dir"
  fi
  if [ "${lock_acquired:-0}" -eq 1 ] && [ -d "${lock_dir:-}" ]; then
    rm -rf "$lock_dir"
  fi
}
trap cleanup EXIT
trap 'cleanup; exit 129' HUP
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM

is_live_backup_pid() {
  local pid="$1"
  if ! [[ "$pid" =~ ^[1-9][0-9]*$ ]]; then
    return 1
  fi
  if ! kill -0 "$pid" 2>/dev/null; then
    return 1
  fi
  if command -v ps >/dev/null 2>&1; then
    local cmd=""
    cmd="$(ps -o command= -p "$pid" 2>/dev/null || true)"
    if [ -n "$cmd" ]; then
      case "$cmd" in
        *backup-sqlite-dbs*) return 0 ;;
        *) return 1 ;;
      esac
    fi
  fi
  return 0
}

acquire_lock() {
  if mkdir "$lock_dir" 2>/dev/null; then
    printf '%s\n' "$$" > "$lock_dir/pid"
    lock_acquired=1
    return 0
  fi

  # Brief grace period if the lock holder just created $lock_dir and is writing pid.
  if [ ! -f "$lock_dir/pid" ]; then
    sleep 0.1
  fi
  local holder_pid=""
  if [ -f "$lock_dir/pid" ]; then
    holder_pid="$(cat "$lock_dir/pid" 2>/dev/null || true)"
  fi
  if is_live_backup_pid "$holder_pid"; then
    log_err "another backup-sqlite-dbs instance is already running (pid $holder_pid); aborting."
    return 1
  fi

  log_info "removing stale lock directory $lock_dir (pid '${holder_pid:-unknown}' not running)"
  rm -rf "$lock_dir"
  if mkdir "$lock_dir" 2>/dev/null; then
    printf '%s\n' "$$" > "$lock_dir/pid"
    lock_acquired=1
    return 0
  fi
  log_err "failed to acquire lock directory $lock_dir; another instance may have started."
  return 1
}

if ! acquire_lock; then
  exit 1
fi

shopt -s nullglob
stale_tmps=( "$backup_dir"/.tmp.* )
shopt -u nullglob
if [ "${#stale_tmps[@]}" -gt 0 ]; then
  log_info "cleaning up ${#stale_tmps[@]} stale staging dir(s) in $backup_dir"
  rm -rf "${stale_tmps[@]}"
fi

# Keep temporary uncompressed snapshots on the same filesystem as $backup_dir
# (so the final rename is atomic) while excluding the temp directory itself from
# Time Machine on a best-effort basis so concurrent backupd runs skip it without
# aborting the SQLite backup if tmutil fails.
tmp_dir="$(mktemp -d "$backup_dir/.tmp.XXXXXX")"

if command -v tmutil >/dev/null 2>&1; then
  if ! tmutil addexclusion "$tmp_dir" >/dev/null 2>&1; then
    log_err "warning: failed to exclude staging directory $tmp_dir from Time Machine; continuing anyway."
  fi
fi

prune_old_backups() {
  local name="$1"
  local excess i
  local rc=0
  local -a matches=()

  # Expand ISO-8601 dated archives in deterministic ascending order (oldest first).
  shopt -s nullglob
  matches=( "$backup_dir/${name}"-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].sqlite.zst )
  shopt -u nullglob

  if [ "${#matches[@]}" -gt "$retention" ]; then
    excess=$(( ${#matches[@]} - retention ))
    for ((i = 0; i < excess; i++)); do
      if ! rm -f "${matches[$i]}"; then
        log_err "$name: failed to prune old backup ${matches[$i]}"
        rc=1
      fi
    done
  fi
  return "$rc"
}

backup_db() {
  local name="$1"
  local rel_path="$2"
  local src="$home_dir/$rel_path"
  local src_uri
  local snap="$tmp_dir/snapshot.sqlite"
  local filename="${name}-${today}.sqlite.zst"
  local staged="$tmp_dir/$filename"
  local dest="$backup_dir/$filename"
  local qc_out=""

  if [ ! -f "$src" ]; then
    log_info "skip: $name ($src not found)"
    return 0
  fi

  if [ ! -s "$src" ]; then
    log_err "$name: source database $src is empty; refusing to replace or prune backups"
    return 1
  fi

  rm -f "$snap" "$snap-wal" "$snap-shm" "$staged"
  src_uri="$(sqlite_uri "$src")"

  # Use URI mode=rw (no O_CREAT so a disappearing source never creates an empty
  # DB, while still supporting closed WAL-mode DBs), -batch -init /dev/null to
  # ignore ~/.sqliterc quietly even under a TTY, and a pinned read transaction
  # (`BEGIN; SELECT ...`) so concurrent WAL writers cannot restart `.backup`
  # between 100-page steps and livelock multi-GB backups.
  if ! (cd "$tmp_dir" && sqlite3 -batch -init /dev/null -bail "$src_uri" \
    ".timeout $timeout_ms" \
    "BEGIN; SELECT count(*) FROM sqlite_master;" \
    ".backup 'snapshot.sqlite'" \
    "COMMIT;" </dev/null >/dev/null); then
    log_err "$name: sqlite3 backup failed for $src"
    return 1
  fi

  if [ ! -s "$snap" ]; then
    log_err "$name: sqlite3 produced an empty or missing snapshot for $src"
    return 1
  fi

  if ! qc_out="$(sqlite3 -batch -init /dev/null -bail "$snap" "PRAGMA quick_check;" </dev/null 2>&1)" || [ "$qc_out" != "ok" ]; then
    log_err "$name: snapshot failed PRAGMA quick_check ($qc_out)"
    return 1
  fi

  local table_count=""
  if ! table_count="$(sqlite3 -batch -init /dev/null -bail "$snap" "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*';" </dev/null 2>&1)" || ! [[ "$table_count" =~ ^[1-9][0-9]*$ ]]; then
    log_err "$name: snapshot contains no user tables (got '${table_count:-empty}'); refusing to publish"
    return 1
  fi
  rm -f "$snap-wal" "$snap-shm"

  if ! zstd -T0 -3 -f -q "$snap" -o "$staged"; then
    log_err "$name: zstd compression failed for $src"
    return 1
  fi

  # Free the uncompressed snapshot immediately before handling the next DB.
  rm -f "$snap" "$snap-wal" "$snap-shm"

  if ! chmod 0600 "$staged" || ! mv -f "$staged" "$dest"; then
    log_err "$name: failed to move archive into $dest"
    return 1
  fi

  if ! prune_old_backups "$name"; then
    log_err "$name: archive created at $dest, but retention pruning failed"
    return 1
  fi

  log_info "ok: $name -> $dest"
  return 0
}

# Format: "<archive-prefix>:<path-relative-to-HOME>"
dbs=(
  "t3-statev2:.t3/userdata/statev2.sqlite"
  "codex-thread-history-1:.codex/thread_history_1.sqlite"
  "opencode:.local/share/opencode/opencode.db"
)

failures=0
for entry in "${dbs[@]}"; do
  name="${entry%%:*}"
  rel="${entry#*:}"
  if ! backup_db "$name" "$rel"; then
    failures=$((failures + 1))
  fi
done

if [ "$failures" -gt 0 ]; then
  log_err "completed with $failures failed database backup(s)."
  exit 1
fi

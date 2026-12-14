#!/bin/bash
set -euo pipefail

# Daily online compressed backup of high-churn live SQLite databases that are
# excluded from hourly Time Machine runs. Writes immutable daily `.sqlite.zst`
# archives into ~/Backups/sqlite-daily/ (which stays [Included] in Time Machine).

umask 077

# LaunchAgents start with a minimal PATH; append standard Homebrew locations
# after caller PATH so tests/overrides still win while LaunchAgents find zstd.
extra_path="${SQLITE_BACKUP_EXTRA_PATH-/opt/homebrew/bin:/usr/local/bin}"
if [ -n "$extra_path" ]; then
  export PATH="${PATH:-/usr/bin:/bin:/usr/sbin:/sbin}:$extra_path"
fi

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

home_dir="${SQLITE_BACKUP_HOME:-$HOME}"
if [ -z "$home_dir" ]; then
  log_err "HOME is unset."
  exit 1
fi
if [ -d "$home_dir" ]; then
  home_dir="$(cd "$home_dir" && pwd -P)"
fi

backup_dir="${SQLITE_BACKUP_DIR:-$home_dir/Backups/sqlite-daily}"
retention="${SQLITE_BACKUP_RETENTION:-7}"
timeout_ms="${SQLITE_BACKUP_TIMEOUT_MS:-30000}"
today="${SQLITE_BACKUP_DATE:-$(date +%Y-%m-%d)}"

if ! [[ "$retention" =~ ^[1-9][0-9]*$ ]]; then
  log_err "SQLITE_BACKUP_RETENTION must be a positive integer (got '$retention')."
  exit 1
fi
if ! [[ "$timeout_ms" =~ ^[1-9][0-9]*$ ]]; then
  log_err "SQLITE_BACKUP_TIMEOUT_MS must be a positive integer (got '$timeout_ms')."
  exit 1
fi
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
    if [ -f "$lock_dir/pid" ] && [ "$(cat "$lock_dir/pid" 2>/dev/null || true)" = "$$" ]; then
      rm -rf "$lock_dir"
    fi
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

  # Atomically claim the stale lock via rename so two concurrent starters cannot
  # delete each other's newly acquired lock directory.
  local stale_dir="$backup_dir/.lock.stale.$$"
  if mv "$lock_dir" "$stale_dir" 2>/dev/null; then
    log_info "removing stale lock directory $lock_dir (pid '${holder_pid:-unknown}' not running)"
    rm -rf "$stale_dir"
  fi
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
# Time Machine so multi-GB uncompressed snapshots are never captured if backupd
# runs concurrently. Moving the final .zst out of $tmp_dir into $backup_dir
# leaves the archive [Included] in Time Machine.
tmp_dir="$(mktemp -d "$backup_dir/.tmp.XXXXXX")"

chmod 0700 "$tmp_dir"

require_tm_exclusion=0
if [ "$(uname -s)" = "Darwin" ] || [ "${SQLITE_BACKUP_REQUIRE_TM_EXCLUSION:-0}" = "1" ]; then
  require_tm_exclusion=1
fi

if [ "$require_tm_exclusion" -eq 1 ]; then
  if ! command -v tmutil >/dev/null 2>&1; then
    log_err "tmutil not found on PATH; refusing to stage uncompressed snapshots without Time Machine exclusion."
    exit 1
  fi
  if ! tmutil addexclusion "$tmp_dir" >/dev/null 2>&1; then
    log_err "failed to exclude staging directory $tmp_dir from Time Machine; aborting."
    exit 1
  fi
  tm_status="$(tmutil isexcluded "$tmp_dir" 2>/dev/null || true)"
  case "$tm_status" in
    "[Excluded]"*) ;;
    *)
      log_err "staging directory $tmp_dir is not confirmed [Excluded] by Time Machine (got '${tm_status:-empty}'); aborting."
      exit 1
      ;;
  esac
fi

prune_old_backups() {
  local name="$1"
  local excess i
  local rc=0
  local -a matches=()

  # Expand ISO-8601 dated archives in deterministic ascending order (oldest first).
  shopt -s nullglob
  local saved_lc_all="${LC_ALL-}"
  local had_lc_all="${LC_ALL+x}"
  export LC_ALL=C
  matches=( "$backup_dir/${name}"-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].sqlite.zst )
  if [ -n "$had_lc_all" ]; then
    export LC_ALL="$saved_lc_all"
  else
    unset LC_ALL
  fi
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

  if [ -d "$dest" ]; then
    log_err "$name: destination path $dest is a directory"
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
    rm -f "$snap" "$snap-wal" "$snap-shm" "$staged"
    log_err "$name: sqlite3 backup failed for $src"
    return 1
  fi

  if [ ! -s "$snap" ]; then
    rm -f "$snap" "$snap-wal" "$snap-shm" "$staged"
    log_err "$name: sqlite3 produced an empty or missing snapshot for $src"
    return 1
  fi

  if ! qc_out="$(sqlite3 -batch -init /dev/null -bail "$snap" "PRAGMA quick_check;" </dev/null 2>&1)" || [ "$qc_out" != "ok" ]; then
    rm -f "$snap" "$snap-wal" "$snap-shm" "$staged"
    log_err "$name: snapshot failed PRAGMA quick_check ($qc_out)"
    return 1
  fi

  local table_count=""
  if ! table_count="$(sqlite3 -batch -init /dev/null -bail "$snap" "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';" </dev/null 2>&1)" || ! [[ "$table_count" =~ ^[1-9][0-9]*$ ]]; then
    rm -f "$snap" "$snap-wal" "$snap-shm" "$staged"
    log_err "$name: snapshot contains no user tables (got '${table_count:-empty}'); refusing to publish"
    return 1
  fi
  rm -f "$snap-wal" "$snap-shm"

  if ! zstd -T0 -3 -f -q "$snap" -o "$staged"; then
    rm -f "$snap" "$snap-wal" "$snap-shm" "$staged"
    log_err "$name: zstd compression failed for $src"
    return 1
  fi

  # Free the uncompressed snapshot immediately before handling the next DB.
  rm -f "$snap" "$snap-wal" "$snap-shm"

  if ! chmod 0600 "$staged" || ! mv -f "$staged" "$dest"; then
    rm -f "$staged"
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

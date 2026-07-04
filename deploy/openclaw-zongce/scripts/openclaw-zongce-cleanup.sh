#!/usr/bin/env bash
set -euo pipefail
LOG_FILE="/var/log/openclaw-zongce-cleanup.log"
DRY_RUN="${DRY_RUN:-0}"
ROOT="/srv/openclaw-zongce/users"
MAX_USER_MB="${MAX_USER_MB:-500}"
log() { printf '[%s] %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*" | tee -a "$LOG_FILE"; }
delete_old_files() {
  local dir="$1" days="$2" label="$3"
  [ -d "$dir" ] || return 0
  log "scan ${label}: ${dir}, keep ${days} days"
  if [ "$DRY_RUN" = "1" ]; then
    find "$dir" -xdev -type f -mtime +"$days" -print | sed 's/^/[dry-run delete] /' | tee -a "$LOG_FILE" || true
  else
    find "$dir" -xdev -type f -mtime +"$days" -print -delete | sed 's/^/[deleted] /' | tee -a "$LOG_FILE" || true
  fi
  find "$dir" -xdev -depth -mindepth 1 -type d -empty -print ${DRY_RUN:+} >/dev/null 2>&1 || true
}
log "cleanup start (dry_run=${DRY_RUN})"
if [ -d "$ROOT" ]; then
  for user_dir in "$ROOT"/*; do
    [ -d "$user_dir" ] || continue
    delete_old_files "$user_dir/downloads" 7 "downloads"
    delete_old_files "$user_dir/work" 3 "work"
    delete_old_files "$user_dir/tmp" 3 "tmp"
    delete_old_files "$user_dir/output" 14 "output"
    used_mb="$(du -sm "$user_dir" 2>/dev/null | awk '{print $1}')"
    if [ "${used_mb:-0}" -gt "$MAX_USER_MB" ]; then
      log "quota warning: ${user_dir} uses ${used_mb}MB > ${MAX_USER_MB}MB"
    fi
  done
fi
if [ "$DRY_RUN" != "1" ]; then
  find "$ROOT" -xdev -depth -mindepth 1 -type d -empty -delete 2>/dev/null || true
fi
log "cleanup done"

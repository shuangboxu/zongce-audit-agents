#!/usr/bin/env bash
set -euo pipefail

# 只清理手工全量备份目录，避免影响现有用户材料和原有 cleanup 定时任务。

BACKUP_DIR="/srv/openclaw-zongce-backups/manual"

install -d -m 700 "${BACKUP_DIR}"
find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'openclaw-zongce-*.tar.zst' -mtime +7 -delete

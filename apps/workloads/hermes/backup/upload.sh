#!/bin/sh
set -eu
umask 077
backup_dir=${HERMES_BACKUP_STAGING:-/backup}
test -s "$backup_dir/hermes.tar.gz"
: "${HERMES_BACKUP_PASSWORD:?missing encryption password}"
# rclone crypt expects an obscured password. This is format conversion, not the
# encryption itself; plaintext and obscured passwords remain environment-only.
RCLONE_CONFIG_ENCRYPTED_PASSWORD=$(rclone obscure "$HERMES_BACKUP_PASSWORD")
export RCLONE_CONFIG_ENCRYPTED_PASSWORD
unset HERMES_BACKUP_PASSWORD
stamp=$(cat "$backup_dir/stamp")
case "$stamp" in
  ????-??-??T??-??-??Z) ;;
  *) exit 1 ;;
esac
rclone copyto "$backup_dir/hermes.tar.gz" "encrypted:snapshots/$stamp.tar.gz" --log-level ERROR
# A completed read-back verifies crypt authentication and the complete archive.
rclone cat "encrypted:snapshots/$stamp.tar.gz" --log-level ERROR | sha256sum > "$backup_dir/remote.sha256"
sha256sum "$backup_dir/hermes.tar.gz" > "$backup_dir/local.sha256"
test "$(cut -d ' ' -f 1 "$backup_dir/remote.sha256")" = "$(cut -d ' ' -f 1 "$backup_dir/local.sha256")"
# Prune only this extension's encrypted snapshot directory after verification.
rclone delete encrypted:snapshots --min-age 30d --max-depth 1 --log-level ERROR
printf 'Hermes encrypted backup uploaded and read-back verified; retention 30 days.\n'

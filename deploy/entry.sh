#!/bin/sh
set -eu
# Root is used only to assign the newly mounted volume; public processes run 10001.
for dir in /data /private /hr-data /backups; do
  mkdir -p "$dir"
  chown 10001:10001 "$dir"
  if [ -f "$dir/seed.ppbackup" ] && [ ! -L "$dir/seed.ppbackup" ]; then chown 10001:10001 "$dir/seed.ppbackup"; fi
done
exec gosu 10001:10001 "$@"

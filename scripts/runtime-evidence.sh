#!/usr/bin/env bash
set -euo pipefail

manifest=${1:?usage: runtime-evidence.sh <manifest.tsv>}
source_count=0
source_latest=0
artifact_hash=''
artifact_mtime=0
installed_hash=''

mtime_of() {
  local path=$1
  if stat -f %m "$path" >/dev/null 2>&1; then stat -f %m "$path"; else stat -c %Y "$path"; fi
}

while IFS=$'\t' read -r role path expected; do
  [ -n "$role" ] || continue
  case "$role" in
    source|artifact|installed) ;;
    *) printf 'FAIL role=%s\n' "$role"; exit 1 ;;
  esac
  if [ ! -f "$path" ]; then
    printf 'FAIL missing role=%s path=%s\n' "$role" "$path"
    exit 1
  fi
  read -r actual _ < <(shasum -a 256 "$path")
  if [ "$actual" != "$expected" ]; then
    printf 'FAIL hash role=%s path=%s expected=%s actual=%s\n' "$role" "$path" "$expected" "$actual"
    exit 1
  fi
  printf 'PASS role=%s path=%s sha256=%s\n' "$role" "$path" "$actual"
  mtime=$(mtime_of "$path")
  if [ "$role" = source ]; then
    source_count=$((source_count + 1))
    if [ "$mtime" -gt "$source_latest" ]; then source_latest=$mtime; fi
  fi
  if [ "$role" = artifact ]; then artifact_hash=$actual; artifact_mtime=$mtime; fi
  if [ "$role" = installed ]; then installed_hash=$actual; fi
done < "$manifest"

if [ "$source_count" -eq 0 ] || [ -z "$artifact_hash" ] || [ -z "$installed_hash" ]; then
  printf 'FAIL manifest requires source, artifact, and installed rows\n'
  exit 1
fi
if [ "$artifact_hash" != "$installed_hash" ]; then
  printf 'FAIL installed artifact differs from built artifact\n'
  exit 1
fi
if [ "$artifact_mtime" -lt "$source_latest" ]; then
  printf 'FAIL built artifact predates source: artifact_mtime=%s source_latest=%s\n' "$artifact_mtime" "$source_latest"
  exit 1
fi
printf 'PASS runtime evidence is bound to the current built and installed artifact\n'

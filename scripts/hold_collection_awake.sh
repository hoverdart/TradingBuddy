#!/bin/sh
# Hold a temporary macOS sleep assertion within an absolute delivery window.
set -eu

usage() {
    printf 'Usage: %s START_UNIX_SECONDS END_UNIX_SECONDS\n' "$0" >&2
    exit 64
}

[ "$#" -eq 2 ] || usage
for boundary in "$@"; do
    case "$boundary" in
        ''|0*|*[!0-9]*) usage ;;
    esac
done
start=$1
end=$2
[ "$start" -lt "$end" ] || usage

now=$(/bin/date +%s)
if [ "$now" -lt "$start" ] || [ "$now" -ge "$end" ]; then
    exit 0
fi

remaining=$((end - now))
printf 'Holding an AC-only sleep assertion for %s seconds through Unix time %s.\n' "$remaining" "$end"
exec /usr/bin/caffeinate -s -t "$remaining"

#!/bin/bash
# Runs a command for Hoverview with a time limit and a byte cap on its output,
# so the shell never buffers or parses more than the cap and never waits on a
# command that hangs. Used through BoundedRun.qml for every command and file
# read whose output the widget keeps.
#
#   bounded-run.sh --stdout|--stderr <max-bytes> <timeout-seconds> <command> [args...]
#
# --stdout passes on the command's standard output (its stderr is discarded);
# --stderr passes on its standard error (its stdout is discarded). stdin is
# /dev/null. At most max-bytes + 1 bytes are ever read from the command.
#
# Output is printed only when it is complete: the command ended on its own
# within the time limit and wrote at most max-bytes. Exit status:
#   the command's own status   it ended in time within the cap (output printed)
#   124                         timed out and was killed (nothing printed)
#   125                         wrote more than max-bytes (nothing printed)
#   2                           bad arguments (nothing printed)

exec 2>/dev/null
export LC_ALL=C
set -o pipefail

stream=$1
max=$2
secs=$3
shift 3 || exit 2
case $stream in --stdout | --stderr) ;; *) exit 2 ;; esac
[[ $max =~ ^[0-9]{1,9}$ && $secs =~ ^[0-9]{1,4}$ && $max -gt 0 && $secs -gt 0 && $# -gt 0 ]] || exit 2

# The command runs in its own process group under timeout, which kills the
# whole group (TERM, then KILL a second later). head stops reading one byte
# past the cap, so a command that keeps writing gets SIGPIPE.
if [[ $stream == --stdout ]]; then
  out=$(timeout -k 1 "$secs" "$@" </dev/null 2>/dev/null | head -c $((max + 1)); printf '\n%d' "$?")
else
  out=$(timeout -k 1 "$secs" "$@" </dev/null 2>&1 >/dev/null | head -c $((max + 1)); printf '\n%d' "$?")
fi

rc=${out##*$'\n'}
out=${out%$'\n'*}

# With LC_ALL=C, ${#out} counts bytes
((${#out} > max)) && exit 125
# timeout reports 124 when it sent TERM, and 137 when it had to KILL
[[ $rc == 124 || $rc == 137 ]] && exit 124
# timeout itself failed; keep 125 for "over the cap"
[[ $rc == 125 ]] && exit 126
printf '%s' "$out"
exit "$rc"

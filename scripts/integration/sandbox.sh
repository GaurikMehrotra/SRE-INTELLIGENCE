#!/bin/sh
# Usage: sandbox.sh <wall-clock-seconds> <command> [args...]
# Runs an upstream binary as nobody, without capabilities or inherited environment, with personal and
# session directories hidden and resource limits applied. SANDBOX_HIDE overrides the directories to hide
# (add any directory holding credentials or unrelated data on your machine). Network is restricted by iptables owner rules.
set -eu
secs=$1; shift
exec unshare --mount --propagation private sh -c '
  for d in ${SANDBOX_HIDE:-/home /root /run/secrets /var/run/secrets}; do
    [ -d "$d" ] && mount -t tmpfs -o ro,size=1k,mode=0555 none "$d"
  done
  exec "$@"' sandbox \
  timeout --kill-after=10 "$secs" \
  nice -n 10 \
  prlimit --as=6442450944 --nofile=8192 --nproc=4096 --core=0 -- \
  setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs --inh-caps=-all --bounding-set=-all -- \
  env -i PATH=/usr/bin:/bin HOME="${OBS_ROOT:-/tmp/sentinel-obs}/data/home" TMPDIR="${OBS_ROOT:-/tmp/sentinel-obs}/data/home" \
  "$@"

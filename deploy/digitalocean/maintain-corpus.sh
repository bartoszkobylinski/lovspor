#!/usr/bin/env bash
# maintain-corpus.sh — merge the small packs of the corpus clone (#1445).
#
# Run by lovspor-corpus-maintenance.service, in the clone, as the lovspor user. One
# script and not one ExecStart= per command, because systemd grants
# TimeoutStartSec= to each command anew: only so does it bound the whole run.
set -euo pipefail

# What a killed git left half-written; git's own prune uses the same names. A day
# old, so never the file of a git that is still running.
find .git/objects/pack -maxdepth 1 -type f -name 'tmp_*' -mmin +1440 -print -delete

# No git command in this clone starts the background housekeeping again, one typed
# by hand included: it can repack all 2.2 GB beside the server. Git 2.43 does so
# above 50 packs; newer versions (seen with 2.56.1) already at a handful.
git config maintenance.auto false
# Without that housekeeping nothing packs loose objects, so a small fetch keeps its pack too.
git config fetch.unpackLimit 1

# Git's incremental order: a pack merged by this run is deleted by the next one, so
# no reader loses a file it was about to open. No object is ever dropped.
git multi-pack-index write --no-progress
git multi-pack-index expire --no-progress
# Only packs below 256 MB are merged, and a run stops once it has that much, so its
# cost does not grow with the corpus. `repack --geometric` has no such limit: it
# counts objects, not bytes, and rewrote the largest pack when it was tried.
git -c pack.threads=1 -c pack.windowMemory=32m \
	multi-pack-index repack --no-progress --batch-size=256m

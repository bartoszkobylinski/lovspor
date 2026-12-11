#!/usr/bin/env bash
# publish-release.sh — drive `lovspor release` (ADR-0014 Decision 6, refining ADR-0013 Decision 8).
#
# The logic lives in the lovspor package (src/lovspor/release/), where every
# step, every crash case and every invariant is unit-tested. This wrapper only
# prepares the environment, takes the lock, and calls the commands in the one
# order the ADR fixes:
#
#   live     (root)     the reconciled live release: Caddy's running config (R),
#                       the adapted config on disk (D) and the marker (M) agree —
#                       an unreconciled host, or one whose admin socket cannot
#                       be reached, stops here
#   build    (lovspor)  probe, then the seven steps under .build-<random>/,
#                       renamed to <release_content_id>/ once finalized; prints
#                       the id (the live one when the release_key is unchanged)
#   commit   (root)     refuse a release that would break a URL the live
#                       release serves (URL continuity, #820), then stage the
#                       release's fragment, validate, commit it, reload Caddy,
#                       then write the marker; a no-op for the id already live
#   prune    (root)     only when reconciled; never R, D, M.active, M.previous or
#                       the last fully observed release, LAST_OBSERVED (#1262)
#
# Nothing here ever writes into a tree Caddy is serving, and no symlink exists.
#
# The first envelope on a box that has never published one is the same order
# with the new Caddyfile installed in the middle of it, and without `live`: the
# admin socket that command reads does not exist yet. `migrate` performs it
# (ADR-0014 Migration); its rollback and the retiring of the pre-envelope trees
# are separate operator runs, never phases of it.
#
#   publish-release.sh                       build HEAD of the corpus clone and switch
#   publish-release.sh --ref <sha>           build a specific corpus commit
#   publish-release.sh --allow-degraded [--ref <sha>]   the same without the probe
#                                            credential, and commit a build whose hosted
#                                            facts are unobserved — the owner's decision
#   publish-release.sh --rollback            the previous release, same transaction
#   publish-release.sh --reconcile [--complete|--abandon]
#   publish-release.sh --prune
#   publish-release.sh --migrate [--ref <sha>]   the FIRST envelope: build, then cut over
#   publish-release.sh --allow-degraded --migrate [--ref <sha>]   the same, degraded
#   publish-release.sh --migrate-rollback    back to the pre-envelope Caddyfile and TCP admin
#   publish-release.sh --retire [--yes]     list what retiring removes; --yes to do it
#
# A publication needs the probe credential and a fully observed release (#1262).
# Without the credential the build still succeeds but its hosted facts read
# `unobserved, probe_credential_missing`, found only after a ~40 min build. The
# unit delivers it through LoadCredential=; a run outside the unit is refused
# before anything is read or built unless CREDENTIALS_DIRECTORY names the
# credential's directory. After the build, `release observed` refuses the commit
# of a release with any hosted fact unobserved (an expired or rejected
# credential, an unreachable host). Both give way only to --allow-degraded, the
# owner's decision on the command line. --migrate, the first envelope, passes
# the same two gates.
#
# Exit 0 on a switch or on "already live"; non-zero leaves the live release
# exactly as it was (a reload failure puts the previous fragment back).
set -euo pipefail

# Out of the operator's working directory before anything runs lovspor: a root
# shell starts in /root (0700), where the build user's FastMCP settings stat
# ./.env and get EACCES, not "absent" — the build dies (#300).
cd /

# Root must not write bytecode into the lovspor user's venv: a root-owned
# __pycache__ makes the next deploy's `uv sync` fail to remove it (#667).
export PYTHONDONTWRITEBYTECODE=1

# The Caddyfile's site block is `{$LOVSPOR_DOMAIN} {`. Caddy the SERVICE gets
# that variable from its systemd drop-in; `caddy validate`/`caddy adapt` run by
# the release commands do not, the placeholder expands to nothing, the site
# block parses as a global options block, and validation fails. Read the same
# file Caddy does — but READ it, do not source it: it is a systemd
# EnvironmentFile, so its value is unquoted and may list several names
# comma-separated; a shell would run the second word as a command (seen
# 2026-09-08, when the value still carried the retired personal-domain alias).
# The last assignment wins and surrounding quotes — double or single, systemd
# strips both — go (issue #301). An indented assignment counts: systemd's parser
# skips whitespace before the key (`src/basic/env-file.c`, state PRE_KEY), so a
# line this refused to read is one Caddy's own unit honours.
host_names() {
	sed -n 's/^[[:space:]]*LOVSPOR_DOMAIN[[:space:]]*=//p' "$1" | tail -n 1 \
		| sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

if [ -z "${LOVSPOR_DOMAIN:-}" ] && [ -r /etc/default/caddy-lovspor ]; then
	LOVSPOR_DOMAIN="$(host_names /etc/default/caddy-lovspor)"
fi
: "${LOVSPOR_DOMAIN:?LOVSPOR_DOMAIN is unset and /etc/default/caddy-lovspor did not provide it}"
export LOVSPOR_DOMAIN

# The environment the commands read (each also has a matching option).
export LOVSPOR_RELEASES_ROOT="${LOVSPOR_RELEASES_ROOT:-/var/www/lovspor-releases}"
export LOVSPOR_CADDYFILE="${LOVSPOR_CADDYFILE:-/etc/caddy/Caddyfile}"
export LOVSPOR_RELEASE_FRAGMENT="${LOVSPOR_RELEASE_FRAGMENT:-/etc/caddy/lovspor-release.caddy}"
# Caddy's own spelling of its admin address. The Unix socket is v1's binding;
# TCP (`localhost:2019`) is allowed only for the migration window.
export LOVSPOR_CADDY_ADMIN="${LOVSPOR_CADDY_ADMIN:-unix//run/caddy/admin.sock}"

APP=/opt/lovspor/app
CORPUS=/opt/lovspor/.cache/lovverk
LOVSPOR="$APP/.venv/bin/lovspor"
BUILD_USER=lovspor
LOCK=/run/lock/lovspor-publish.lock
# Set only by --allow-degraded below, never taken from the caller's environment.
DEGRADED_AUTHORIZED=no

log() { printf '%s publish-release: %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

# One publish at a time on this box. The unit's After= holds a release behind a
# running corpus fetch; the lock keeps a manual run off the unit.
exec 9>"$LOCK"
flock -n 9 || die "another publish holds $LOCK"

# Root, the reconcile identity: it can open the admin socket, write the
# fragment and reload Caddy. The build user cannot, by design.
control() { "$LOVSPOR" release "$@"; }

build_as_build_user() {
	# The corpus clone is readable only by the build user, and the build must
	# not run as root. The probe credential arrives from systemd's
	# LoadCredential= as a root-only file; it is passed to the build user as
	# stdin, never as an argument, an environment variable or a file it owns.
	# `-` reads the open fd 0; `/dev/stdin` would re-open the root-only file by
	# path and be refused to the build user (issue #467).
	local ref="$1" live="$2" token="${CREDENTIALS_DIRECTORY:-}/site-probe"
	local -a args=(release build --corpus "$CORPUS" --ref "$ref" --live "$live" --releases "$LOVSPOR_RELEASES_ROOT")
	if [ -n "${CREDENTIALS_DIRECTORY:-}" ] && [ -r "$token" ]; then
		sudo -u "$BUILD_USER" "$LOVSPOR" "${args[@]}" --probe-token-file - <"$token"
	else
		sudo -u "$BUILD_USER" "$LOVSPOR" "${args[@]}" </dev/null
	fi
}

require_probe_credential() {
	local token="${CREDENTIALS_DIRECTORY:-}/site-probe"
	if [ -n "${CREDENTIALS_DIRECTORY:-}" ] && [ -r "$token" ] && [ -s "$token" ]; then
		return 0
	fi
	if [ "${DEGRADED_AUTHORIZED:-no}" = owner ]; then
		log "WARNING: no probe credential; --allow-degraded: hosted facts will read unobserved"
		return 0
	fi
	die "no probe credential at \${CREDENTIALS_DIRECTORY}/site-probe; refusing before the build." \
		"Run the unit (systemctl start lovspor-publish), or run this as" \
		"sudo env CREDENTIALS_DIRECTORY=/etc/lovspor/credentials $0 ...;" \
		"--allow-degraded only on the owner's decision"
}

require_observed() {
	# A credential that is present can still be expired or rejected, and a probe
	# can fail to reach the host: the build then succeeds with hosted facts
	# unobserved. Only the release's own site-facts.json says so.
	local status=0
	control observed "$1" || status=$?
	[ "$status" -eq 0 ] && return 0
	# Exit 1 is the command's "degraded"; anything else is a check that did not run.
	[ "$status" -eq 1 ] || die "release observed exited $status; release ${1:0:12} not committed"
	if [ "${DEGRADED_AUTHORIZED:-no}" = owner ]; then
		log "WARNING: release ${1:0:12} is degraded; --allow-degraded: committing it"
		return 0
	fi
	die "release ${1:0:12} is degraded (see above); not committed, the live release is unchanged." \
		"--allow-degraded only on the owner's decision"
}

publish() {
	local ref="${1:-HEAD}" live release_id
	require_probe_credential
	[ -x "$LOVSPOR" ] || die "$LOVSPOR not found; is the app deployed?"
	[ -d "$CORPUS/.git" ] || die "$CORPUS is not a git clone; run lovspor-fetch-corpus first"
	install -d -o "$BUILD_USER" -g "$BUILD_USER" -m 755 "$LOVSPOR_RELEASES_ROOT"

	live="$(control live)"
	log "live release: $live"
	release_id="$(build_as_build_user "$ref" "$live")"
	log "finalized release: $release_id"
	# The live id back means nothing new was built and the commit is a no-op:
	# nothing is published, so there is nothing to authorize.
	[ "$release_id" = "$live" ] || require_observed "$release_id"
	control commit "$release_id"
	control prune
	log "live: $(control live)"
}

migrate() {
	# The first envelope: no `control live`, because the admin socket it reads is
	# what this run creates — Caddy is still on TCP. `--live none` is the truth
	# the build needs (nothing to hard-link against), and the preflight of
	# `release migrate` checks the running configuration over TCP instead.
	local ref="$1" release_id
	require_probe_credential
	[ -x "$LOVSPOR" ] || die "$LOVSPOR not found; is the app deployed?"
	[ -d "$CORPUS/.git" ] || die "$CORPUS is not a git clone; run lovspor-fetch-corpus first"
	install -d -o "$BUILD_USER" -g "$BUILD_USER" -m 755 "$LOVSPOR_RELEASES_ROOT"

	release_id="$(build_as_build_user "$ref" none)"
	log "finalized release: $release_id"
	require_observed "$release_id"
	control migrate "$release_id"
}

case "${1:-}" in
	--rollback) control rollback && control prune ;;
	--reconcile) shift; control reconcile "$@" ;;
	--prune) control prune ;;
	--migrate)
		shift
		case "${1:-}" in
			"") migrate HEAD ;;
			--ref) [ -n "${2:-}" ] || die "--ref needs a commit"; migrate "$2" ;;
			*) die "usage: $0 --migrate [--ref <commit>]" ;;
		esac
		;;
	--migrate-rollback) control migrate --rollback ;;
	--retire) shift; control migrate --retire "$@" ;;
	--ref) [ -n "${2:-}" ] || die "--ref needs a commit"; publish "$2" ;;
	--allow-degraded)
		shift
		DEGRADED_AUTHORIZED=owner
		case "${1:-}" in
			"") publish ;;
			--ref) [ -n "${2:-}" ] || die "--ref needs a commit"; publish "$2" ;;
			--migrate)
				shift
				case "${1:-}" in
					"") migrate HEAD ;;
					--ref) [ -n "${2:-}" ] || die "--ref needs a commit"; migrate "$2" ;;
					*) die "usage: $0 --allow-degraded --migrate [--ref <commit>]" ;;
				esac
				;;
			*) die "usage: $0 --allow-degraded [--migrate] [--ref <commit>]" ;;
		esac
		;;
	"") publish ;;
	*) die "usage: $0 [--ref <commit> | --allow-degraded [--migrate] [--ref <commit>] | --rollback | --reconcile [--complete|--abandon] | --prune | --migrate [--ref <commit>] | --migrate-rollback | --retire [--yes]]" ;;
esac

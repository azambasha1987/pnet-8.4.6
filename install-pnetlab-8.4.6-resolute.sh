#!/bin/bash
# install-pnetlab-<release>-resolute.sh — offline PNetLab installer for Ubuntu 26.04.
# The bundle ships it under that name. A run that stopped part way can be run again.
#
#   Run on a FRESH Ubuntu 26.04 machine (no PNetLab installed yet):
#       sudo bash install-pnetlab-<release>-resolute.sh [--no-reboot]
#
#   On a host where PNetLab is already installed it refuses and names the update command
#   (pnetlab-update apply). --force-reinstall repairs such a host with this bundle instead: it
#   keeps the host's /etc/network/interfaces, hostname and root password.
#
#   Before anything changes, the bundle is checked: SHA256SUMS lists and matches every file, and
#   SHA256SUMS.sig is a signature by the release key whose fingerprint is pinned below. A
#   development bundle without a signature installs only with --unsigned-dev-bundle, except
#   with a build that pins no release key (the all-zero placeholder), which installs it as is.
#
# Internet is required for the Ubuntu apt mirrors and (optionally) the docker.com repo.
# Every PNetLab-specific artifact is installed from the local bundle.
#
# Bundle layout (must sit next to this script):
#   pnetlab-debs/
#       pnetlab-go_*.deb                    engine, web UI, guacd, dynamips, vpcs, QEMU wiring, schema
#       pnetlab-go-docker_*.deb             Docker daemon configuration
#       Packages, Packages.gz, Release      flat apt index for the two debs
#   deps/
#       libssl1.1_*.deb                     compatibility library for older node binaries
#       lib32gcc1_jammy-compat.deb          transitional package (Depends lib32gcc-s1)
#       qemu-compat-libs.tgz                shared libraries the optional legacy /opt/qemu-* builds load
#   guac/README.txt                         guacd ships in the pnetlab-go deb
#   oci-images.json                         digest-pinned container images, pulled on demand
#   SHA256SUMS, SHA256SUMS.sig              checksum list of every file and its signature
#   pnetlab-release-key.gpg                 the release key the signature is checked with
#
# Host setup done here on top of the debs:
#   - Ubuntu apt dependencies and the docker.com 'resolute' repository
#   - the distribution QEMU wired as /opt/qemu-<ver> -> /usr/bin (/opt/qemu -> qemu-<ver>)
#   - pnetlab-webd serves 443 (HTTPS) and 80 (redirect) through its socket unit; the Apache
#     front of an earlier release is stopped and disabled first (no PHP runtime)
#   - /etc/hosts FQDN entries so sudo does not wait on DNS on an offline host
#   - a check of the engine database the package creates (with the initial admin account)

set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export LC_ALL=C.UTF-8

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEBS_DIR="$SCRIPT_DIR/pnetlab-debs"
DEPS_DIR="$SCRIPT_DIR/deps"
# QEMU_DIR removed for v8 — modern QEMU is the distro's stock 10.2.1 (no custom build)
GUAC_DIR="$SCRIPT_DIR/guac"
WHEELS_DIR=/opt/pnet-webconsole/wheels # AI/MCP python wheels, shipped by the pnetlab-go package
LOG="/var/log/install-pnetlab-resolute.log"
HTML="/opt/unetlab/html"

# Primary fingerprint of the release key that signs the bundle (rendered from the channel
# configuration; the signature must name exactly this key).
# >>> channel bundle
readonly PNETLAB_RELEASE_KEY_FPR='0000000000000000000000000000000000000000'
# <<< channel
DO_REBOOT=1
UNSIGNED_DEV_BUNDLE=0
FORCE_REINSTALL=0
PRESERVE_HOST=0 # 1: repair run (--force-reinstall); keep the network, hostname and root password
# Install markers: started is written once the preflight passes, complete at the end. A host with
# only the boot-configuration marker (no started marker) was installed by an earlier installer.
INSTALL_STARTED_MARK=/var/lib/pnetlab/.install-started
INSTALL_COMPLETE_MARK=/var/lib/pnetlab/.install-complete
OVF_CONFIGURED_MARK=/opt/ovf/.configured
for arg in "$@"; do
    case $arg in
        --no-reboot) DO_REBOOT=0 ;;
        --unsigned-dev-bundle) UNSIGNED_DEV_BUNDLE=1 ;;
        --force-reinstall) FORCE_REINSTALL=1 ;;
        *)
            echo "ERROR: unknown argument: $arg" >&2
            exit 2
            ;;
    esac
done

# ── Helpers ───────────────────────────────────────────────────────────────────
log() {
    local resume=0
    if [ "${SCREEN:-0}" -eq 1 ]; then
        echo "[$(date '+%H:%M:%S')] $*" >> "$LOG"
        return 0
    fi
    if [ "${IS_TTY:-0}" -eq 1 ] && [ -n "${SPINNER_PID:-}" ]; then
        stop_spinner
        resume=1
    fi
    echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"
    if [ "$resume" -eq 1 ]; then
        start_spinner
    fi
}
IS_TTY=0
[ -t 1 ] && IS_TTY=1
TOTAL_STEPS=14
# Relative wall-clock weights for the real step bodies below.  Apt/package and
# image-loading steps dominate; quick file/configuration steps stay light.
STEP_WEIGHTS=(0 3 1 7 25 5 15 20 2 2 10 3 1 2 4)
TOTAL_WEIGHT=100
INSTALL_T0=$SECONDS
CUR_STEP=0
CUR_STEP_LABEL=
STEP_T0=$SECONDS
WARN_COUNT=0
# Private directory (0700) for this run's small files, made once the run is known to be root.
WORK_TMP=
SPINNER_FLAG=
GUAC_NEW= # the new key file until it is in place
SPINNER_PID=
BUILD_TMP=
# Interactive runs draw the full-screen progress view with the console renderer
# from the pnetlab package (read from the bundled deb before it is installed).
SCREEN=0
SCREEN_BIN=
# Last drawn terminal size ("rows cols"); a file, since the spinner redraws from a subshell.
SCREEN_SIZE_FILE=
INSTALL_EPOCH=$(date +%s)

format_elapsed() {
    local total=$1
    printf '%dm%02ds' "$((total / 60))" "$((total % 60))"
}

weighted_percent() {
    local current=$1 i done=0
    i=1
    while [ "$i" -lt "$current" ]; do
        done=$((done + STEP_WEIGHTS[$i]))
        i=$((i + 1))
    done
    printf '%d' "$((done * 100 / TOTAL_WEIGHT))"
}

render_screen() {
    local size cols last=
    [ -n "$SCREEN_BIN" ] || return 0
    # The terminal's own size: tput falls back to 80 when stdout is a pipe.
    size=$(stty size </dev/tty 2>/dev/null)
    cols=${size#* }
    case "$cols" in ''|*[!0-9]*) cols=80 ;; esac
    # A resize makes the terminal re-wrap the frame already on screen, which a
    # redraw from the home position cannot cover: clear the whole screen once.
    [ -z "$SCREEN_SIZE_FILE" ] || last=$(cat "$SCREEN_SIZE_FILE" 2>/dev/null)
    if [ -n "$SCREEN_SIZE_FILE" ] && [ "$size" != "$last" ]; then
        printf '%s' "$size" > "$SCREEN_SIZE_FILE"
        printf '\033[2J'
    fi
    printf '\033[H'
    sh "$SCREEN_BIN" install-screen --log "$LOG" --start "$INSTALL_EPOCH" \
        --cols "$cols" "$@" 2>/dev/null || true
}

setup_screen() {
    local deb
    [ "$IS_TTY" -eq 1 ] || return 0
    case "${TERM:-dumb}" in dumb) return 0 ;; esac
    deb=$(ls -1 "$DEBS_DIR"/pnetlab-go_*.deb 2>/dev/null | sort -V | tail -1) || deb=
    [ -n "$deb" ] || return 0
    SCREEN_BIN=$(mktemp /tmp/pnetlab-screen.XXXXXX) || { SCREEN_BIN=; return 0; }
    if dpkg-deb --fsys-tarfile "$deb" 2>/dev/null \
        | tar -xO ./opt/unetlab/scripts/pnetlab-banner > "$SCREEN_BIN" 2>/dev/null \
        && grep -q 'install-screen' "$SCREEN_BIN"; then
        SCREEN=1
        SCREEN_SIZE_FILE=$(mktemp /tmp/pnetlab-screen-size.XXXXXX) || SCREEN_SIZE_FILE=
        printf '\033[2J\033[H\033[?25l'
    else
        rm -f "$SCREEN_BIN"
        SCREEN_BIN=
    fi
}

end_screen() {
    [ "$SCREEN" -eq 1 ] || return 0
    SCREEN=0
    printf '\033[?25h\n\n'
}

spinner_loop() {
    local frames='|/-\\' frame=0 now step_elapsed total_elapsed
    if [ "$SCREEN" -eq 1 ]; then
        while [ -f "$SPINNER_FLAG" ]; do
            render_screen
            sleep 1
        done
        return 0
    fi
    while [ -f "$SPINNER_FLAG" ]; do
        now=$SECONDS
        step_elapsed=$((now - STEP_T0))
        total_elapsed=$((now - INSTALL_T0))
        printf '\r\033[2K  %s step %d/%d  %3d%% weighted  %s  (step %s; total %s)' \
            "${frames:frame:1}" "$CUR_STEP" "$TOTAL_STEPS" \
            "$(weighted_percent "$CUR_STEP")" "$CUR_STEP_LABEL" \
            "$(format_elapsed "$step_elapsed")" "$(format_elapsed "$total_elapsed")"
        frame=$(( (frame + 1) % 4 ))
        sleep 1
    done
}

stop_spinner() {
    [ -z "$SPINNER_FLAG" ] || rm -f "$SPINNER_FLAG"
    if [ -n "$SPINNER_PID" ]; then
        if [ "$SCREEN" -eq 1 ]; then
            # Let the loop finish its current frame and see the flag gone: a kill
            # would leave that frame's renderer drawing over the next one.
            wait "$SPINNER_PID" 2>/dev/null || true
        else
            kill "$SPINNER_PID" 2>/dev/null || true
            wait "$SPINNER_PID" 2>/dev/null || true
            printf '\r\033[2K'
        fi
        SPINNER_PID=
    fi
}

start_spinner() {
    [ "$IS_TTY" -eq 1 ] && [ -n "$SPINNER_FLAG" ] || return 0
    : > "$SPINNER_FLAG"
    spinner_loop &
    SPINNER_PID=$!
}

cleanup_progress() {
    local rc=${1:-0}
    stop_spinner
    if [ "$rc" -ne 0 ] && [ "$SCREEN" -eq 1 ]; then
        render_screen --rc "$rc"
        end_screen
        printf 'Installer failed (rc %d), see %s\n' "$rc" "$LOG" >&2
    fi
    end_screen
    [ -z "$WORK_TMP" ] || rm -rf "$WORK_TMP"
    [ -z "$GUAC_NEW" ] || rm -f "$GUAC_NEW"
    [ -z "$SCREEN_BIN" ] || rm -f "$SCREEN_BIN"
    [ -z "$SCREEN_SIZE_FILE" ] || rm -f "$SCREEN_SIZE_FILE"
    [ -z "$BUILD_TMP" ] || rm -rf "$BUILD_TMP"
}
# After the web-port hand-over, a failed run puts the earlier front back on 80/443.
trap 'rc=$?; ! declare -F web_front_restore >/dev/null || web_front_restore || true; cleanup_progress "$rc"; exit "$rc"' EXIT

step() {
    local number=$1 label=$2 percent elapsed
    stop_spinner
    CUR_STEP=$number
    CUR_STEP_LABEL=$label
    STEP_T0=$SECONDS
    log "[$number/$TOTAL_STEPS] $label"
    if [ "$SCREEN" -eq 1 ]; then
        start_spinner
    elif [ "$IS_TTY" -eq 1 ]; then
        percent=$(weighted_percent "$number")
        elapsed=$(format_elapsed "$((SECONDS - INSTALL_T0))")
        printf '\033[36m-- step %d/%d -- %s\033[0m  \033[90m(weighted %d%% complete; elapsed %s)\033[0m\n' \
            "$number" "$TOTAL_STEPS" "$label" "$percent" "$elapsed"
        start_spinner
    fi
}

warn() {
    local line resume=0
    WARN_COUNT=$((WARN_COUNT + 1))
    if [ "$IS_TTY" -eq 1 ] && [ -n "$SPINNER_PID" ]; then
        stop_spinner
        resume=1
    fi
    line="[$(date '+%H:%M:%S')] WARNING: $*"
    if [ "$SCREEN" -eq 1 ]; then
        printf '%s\n' "$line" >> "$LOG"
    elif [ "$IS_TTY" -eq 1 ]; then
        printf '%s\n' "$line" >> "$LOG"
        printf '\033[33m%s\033[0m\n' "$line" >&2
    else
        printf '%s\n' "$line" | tee -a "$LOG" >&2
    fi
    if [ "$resume" -eq 1 ]; then
        start_spinner
    fi
}
finish_progress() {
    local elapsed
    stop_spinner
    # A piped/headless install is a compatibility surface: keep its logfile
    # byte-shaped like today's output.  Interactive runs get the additive
    # summary in both the terminal and the same logfile.
    [ "$IS_TTY" -eq 1 ] || return 0
    if [ "$SCREEN" -eq 1 ]; then
        render_screen --complete
        end_screen
    fi
    elapsed=$(format_elapsed "$((SECONDS - INSTALL_T0))")
    log "=== Installer progress: 100% weighted complete; elapsed $elapsed; warnings $WARN_COUNT ==="
    log "Log: $LOG"
}
die() {
    local hint=''
    stop_spinner
    ! declare -F web_front_restore_commands >/dev/null || hint=$(web_front_restore_commands)
    if [ "$SCREEN" -eq 1 ]; then
        echo "[$(date '+%H:%M:%S')] ERROR: $*" >> "$LOG"
        [ -z "$hint" ] || echo "$hint" >> "$LOG"
        render_screen --rc 1
        end_screen
        echo "[$(date '+%H:%M:%S')] ERROR: $*" >&2
        [ -z "$hint" ] || echo "$hint" >&2
        exit 1
    fi
    echo "[$(date '+%H:%M:%S')] ERROR: $*" | tee -a "$LOG" >&2
    [ -z "$hint" ] || echo "$hint" | tee -a "$LOG" >&2
    exit 1
}
have() { command -v "$1" >/dev/null 2>&1; }

# ── Web ports 80/443 ──────────────────────────────────────────────────────────
# pnetlab-webd.socket holds TCP 443 (HTTPS) and 80 (redirect to HTTPS). The only other
# holder accepted is the Apache front of an earlier PNetLab release (its site config
# proxies to webd on 127.0.0.1:8024): web_front_handover stops and disables it before
# the package starts the socket. Any other service on 80 or 443 stops the install.
web_front_sites() { # the enabled site/conf directories of the earlier front
    printf '%s\n' /etc/apache2/sites-enabled /etc/apache2/conf-enabled
}

earlier_front_present() { # 0 when an earlier release's front proxies to webd
    local _dirs=()
    mapfile -t _dirs < <(web_front_sites)
    grep -RIqs -E '^[[:space:]]*[^#[:space:]].*127\.0\.0\.1:8024' "${_dirs[@]}"
}

web_port_holders() { # the process names listening on TCP 80 or 443, one per line
    ss -H -ltnp '( sport = :80 or sport = :443 )' 2>/dev/null \
        | grep -o '"[^"]*",pid=[0-9]*' | sort -u || true
}

web_ports_preflight() {
    local holder name pid foreign='' units=''
    for holder in $(web_port_holders); do
        name=${holder%%\",pid=*}; name=${name#\"}; pid=${holder##*pid=}
        case "$name" in
            pnetlab-webd) continue ;;
            systemd) [ "$pid" = 1 ] && systemctl is-active --quiet pnetlab-webd.socket && continue ;;
            apache2) earlier_front_present && continue ;;
        esac
        case " $foreign " in *" $name "*) ;; *) foreign="$foreign $name" ;; esac
    done
    [ -n "$foreign" ] || return 0
    case " $foreign " in
        *' systemd '*)
            # systemd itself holds the port for a socket unit: name the unit.
            units=$(systemctl list-sockets --no-legend 2>/dev/null | grep -E ':(80|443)\b' | tr -s ' ' | sed 's/^ //' | paste -sd ';' - || true)
            [ -z "$units" ] || foreign="$foreign (systemd socket units: $units)"
            ;;
    esac
    die "TCP port 80 or 443 is in use by:$foreign. PNetLab serves its web interface on both ports; stop and disable that service, then run the installer again"
}

web_front_certificates() { # every certificate file the earlier front's enabled config names
    local _dirs=()
    mapfile -t _dirs < <(web_front_sites)
    grep -RIhs -E '^[[:space:]]*SSLCertificateFile[[:space:]]' "${_dirs[@]}" \
        | awk '{print $2}' | tr -d '"' | sort -u || true
}

web_front_certificate_check() { # warn for each certificate webd will not serve in its place
    local cert subject issuer
    while IFS= read -r cert; do
        [ -n "$cert" ] || continue
        [ "$cert" != /etc/pnetlab/tls/pnetlab.crt ] || continue
        subject=''; issuer=''
        case "$cert" in
            /*) subject=$(openssl x509 -in "$cert" -noout -subject 2>/dev/null | sed 's/^subject=[[:space:]]*//' || true)
                issuer=$(openssl x509 -in "$cert" -noout -issuer 2>/dev/null | sed 's/^issuer=[[:space:]]*//' || true) ;;
        esac
        if [ -z "$subject" ]; then
            warn "could not read $cert, a certificate the earlier web front named; pnetlab-webd serves /etc/pnetlab/tls/pnetlab.crt (self-signed). If $cert was your own certificate, upload it and its key on the System page, HTTPS certificate card."
            continue
        fi
        # A self-signed certificate (subject = issuer) is replaced by webd's own pair.
        [ "$subject" != "$issuer" ] || continue
        warn "the earlier web front served the certificate $cert; pnetlab-webd serves /etc/pnetlab/tls/pnetlab.crt (self-signed). To keep serving $cert, upload it and its key on the System page, HTTPS certificate card."
    done <<WEB_FRONT_CERTS
$(web_front_certificates)
WEB_FRONT_CERTS
}

# Set by web_front_handover: 1 once it stopped apache2 / pnetlab-webd.service.
WEB_FRONT_APACHE_STOPPED=0
WEB_FRONT_WEBD_STOPPED=0

web_front_restore_commands() { # the manual way back to the earlier front, for an error message
    [ "$WEB_FRONT_APACHE_STOPPED" = 1 ] || [ "$WEB_FRONT_WEBD_STOPPED" = 1 ] || return 0
    printf 'If nothing answers on https:// after this, bring the earlier web front back with:'
    [ "$WEB_FRONT_APACHE_STOPPED" = 0 ] || printf ' systemctl enable apache2; systemctl start apache2;'
    [ "$WEB_FRONT_WEBD_STOPPED" = 0 ] || printf ' systemctl start pnetlab-webd.service;'
    printf '\n'
}

web_front_restore() { # at exit: put the earlier front back when webd's socket did not take 80/443
    [ "$WEB_FRONT_APACHE_STOPPED" = 1 ] || [ "$WEB_FRONT_WEBD_STOPPED" = 1 ] || return 0
    systemctl is-active --quiet pnetlab-webd.socket && return 0
    warn 'pnetlab-webd.socket is not active: restoring the earlier web front on 80/443'
    # apache2 first: it takes 80/443 back before webd (which may pull in its socket) starts.
    if [ "$WEB_FRONT_APACHE_STOPPED" = 1 ]; then
        systemctl enable apache2 >>"$LOG" 2>&1 || warn 'could not enable apache2'
        systemctl is-active --quiet apache2 || systemctl start apache2 >>"$LOG" 2>&1 || warn 'could not start apache2'
    fi
    if [ "$WEB_FRONT_WEBD_STOPPED" = 1 ] && ! systemctl is-active --quiet pnetlab-webd.service; then
        systemctl start pnetlab-webd.service >>"$LOG" 2>&1 || warn 'could not start pnetlab-webd.service'
    fi
    return 0
}

web_front_handover() {
    if earlier_front_present && { systemctl is-active --quiet apache2 || systemctl is-enabled --quiet apache2; }; then
        log 'handing ports 80/443 from the earlier Apache front to pnetlab-webd.socket'
        web_front_certificate_check
        WEB_FRONT_APACHE_STOPPED=1
        systemctl stop apache2 >>"$LOG" 2>&1 || die 'could not stop apache2'
        systemctl disable apache2 >>"$LOG" 2>&1 || die 'could not disable apache2'
    fi
    # An earlier release ran webd without its socket. systemd refuses to start the socket
    # while the service runs, so stop the service: the package starts the socket, then webd.
    if systemctl is-active --quiet pnetlab-webd.service && ! systemctl is-active --quiet pnetlab-webd.socket; then
        WEB_FRONT_WEBD_STOPPED=1
        systemctl stop pnetlab-webd.service >>"$LOG" 2>&1 || die 'could not stop pnetlab-webd for the socket hand-over'
    fi
}

webd_holds_web_ports() { # 0 when webd's socket is up and nothing else listens on 80 or 443
    local others
    systemctl is-active --quiet pnetlab-webd.socket || return 1
    grep -q . < <(ss -ltnH 'sport = :443') || return 1
    grep -q . < <(ss -ltnH 'sport = :80') || return 1
    others=$(web_port_holders | grep -v -e '^"pnetlab-webd",' -e '^"systemd",pid=1$' || true)
    [ -z "$others" ]
}

# verify_bundle: SHA256SUMS lists every file of the bundle exactly once and matches it, and
# SHA256SUMS.sig is a binary detached signature whose one VALIDSIG names the pinned release key
# as primary (an unsigned bundle passes only with --unsigned-dev-bundle, or when this build pins
# no release key: the all-zero placeholder). Prints one line.
verify_bundle() (
    sums="$SCRIPT_DIR/SHA256SUMS" sig="$SCRIPT_DIR/SHA256SUMS.sig"
    fail() { printf 'bundle check failed: %s\n' "$*"; exit 1; }
    [ -f "$sums" ] && [ ! -L "$sums" ] || fail "SHA256SUMS is missing from $SCRIPT_DIR"
    ! grep -Evq '^[0-9a-f]{64}  [^[:space:]/][^[:space:]]*$' "$sums" || fail "SHA256SUMS has a malformed line"
    ! grep -Eq '(^|/)[.][.]?(/|$)' < <(awk '{print $2}' "$sums") || fail "SHA256SUMS names a path outside the bundle"
    odd="$(cd "$SCRIPT_DIR" && find . -mindepth 1 -not -path './.git' -not -path './.git/*' -not -path './Azam' -not -path './Azam/*' ! -type f ! -type d -printf '%P\n' | head -n 1)"
    [ -z "$odd" ] || fail "$odd is not a regular file"
    listed="$(awk '{print $2}' "$sums")"
    actual="$(cd "$SCRIPT_DIR" && find . -type f -not -path './.git/*' -not -path './Azam/*' -printf '%P\n' | grep -vxF -e SHA256SUMS -e SHA256SUMS.sig -e .gitignore -e .gitattributes | LC_ALL=C sort)"
    [ "$listed" = "$actual" ] || fail "the files in $SCRIPT_DIR differ from SHA256SUMS (a file was added, removed or renamed): $(diff <(printf '%s\n' "$listed") <(printf '%s\n' "$actual") | grep '^[<>]' | head -n 3 | tr '\n' ' ')"
    (cd "$SCRIPT_DIR" && sha256sum --check --strict --quiet SHA256SUMS) >/dev/null 2>&1 || fail "a bundle file does not match its SHA256SUMS line"
    n="$(wc -l <"$sums")"
    if [ ! -e "$sig" ]; then
        if [ "$PNETLAB_RELEASE_KEY_FPR" = 0000000000000000000000000000000000000000 ]; then
            echo "WARNING: this build pins no release key; the bundle is not signed; SHA256SUMS matches $n files"
            exit 0
        fi
        [ "$UNSIGNED_DEV_BUNDLE" = 1 ] || fail "the bundle is not signed (SHA256SUMS.sig is missing); a development bundle installs only with --unsigned-dev-bundle"
        echo "WARNING: unsigned development bundle (--unsigned-dev-bundle); SHA256SUMS matches $n files"
        exit 0
    fi
    [ -f "$sig" ] && [ ! -L "$sig" ] || fail "SHA256SUMS.sig is not a regular file"
    ! grep -q -- '-----BEGIN' < <(head -c 64 "$sig") || fail "SHA256SUMS.sig is armored; a binary detached signature is required"
    command -v gpgv >/dev/null 2>&1 || fail "gpgv is required to check the bundle signature (apt-get install gpgv)"
    [ -f "$SCRIPT_DIR/pnetlab-release-key.gpg" ] || fail "pnetlab-release-key.gpg is missing from $SCRIPT_DIR"
    home="$(mktemp -d)"
    status="$(GNUPGHOME="$home" gpgv --status-fd 1 --keyring "$SCRIPT_DIR/pnetlab-release-key.gpg" "$sig" "$sums" 2>/dev/null)"; rc=$?
    rm -rf -- "$home"
    [ "$rc" -eq 0 ] || fail "SHA256SUMS.sig is not a valid signature by the release key"
    ! grep -Eq '^\[GNUPG:\] (BADSIG|ERRSIG|EXPKEYSIG|REVKEYSIG|TRUST_NEVER|PLAINTEXT)' <<< "$status" \
        || fail "SHA256SUMS.sig is bad, expired, revoked or carries its own content"
    grep -q '^\[GNUPG:\] GOODSIG ' <<< "$status" || fail "SHA256SUMS.sig has no good signature"
    valid="$(printf '%s\n' "$status" | awk '$1=="[GNUPG:]" && $2=="VALIDSIG"{print $NF}')"
    [ "$(printf '%s\n' "$valid" | awk NF | wc -l)" -eq 1 ] || fail "SHA256SUMS.sig must carry exactly one valid signature"
    [ "$valid" = "$PNETLAB_RELEASE_KEY_FPR" ] || fail "SHA256SUMS.sig is signed by ${valid:-no key}, not the release key $PNETLAB_RELEASE_KEY_FPR"
    echo "Bundle signature OK: SHA256SUMS ($n files) signed by the release key $PNETLAB_RELEASE_KEY_FPR"
)

# update_hint: how this host takes a newer release.
update_hint() {
    if [ "$PNETLAB_RELEASE_KEY_FPR" = 0000000000000000000000000000000000000000 ]; then
        echo "copy the patch file to this host and run, with the sha256 published with it: sudo pnetlab-update apply --unsigned=<sha256> <pnetlab-patch-<release>.tgz>"
    else
        echo "copy the signed patch file to this host and run: sudo pnetlab-update apply <pnetlab-patch-<release>.tgz>"
    fi
}

# installed_host_check: this installer sets up a fresh host. It prints why and returns 1 when
# it must not run here, returns 2 for a repair run (--force-reinstall on an installed host) and
# 0 for a fresh host or a first install that stopped part way.
installed_host_check() {
    local ver
    if grep -q ' installed$' < <(dpkg-query -W -f='${Status}' pnetlab-go-workstation 2>/dev/null); then
        echo "The PNetLab Workstation edition is installed on this host. This installer sets up a dedicated PNetLab host and does not run here; update the Workstation edition with its own installer."
        return 1
    fi
    local deb bundle st
    # Any package state other than absent or removed counts: a repair that stopped inside
    # dpkg -i leaves pnetlab-go half-configured, and the markers still mark an installed host.
    st="$(dpkg-query -W -f='${Status}' pnetlab-go 2>/dev/null || true)"
    case "$st" in ''|*' not-installed'|*' config-files') return 0 ;; esac
    if [ ! -e "$INSTALL_COMPLETE_MARK" ]; then
        [ -e "$OVF_CONFIGURED_MARK" ] && [ ! -e "$INSTALL_STARTED_MARK" ] || return 0
    fi
    ver="$(dpkg-query -W -f='${Version}' pnetlab-go 2>/dev/null || echo unknown)"
    if [ "$FORCE_REINSTALL" = 1 ]; then
        deb="$(ls -1 "$DEBS_DIR"/pnetlab-go_*.deb 2>/dev/null | sort -V | tail -n1 || true)"
        bundle="$( [ -z "$deb" ] || dpkg-deb -f "$deb" Version 2>/dev/null || true)"
        if [ -z "$bundle" ] || ! dpkg --compare-versions "$bundle" ge "$ver" 2>/dev/null; then
            echo "PNetLab $ver is installed and this bundle carries ${bundle:-no readable pnetlab-go package}: a repair does not downgrade. Repair with a bundle of release $ver or newer."
            return 1
        fi
        echo "PNetLab $ver is installed: reinstalling it from this bundle ($bundle, --force-reinstall). The network configuration, hostname and root password are kept."
        return 2
    fi
    echo "PNetLab $ver is already installed on this host. This installer is for fresh hosts: run again, it would reset the root password, the network configuration and the hostname.
To update: $(update_hint)
To repair this host with this bundle (keeps the network configuration, hostname and root password): sudo bash $(basename "$0") --force-reinstall"
    return 1
}

# ── Preflight ─────────────────────────────────────────────────────────────────
# The log of an earlier run stays as it is until this run is known to be root.
[ "$(id -u)" = "0" ] || { echo "ERROR: Must run as root (sudo bash $(basename "$0"))" >&2; exit 1; }
: > "$LOG"
WORK_TMP="$(mktemp -d /tmp/pnetlab-install.XXXXXX)" || { WORK_TMP=; die "cannot create a temporary directory"; }
SPINNER_FLAG="$WORK_TMP/spinner"
log "=== PNetLab Installer (26.04) ==="
log "Log: $LOG ; bundle: $SCRIPT_DIR"
grep -q '26.04' < <(lsb_release -r -s 2>/dev/null) || \
    die "Requires Ubuntu 26.04. Detected: $(lsb_release -r -s 2>/dev/null || echo unknown)"
[ -d "$DEBS_DIR" ]   || die "pnetlab-debs/ not found in $SCRIPT_DIR"
[ -d "$GUAC_DIR" ]   || die "guac/ not found in $SCRIPT_DIR"
host_rc=0
host_msg="$(installed_host_check)" || host_rc=$?
case "$host_rc" in
    0) [ "$FORCE_REINSTALL" = 0 ] || log "No completed PNetLab install found: --force-reinstall has nothing to keep; installing as on a fresh host." ;;
    2) PRESERVE_HOST=1; log "$host_msg" ;;
    *) die "$host_msg" ;;
esac
bundle_check_out="$(verify_bundle 2>&1)" || die "$bundle_check_out"
log "$bundle_check_out"
have ss || die "ss (iproute2) is required to check ports 80 and 443"
web_ports_preflight
# A fresh install marks its start once the preflight passes; a repair run leaves the markers as
# they are, so an interrupted repair is still recognised as an installed host.
if [ "$host_rc" = 0 ]; then
    mkdir -p "$(dirname "$INSTALL_STARTED_MARK")" && date -u +%Y-%m-%dT%H:%M:%SZ >"$INSTALL_STARTED_MARK" \
        || die "cannot write $INSTALL_STARTED_MARK"
fi
setup_screen

# ── [1/14] DPKG cleanup ───────────────────────────────────────────────────────
step 1 "Cleaning dpkg locks / configuring pending packages..."
rm -f /var/lib/dpkg/lock /var/lib/dpkg/lock-frontend /var/cache/apt/archives/lock 2>/dev/null || true
dpkg --configure -a >> "$LOG" 2>&1 || true

# ── [2/14] root password ──────────────────────────────────────────────────────
# Root SSH login and the service stop timeout are pnetlab-host-tune items (drop-ins), applied
# after the package install.
if [ "$PRESERVE_HOST" = 1 ]; then
    step 2 "Keeping the root password (repair run)..."
else
    step 2 "Setting the root password..."
    echo 'root:pnet' | chpasswd >> "$LOG" 2>&1 || warn "Could not set root password"
fi

# ── [3/14] APT update + remove conflicting docker ─────────────────────────────
step 3 "apt update; removing distro docker.io/containerd if present..."
# NOTE: no PHP runtime is installed: pnetlab-webd serves the engine.
apt-get purge -y docker.io containerd runc >> "$LOG" 2>&1 || true
apt-get update -q >> "$LOG" 2>&1 || warn "apt-get update failed (continuing with local/cached packages)"

# ── [4/14] Base apt dependencies ───────────────────────────────────────────
# Package names are the Ubuntu 26.04 ones (t64 transition, ffmpeg 6+ sonames,
# libnfs14, libwebsockets19). apt installs the set atomically, so one name without a
# candidate would abort all of it: such names are taken out first.
#   exact-name dep:   the main deb Depends on `libsdl1.2-compat` (transitional symlink pkg);
#                     `libsdl1.2debian` only Provides libsdl1.2-compat-shim, so the exact name
#                     must also be installed or the deb stays unconfigured.
# Older 32-bit IOL binaries need the ncurses5/tinfo5 set, which 26.04 no longer ships.
# busybox-static (which Provides busybox) satisfies the main deb's busybox dependency.
# lib32gcc1 has no 26.04 candidate -> satisfied by a small transitional package (step 5).
# Without these the main deb stays half-configured (hU) and poisons every apt run.
step 4 "Installing base apt dependencies (base libraries)..."
BASE_DEPS=(
    ifupdown unzip
    libncurses6 libncursesw6 libtinfo6 vim dos2unix
    bridge-utils build-essential debconf-utils dialog dmidecode
    genisoimage iptables mtools lib32gcc-s1 lib32z1
    libc6 libc6-i386 libelf1t64 libpcap0.8t64 libsdl1.2debian logrotate
    lsb-release lvm2 chrony rsync sshpass
    plymouth-label python3-pexpect python3-pip python3-websockets sqlite3 tcpdump telnet zip
    python3-httpx
    cgroup-tools
    net-tools
    libavcodec62 libavformat62 libavutil60 libswscale9
    libfreerdp-client3-3 libfreerdp-server3-3 libfreerdp-shadow-subsystem3-3
    libfreerdp-shadow3-3 libfreerdp3-3 libwinpr3-3 winpr-utils
    gir1.2-pango-1.0 libpango-1.0-0 libpangocairo-1.0-0 libpangoft2-1.0-0
    libpangoxft-1.0-0 pango1.0-tools pkg-config
    libssh2-1t64 libtelnet2 libvncclient1 libvncserver1 libwebsockets19t64
    libpulse0 libpulse-mainloop-glib0
    libvorbis0a libvorbisenc2 libvorbisfile3
    libwebp7 libwebpmux3 libwebpdemux2
    libcairo2 libcairo-gobject2 libcairo-script-interpreter2
    libjpeg62 libjpeg-turbo8 libpng16-16t64 libtool libuuid1 libossp-uuid16
    libaio1t64 libasound2t64 libbrlapi0.8 libcacard0 libepoxy0 libfdt1 libgbm1
    libgcc-s1 libglib2.0-0t64 libgnutls30t64 libibverbs1 libjpeg8
    libnettle8t64 libnuma1 libpixman-1-0 libpmem1 librdmacm1t64 libsasl2-2
    libseccomp2 libslirp0 libspice-server1 libusb-1.0-0
    libusbredirparser1t64 libvirglrenderer1 zlib1g qemu-system-common qemu-system-x86 qemu-utils ovmf swtpm swtpm-tools
    libcapstone5 libvdeplug2t64 libnfs14 udhcpd libxss1
    libsdl2-2.0-0 inotify-tools curl ca-certificates gnupg
    lsof busybox-static
)
# base_deps_absent NAME...: the names apt cannot install here, one per line. apt-cache shows no
# candidate for a virtual package as well, so each such name is tried in a simulation.
base_deps_absent() {
    local name has
    has="$(LC_ALL=C apt-cache policy "$@" 2>/dev/null | awk '
        /^[^ ]/ { name = $1; sub(/:$/, "", name) }
        $1 == "Candidate:" && $2 != "(none)" { print name }')" || true
    for name in "$@"; do
        grep -qxF -- "$name" <<<"$has" || apt-get -s install -y "$name" >/dev/null 2>>"$LOG" || printf '%s\n' "$name"
    done
}
# On an installed host the FreeRDP preference (pnetlab-freerdp.pref) allows the checked version and
# the Ubuntu security and updates pockets; where the archive has neither, that family has no
# candidate. An installed name without a candidate stays as it is; any other is missing and
# reported. Neither keeps the rest from installing.
mapfile -t absent < <(base_deps_absent "${BASE_DEPS[@]}")
deps=() kept=() missing=()
for name in "${BASE_DEPS[@]}"; do
    case " ${absent[*]} " in
        *" $name "*)
            if grep -qx installed < <(dpkg-query -W -f='${db:Status-Status}\n' "$name" 2>/dev/null); then
                kept+=("$name")
            else
                missing+=("$name")
            fi ;;
        *) deps+=("$name") ;;
    esac
done
[ "${#kept[@]}" -eq 0 ] || log "  Installed, no apt candidate, kept as they are: ${kept[*]}"
[ "${#missing[@]}" -eq 0 ] || warn "Base dependencies without an apt candidate, not installed: ${missing[*]}"
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    -o Dpkg::Options::="--force-confdef" \
    -o Dpkg::Options::="--force-confold" \
    "${deps[@]}" \
    >> "$LOG" 2>&1 || {
        warn "Base dependency install had errors — attempting apt-get -f install"
        DEBIAN_FRONTEND=noninteractive apt-get install -f -y >> "$LOG" 2>&1 || true
    }

# ── [5/14] Side-load compat debs (libssl1.1 + lib32gcc1 transitional dummy) ───
step 5 "Side-loading libssl1.1 + lib32gcc1 transitional dummy..."
if ls "$DEPS_DIR"/libssl1.1_*.deb >/dev/null 2>&1; then
    dpkg -i "$DEPS_DIR"/libssl1.1_*.deb >> "$LOG" 2>&1 || warn "libssl1.1 install warning"
else
    warn "deps/libssl1.1_*.deb missing — focal-linked bundled binaries may fail to load"
fi
# lib32gcc1 has no candidate on this release; the main pnetlab deb hard-Depends on it. The dummy
# (Depends: lib32gcc-s1, which provides the actual 32-bit libgcc) satisfies the name.
if ls "$DEPS_DIR"/lib32gcc1_*.deb >/dev/null 2>&1; then
    dpkg -i "$DEPS_DIR"/lib32gcc1_*.deb >> "$LOG" 2>&1 || warn "lib32gcc1 dummy install warning"
else
    warn "deps/lib32gcc1_*.deb missing — pnetlab main deb will not configure (lib32gcc1 dep)"
fi

# ── [6/14] Docker CE from docker.com (resolute) ───────────────────────────────
step 6 "Installing Docker CE (docker.com resolute repo)..."
if have docker && docker --version >/dev/null 2>&1; then
    log "  Docker already present ($(docker --version)) — skipping repo setup"
else
    install -m 0755 -d /etc/apt/keyrings
    if [ ! -f /etc/apt/keyrings/docker.gpg ]; then
        curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
            | gpg --dearmor -o /etc/apt/keyrings/docker.gpg 2>>"$LOG" || warn "docker gpg fetch failed"
        chmod a+r /etc/apt/keyrings/docker.gpg 2>/dev/null || true
    fi
    echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu resolute stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update -q >> "$LOG" 2>&1 || warn "docker repo apt update failed"
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin \
        >> "$LOG" 2>&1 || warn "docker-ce install failed — install manually later"
fi

# An earlier release's Apache front gives up 80/443 before the package starts webd's socket.
web_front_handover

# ── [7/14] Install PNetLab packages from local files ──────────────────────────
step 7 "Installing PNetLab packages from local files..."
BUILD_TMP="$(mktemp -d /tmp/pnet_install.XXXXXX)"

install_zip() {
    local zipfile="$1" label="$2" path="$DEBS_DIR/$1"
    [ -f "$path" ] || { warn "Missing $path — skipping $label"; return 0; }
    log "  Installing $label ($zipfile)..."
    cp "$path" "$BUILD_TMP/"
    ( cd "$BUILD_TMP" && unzip -o "$zipfile" >> "$LOG" 2>&1 ) || die "Failed to unzip $zipfile"
    local dir="${zipfile%.zip}"
    dpkg -i "$BUILD_TMP/$dir"/*.deb >> "$LOG" 2>&1 || warn "dpkg warnings installing $zipfile"
}
install_deb() {
    local glob="$1" label="$2" found
    found="$(ls -1 "$DEBS_DIR"/$glob 2>/dev/null | sort -V | tail -n1 || true)"
    [ -n "$found" ] || { warn "Missing $DEBS_DIR/$glob — skipping $label"; return 0; }
    log "  Installing $label ($(basename "$found"))..."
    dpkg -i "$found" >> "$LOG" 2>&1 || warn "dpkg warnings installing $found"
}

# Ubuntu 26.04 install media carry kernel 7.0.0-14, below the security floor. Bring the Ubuntu
# kernel metapackage to the newest kernel the archive offers; GRUB boots the newest installed
# kernel by default, and later Ubuntu kernel updates follow it.
KERNEL_SECURITY_FLOOR=7.0.0-38
ensure_floor_kernel() {
    local newest
    if DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends linux-generic >>"$LOG" 2>&1; then
        log "Kernel: linux-generic installed at the newest archive version"
    else
        warn "could not install linux-generic (see $LOG)"
    fi
    newest=$(ls /boot/vmlinuz-*-generic 2>/dev/null | sed 's#^/boot/vmlinuz-##; s#-generic$##' | sort -V | tail -n1)
    if [ -n "$newest" ] && [ "$(printf '%s\n%s\n' "$KERNEL_SECURITY_FLOOR" "$newest" | sort -V | head -n1)" = "$KERNEL_SECURITY_FLOOR" ]; then
        log "Kernel: the next boot uses $newest-generic (the newest installed)"
    else
        warn "no kernel at the security floor $KERNEL_SECURITY_FLOOR is installed; 'pnetlab-update status' reports this"
    fi
}

install_pkgs() {
    # apt path: install from the bundle's flat repo. apt resolves Depends and
    # versions; --reinstall keeps the legacy `dpkg -i` re-run semantics on an
    # idempotent re-install; --allow-downgrades lets a bundle roll a box back.
    apt-get install -y --reinstall --allow-downgrades \
        -o DPkg::Lock::Timeout=120 \
        -o Dpkg::Options::=--force-confold "$@" >> "$LOG" 2>&1 \
        || warn "apt install warnings: $*"
}

# NO custom kernel. Ubuntu 26.04 ships stock Linux 7.0, which already
# carries the modern in-tree KSM (advisor/smart_scan/prctl) the 6.12 build existed
# to provide. KSM tuning ships as userspace (pnetlab-ksm.service) in the engine deb.
# (Was: install_zip "pnetlab_kernel.zip" "KSM kernel 6.12.92-pnetlab-ksm-1".)

# Docker enable/start and daemon.json are owned by pnetlab-go-docker. Capture images
# are provisioned in the docker section below.
#
# The debs carry the whole engine tree (web UI, overlay, scripts, units); nothing is
# copied into /opt/unetlab from the bundle at install time.
if [ -f "$DEBS_DIR/Packages.gz" ]; then
    # ── apt path: the bundle ships a flat repo index (gen-apt-index.sh) ──
    # Same stage order as the legacy dpkg path: payload debs -> qemu -> core.
    log "  Bundle repo index found — installing via apt"
    APT_BUNDLE_LIST=/etc/apt/sources.list.d/pnetlab-bundle.list
    # apt reads repo indexes as the unprivileged _apt user, which cannot enter /root
    # (where the bundle is usually unpacked): serve the repo from a world-readable
    # copy (hard links when on the same filesystem), removed again below. If the copy
    # fails, apt reads the bundle dir itself (it then fetches as root, with a notice).
    APT_BUNDLE_REPO=/var/cache/pnetlab-bundle-repo
    APT_BUNDLE_SRC="$APT_BUNDLE_REPO"
    rm -rf "$APT_BUNDLE_REPO"
    install -d -m 0755 "$APT_BUNDLE_REPO"
    if ! cp -al "$DEBS_DIR"/. "$APT_BUNDLE_REPO"/ 2>/dev/null; then
        rm -rf "$APT_BUNDLE_REPO"; install -d -m 0755 "$APT_BUNDLE_REPO"
        if ! cp -a "$DEBS_DIR"/. "$APT_BUNDLE_REPO"/ >> "$LOG" 2>&1; then
            warn "cannot stage the bundle repo in $APT_BUNDLE_REPO; apt reads $DEBS_DIR directly"
            APT_BUNDLE_SRC="$DEBS_DIR"
        fi
    fi
    chmod -R a+rX "$APT_BUNDLE_REPO"
    log "  bundle repo: file:$APT_BUNDLE_SRC"
    echo "deb [trusted=yes] file:$APT_BUNDLE_SRC ./" > "$APT_BUNDLE_LIST"
    apt-get update >> "$LOG" 2>&1 || warn "apt update (bundle repo) warnings"
    # A previous run's apt-mark holds (set below) would make apt refuse the
    # upgrade on an idempotent re-run — lift them for the install, re-held after.
    # pnetlab-webconsole is RETIRED (item E, foldin @ 6.8.31) — the pnetlab deb
    # Provides/Replaces/Conflicts it, so it is no longer listed here; an
    # existing box with the old package still installed gets it removed by
    # apt when pnetlab is upgraded (Replaces+Conflicts), no explicit unhold needed.
    # pnetlab-store is RETIRED (item C6, store decommission) — it is no longer
    # built/bundled, so it is dropped from this list too.
    apt-mark unhold pnetlab-go pnetlab-go-docker >> "$LOG" 2>&1 || true
    install_pkgs pnetlab-go-docker
    # Step [8] points /opt/qemu at the stock-qemu compat tree on fresh installs; re-assert
    # it here so an idempotent RE-run keeps that default while the main package is
    # installed (ovfstartup also guards at boot). Glob the newest /opt/qemu-1X.* tree.
    # `|| true`: at this point (step 7) the stock-qemu compat tree does not exist
    # yet (step 8 builds it), so the glob matches nothing and `ls` exits non-zero.
    # Under `set -euo pipefail` an unguarded failing command substitution aborts
    # the whole installer right before the main pnetlab package — guard it.
    _modern=$(ls -d /opt/qemu-1[0-9].* 2>/dev/null | sort -V | tail -1 || true)
    { [ -n "$_modern" ] && ln -sfn "$(basename "$_modern")" /opt/qemu; } || true
    install_pkgs pnetlab-go
    # pnetlab-webconsole is RETIRED (item E, foldin @ 6.8.31) — its payload
    # (frontend + backend bridges + units) ships inside the pnetlab deb now;
    # the deb's Provides/Replaces/Conflicts pnetlab-webconsole handles removal
    # of any leftover old package on upgrade.
    # pnetlab-store is RETIRED (item C6, store decommission) — the Laravel
    # store is gone; the engine-native /login/ replaces it. Nothing to install.
    ensure_floor_kernel
    # The bundle dir rarely survives on the installed box — drop the source so a
    # later `apt-get update` never errors on a vanished file: repo.
    rm -f "$APT_BUNDLE_LIST"
    rm -rf "$APT_BUNDLE_REPO"
    apt-get update >> "$LOG" 2>&1 || true
else
    # ── legacy path: ordered dpkg -i (bundle without Packages.gz) ──
    log "  No Packages.gz in pnetlab-debs/ — legacy ordered dpkg path"
    install_deb "pnetlab-go-docker_*.deb"   "pnetlab-go-docker"
    # Version-agnostic globs: deb versions bump per release.
    # 'pnetlab-go_*.deb' only matches the main deb; the others are 'pnetlab-go-*_*.deb'.
    # pnetlab-webconsole is RETIRED (item E, foldin @ 6.8.31) — console +
    # bridges now ship inside the pnetlab deb itself (its Provides/Replaces/
    # Conflicts pnetlab-webconsole removes any leftover old package via dpkg).
    install_deb "pnetlab-go_*.deb"                   "pnetlab-go (engine, web console, guacd, qemu, vpcs, dynamips, schema)"
    # pnetlab-store is RETIRED (item C6, store decommission) — no longer built/bundled.
fi

# Stage the single pnetlab deb set where the master pushes it to joining satellites.
stage_node_debs() {
    local version stage=/opt/unetlab/data/satellite main name f
    main="$(ls "$DEBS_DIR"/pnetlab-go_*.deb 2>/dev/null | sort -V | tail -n1 || true)"
    [ -n "$main" ] || return 0
    version="$(dpkg-deb -f "$main" Version)"
    install -d -m 0755 -o root -g root /opt/unetlab/data "$stage"
    for name in pnetlab-go pnetlab-go-docker; do
        for f in "$DEBS_DIR/${name}_${version}"_*.deb; do
            [ -f "$f" ] || continue
            install -m 0644 -o root -g root "$f" "$stage/"
        done
    done
}
stage_node_debs

# Stage the installed release's debs as the updater's local deb cache,
# /var/cache/pnetlab/debs/<release>/ (the debs, cache.tsv, provenance, COMPLETE), so the first
# "pnetlab-update apply" on this host has the debs a rollback reinstalls. A development version
# is not a release name the updater accepts and is not staged; a committed directory is kept.
# Prints one line saying what it did; exits 1 when the cache could not be staged.
stage_rollback_cache() (
    root=/var/cache/pnetlab/debs
    staging=
    fail() { printf '%s\n' "$*"; exit 1; }
    trap '[ -z "$staging" ] || rm -rf -- "$staging"' EXIT
    umask 022
    release="$(dpkg-query -W -f='${Version}' pnetlab-go 2>/dev/null)" || fail "pnetlab-go is not installed"
    if ! [[ "$release" =~ ^([1-9][0-9]?)[.](0|[1-9][0-9]?)[.](0|[1-9][0-9]?)resolute([1-9][0-9]?)$ ]]; then
        echo "pnetlab-go $release is not a release version; not staged"
        exit 0
    fi
    seq=$(( BASH_REMATCH[1] * 1000000 + BASH_REMATCH[2] * 10000 + BASH_REMATCH[3] * 100 + BASH_REMATCH[4] ))
    profile="$(/usr/sbin/pnetlab-update --print-profile 2>/dev/null | sed -n 's/^PROFILE=//p')"
    [ -n "$profile" ] || fail "the host profile is unknown"
    install -d -m 0755 -o root -g root /var/cache/pnetlab "$root" || fail "cannot create $root"
    [ -e "$root/.lock" ] || install -m 0644 -o root -g root /dev/null "$root/.lock" || fail "cannot create $root/.lock"
    exec 9<"$root/.lock" || fail "cannot open $root/.lock"
    flock -w 600 9 || fail "another process holds $root/.lock"
    if [ -e "$root/$release" ] || [ -L "$root/$release" ]; then
        echo "$root/$release exists; kept"
        exit 0
    fi
    staging="$(mktemp -d "$root/.staging-XXXXXXXX")" || fail "cannot create a staging directory in $root"
    chmod 0755 "$staging" || fail "cannot set the mode of $staging"
    no_docker=1
    tsv="$(printf 'package\tarchitecture\tversion\tsha256\tsize\tfilename')"
    for pkg in pnetlab-go pnetlab-go-docker; do
        st="$(dpkg-query -W -f='${db:Status-Abbrev}\t${Version}\t${Architecture}' "$pkg" 2>/dev/null)" || continue
        case "$st" in ?i*) ;; *) continue ;; esac
        arch="${st##*$'\t'}"; ver="${st#*$'\t'}"; ver="${ver%$'\t'*}"
        f="${pkg}_${ver}_${arch}.deb"
        [ -f "$DEBS_DIR/$f" ] || fail "$f is not in the bundle"
        [ "$(dpkg-deb -f "$DEBS_DIR/$f" Package Version Architecture | tr '\n' ' ')" = "Package: $pkg Version: $ver Architecture: $arch " ] \
            || fail "$f does not carry $pkg $ver $arch"
        install -m 0644 -o root -g root "$DEBS_DIR/$f" "$staging/$f" || fail "cannot copy $f"
        [ "$pkg" != pnetlab-go-docker ] || no_docker=0
        sum="$(sha256sum "$staging/$f" | cut -d' ' -f1)" && size="$(stat -c %s "$staging/$f")" || fail "cannot read $f"
        tsv+=$'\n'"$(printf '%s\t%s\t%s\t%s\t%s\t%s' "$pkg" "$arch" "$ver" "$sum" "$size" "$f")"
    done
    now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    { printf '%s\n' "$tsv" >"$staging/cache.tsv" &&
      printf 'release=%s\nmanifest_sequence=%s\nmanifest_reissue=0\nstaged_utc=%s\nsource=bundle\nprofile=%s\nno_docker=%s\n' \
          "$release" "$seq" "$now" "$profile" "$no_docker" >"$staging/provenance" &&
      printf 'format=1\ncommitted_utc=%s\n' "$now" >"$staging/COMPLETE" &&
      chmod 0644 "$staging"/* && sync; } || fail "cannot write the cache metadata"
    mv -T -- "$staging" "$root/$release" || fail "cannot commit $root/$release"
    staging=
    echo "$root/$release staged from the bundle"
)
if cache_msg="$(stage_rollback_cache)"; then
    log "  deb cache: $cache_msg"
else
    warn "the local deb cache was not staged: $cache_msg (the first update is refused until it is)"
fi

# IOS-XE IOL aborts at boot when xml.cisco.com resolves to a null route: no such line in
# /etc/hosts.
{ grep -aq '[[:space:]]xml\.cisco\.com' /etc/hosts && sed -i --follow-symlinks '/[[:space:]]xml\.cisco\.com/d' /etc/hosts; } 2>/dev/null || true

# Settle dpkg WITHOUT 'apt-get -f install' (which would try to pull focal libs and
# re-break the apt state the repackaged debs just fixed). The repackaged qemu/guac
# the qemu deb carries correct Depends, so configure-a is enough.
dpkg --configure -a >> "$LOG" 2>&1 || true
# Lock timeout: the post-install `apt-get update` can leave apt's background
# triggers holding the dpkg frontend lock for a moment (seen on the fresh-VM
# gate); don't let a transient lock turn into a spurious warning.
apt-get -o DPkg::Lock::Timeout=120 check >> "$LOG" 2>&1 && log "  apt-get check clean" || warn "apt-get check reported issues (see log)"

# Host settings in other packages' files (kernel command line, sysctl, udev, sshd, resolver,
# apt policy, service manager) are pnetlab-host-tune items: print the plan, then apply it.
log "Host tuning plan (pnetlab-host-tune):"
pnetlab-host-tune plan 2>&1 | tee -a "$LOG" || warn "pnetlab-host-tune plan failed (see $LOG); applying anyway"
pnetlab-host-tune apply >> "$LOG" 2>&1 \
    || warn "pnetlab-host-tune apply failed (see $LOG; rerun: pnetlab-host-tune apply)"

# Hold PNetLab + kernel so Ubuntu upgrades never clobber them. pnetlab-webconsole
# is RETIRED (item E, foldin @ 6.8.31) — no separate package to hold; it ships
# inside pnetlab, which is already held below. pnetlab-store is RETIRED (item
# C6, store decommission) — no longer built/bundled, so also dropped here.
# Ensure cluster satellite utilities are available in system PATH
if [ -f /opt/unetlab/scripts/pnet-satellite-join ]; then ln -sf /opt/unetlab/scripts/pnet-satellite-join /usr/local/sbin/pnet-satellite-join; fi

_hold_pkgs=(pnetlab-go pnetlab-go-docker)
mapfile -t -O "${#_hold_pkgs[@]}" _hold_pkgs < <(dpkg-query -W -f='${Package}\n' 'linux-image-*pnetlab*' 'linux-headers-*pnetlab*' 2>/dev/null || true)
apt-mark hold "${_hold_pkgs[@]}" \
    >> "$LOG" 2>&1 || warn "Some apt-mark holds failed"

# ── [8/14] QEMU modern default = STOCK qemu (26.04) ─────────────────────────
# v8: Ubuntu 26.04 ships stock QEMU 10.2.1, which links liburing (io_uring) and has
# correct sonames natively — so we DROP the custom-built QEMU 9.2.4 entirely and point
# /opt/qemu at the system binaries via a thin compat tree. device_qemu.php still resolves
# /opt/qemu/bin/qemu-system-* and /opt/qemu/share/qemu/*; readlink('/opt/qemu') ->
# "qemu-<ver>" -> the engine str_replace('qemu-','') yields the version (>=8 => io_uring).
# Stock-arg compatibility (pc/q35, smm=off, cpu host, aio=io_uring, virtio/e1000, OVMF)
# was verified on a 26.04 box. Version-pinned legacy nodes still use /opt/qemu-<ver> ([8b]).
QV=$(/usr/bin/qemu-system-x86_64 --version 2>/dev/null | sed -n 's/.*version \([0-9][0-9.]*\).*/\1/p' | head -1 || true)
QV=${QV:-10.2.1}
step 8 "Wiring /opt/qemu -> stock QEMU $QV (modern default)..."
if [ -x /usr/bin/qemu-system-x86_64 ]; then
    QT="/opt/qemu-$QV"
    mkdir -p "$QT/bin" "$QT/share/qemu"
    for b in qemu-system-x86_64 qemu-system-i386 qemu-img; do
        [ -x "/usr/bin/$b" ] && ln -sfn "/usr/bin/$b" "$QT/bin/$b"
    done
    # stock data files (seabios/vgabios/keymaps) — mirror the system share dir
    if [ -d /usr/share/qemu ]; then
        for f in /usr/share/qemu/*; do
            [ -e "$f" ] || continue
            ln -sfn "$f" "$QT/share/qemu/$(basename "$f")"
        done
    fi
    # flat OVMF.fd (legacy -bios style device_qemu.php uses) from the ovmf package
    [ -f /usr/share/ovmf/OVMF.fd ] && ln -sfn /usr/share/ovmf/OVMF.fd "$QT/share/qemu/OVMF.fd"
    ln -sfn "qemu-$QV" /opt/qemu                           # RELATIVE target — engine str_replace('qemu-','',readlink) -> version
    # PNetLab add-on firmware that is in NO Ubuntu package. Windows templates read the
    # virtio-win drivers CD the pnetlab-go deb ships (addons/qemu-firmware/virtio-win-drivers.iso).
    # The older drivers floppy (virtio-win-drivers.img) is not shipped: it is copied into the
    # modern default's share dir only when an /opt/qemu-2.4.0 tree already carries it (older
    # templates may name it; node start drops that drive when the file is absent). Same for
    # the NX-OS 9000v OVMF-sata.fd.
    _vwiso=/opt/unetlab/addons/qemu-firmware/virtio-win-drivers.iso
    [ -f "$_vwiso" ] || warn "$_vwiso missing — Windows nodes boot without the virtio driver CD"
    _vwd="$QT/share/qemu/virtio-win-drivers.img"
    if [ ! -e "$_vwd" ] && [ -f /opt/qemu-2.4.0/share/qemu/virtio-win-drivers.img ]; then
        cp /opt/qemu-2.4.0/share/qemu/virtio-win-drivers.img "$_vwd"; chmod 644 "$_vwd"; log "  seeded virtio-win-drivers.img (legacy Windows floppy)"
    fi
    _ovmfs="$QT/share/qemu/OVMF-sata.fd"
    if [ ! -e "$_ovmfs" ] && [ -f /opt/qemu-2.4.0/share/qemu/OVMF-sata.fd ]; then
        cp /opt/qemu-2.4.0/share/qemu/OVMF-sata.fd "$_ovmfs"; chmod 644 "$_ovmfs"; log "  seeded OVMF-sata.fd (NX-OS 9000v boot firmware)"
    fi
    if /opt/qemu/bin/qemu-system-x86_64 --version >/dev/null 2>&1; then
        log "  $(/opt/qemu/bin/qemu-system-x86_64 --version | head -1) (default -> /opt/qemu)"
    else
        warn "stock qemu did not run from /opt/qemu (check qemu-system-x86 install)"
    fi
else
    warn "stock qemu-system-x86_64 missing — was qemu-system-x86 installed in [4/14]?"
fi

# ── [8b/14] Legacy QEMU focal compat libs ─────────────────────────────────────
# Focal-built /opt/qemu-1.3.1 .. 7.2.0 binaries (the version-pinned trees QEMU nodes
# can select) link sonames ABSENT on 26.04 (libbrlapi.so.0.7, libnettle.so.7, libhogweed.so.5,
# libcapstone.so.3, the libxen 4.11 set, PLUS libaio.so.1 [26.04 has .so.1t64] and
# libnfs.so.13 [26.04 has .so.14]). Without these EVERY legacy qemu fails to load
# (only the modern default runs) — i.e. no version-pinned QEMU node could boot.
# Package Depends cannot fix that. Side-load the focal .so files; sonames differ from the system's -> NO conflict.
if [ -f "$DEPS_DIR/qemu-compat-libs.tgz" ]; then
    log "  Installing focal QEMU compat libs to /opt/qemu-compat-libs..."
    mkdir -p /opt/qemu-compat-libs
    # On the ld.so path of root-run QEMU: never keep the archive's uid 1000 / 0775.
    tar --no-same-owner --no-same-permissions -xzf "$DEPS_DIR/qemu-compat-libs.tgz" -C /opt/qemu-compat-libs >> "$LOG" 2>&1 || warn "qemu-compat-libs extract warning"
    chown -R --no-dereference root:root /opt/qemu-compat-libs && chmod -R go-w /opt/qemu-compat-libs \
        || warn "qemu-compat-libs ownership normalisation warning"
    echo '/opt/qemu-compat-libs' > /etc/ld.so.conf.d/pnetlab-qemu-compat.conf
    ldconfig
    # The legacy trees arrive with core-assets, not this installer: probe one only when present.
    if [ ! -e /opt/qemu-6.0.0/bin/qemu-system-x86_64 ]; then
        log "  No legacy QEMU tree on this host (core-assets brings them); compat libs in place"
    elif /opt/qemu-6.0.0/bin/qemu-system-x86_64 --version >/dev/null 2>&1; then
        log "  Legacy QEMU now loads ($(/opt/qemu-6.0.0/bin/qemu-system-x86_64 --version | head -1))"
    else
        warn "legacy qemu still not loading (check /opt/qemu-compat-libs / ldconfig)"
    fi
else
    warn "deps/qemu-compat-libs.tgz missing — legacy QEMU node binaries will NOT load"
fi

# ── [9/14] Guacamole — guacd from the pnetlab-go deb (NO Tomcat webapp) ─────
# guacd 1.6 ships in the pnetlab-go deb (built from source for 26.04): it
# ships /usr/local/{sbin,lib} + the guacd.service unit and enables+starts it via its
# postinst. The Tomcat Guacamole WEBAPP stays retired (the built-in web console +
# guacamole-lite replaced it), so the old war/jdbc/properties staging is gone.
step 9 "guacd provided by pnetlab-go deb; verifying it is active..."
ldconfig
systemctl enable guacd >> "$LOG" 2>&1 || true
systemctl restart guacd >> "$LOG" 2>&1 || warn "guacd did not start (pnetlab-go deb installed?)"

# ── [10/14] Runtime content: docker node images + bundle config_scripts ───────
# The pnetlab-go deb owns everything under $HTML; this step only provisions images.
step 10 "Provisioning docker node images + merging bundle config_scripts ..."
[ -d "$HTML" ] || die "$HTML missing — pnetlab main package did not install"

# Provision docker node images. The engine-custom overlay (XRd
# worker config_scripts, device_docker/ceos/srlinux php) + the docker-image-watcher
# systemd unit are shipped by the pnetlab deb now; the watcher (enabled by the deb's
# postinst) handles archives dropped in later. Here we just provision ones present
# at install time: XRd .tar(.gz) -> docker load; cEOS flat tars -> ceos_provision.sh;
# registry images from oci-images.json -> pnetlab-oci-images.
if have docker; then
    # Restart dockerd so the pnetlab-go-docker unit drop-in and daemon.json (unix
    # socket only) take effect, then wait for the socket before any image step.
    systemctl daemon-reload 2>/dev/null || true
    systemctl restart docker 2>/dev/null || warn "    docker restart failed"
    systemctl start pnetlab-docker.service 2>/dev/null || true
    for _i in $(seq 1 90); do
        docker version >/dev/null 2>&1 && break
        sleep 2
    done
    if docker version >/dev/null 2>&1; then
        log "    engine docker endpoint (unix socket) ready"
    else
        warn "    engine docker endpoint not ready after 180s — docker image steps may be skipped"
    fi

    for arch in /opt/unetlab/addons/docker/XRD/*.tar.gz /opt/unetlab/addons/docker/XRD/*.tar; do
        [ -f "$arch" ] || continue
        if docker load -i "$arch" >>"$LOG" 2>&1; then log "    docker load: $(basename "$arch")"; else warn "    docker load failed: $arch"; fi
    done
    for arch in /opt/unetlab/addons/docker/*[cC][eE][oO][sS]*.tar /opt/unetlab/addons/docker/*[cC][eE][oO][sS]*.tar.xz; do
        [ -f "$arch" ] || continue
        if /opt/unetlab/config_scripts/ceos_provision.sh "$arch" >>"$LOG" 2>&1; then log "    cEOS provisioned: $(basename "$arch")"; else warn "    cEOS provision failed: $arch"; fi
    done
    # Load any pnet-*.tar.gz an operator placed in the image store beforehand
    # (air-gapped hosts); silent when there are none.
    DS_DEST="/opt/unetlab/addons/docker-store"
    mkdir -p "$DS_DEST"
    if ls "$DS_DEST"/pnet-*.tar.gz >/dev/null 2>&1; then
        log "    loading node docker images from $DS_DEST in parallel ..."
        _ds_pids=()
        for _img in "$DS_DEST"/pnet-*.tar.gz; do
            [ -f "$_img" ] || continue
            ( if docker load -i "$_img" >>"$LOG" 2>&1; then
                  log "    docker load OK: $(basename "$_img")"
              else
                  warn "    docker load FAILED: $_img"
              fi ) &
            _ds_pids+=($!)
        done
        for _p in "${_ds_pids[@]}"; do wait "$_p" || true; done
        log "    parallel docker load complete"
    fi

    # Pull the digest-pinned images listed in oci-images.json from the registry.
    # The helper skips images already present with the expected ID.
    OCI_HELPER="/opt/unetlab/scripts/pnetlab-oci-images"
    if [ -f "$SCRIPT_DIR/oci-images.json" ] && [ -x "$OCI_HELPER" ]; then
        _oci_ok=0
        for _try in 1 2 3; do
            if "$OCI_HELPER" --manifest "$SCRIPT_DIR/oci-images.json" >>"$LOG" 2>&1; then
                _oci_ok=1
                break
            fi
            [ "$_try" -lt 3 ] && sleep 10
        done
        if [ "$_oci_ok" -eq 1 ]; then
            log "    registry images ready (oci-images.json)"
        else
            warn "    registry images not fetched (see $LOG) — install them via Dashboard > Docker Devices"
        fi
    fi

    # pnet-capture-web:1.0 is the html5 packet-capture image. Pulled from the
    # registry; a local tarball in the image store is the fallback.
    CAPWEB_TAR="$DS_DEST/pnet-capture-web-1-0.tar.gz"
    if docker pull rspnet/pnet-capture-web:latest >>"$LOG" 2>&1; then
        docker tag rspnet/pnet-capture-web:latest pnet-capture-web:1.0 >>"$LOG" 2>&1 || true
        log "    pulled + tagged pnet-capture-web:1.0 from Docker Hub (rspnet/)"
    elif [ -f "$CAPWEB_TAR" ]; then
        log "    Hub pull unavailable; loading pnet-capture-web:1.0 from local image store ..."
        docker load -i "$CAPWEB_TAR" >>"$LOG" 2>&1 \
            && log "    docker load OK: pnet-capture-web:1.0" \
            || warn "    docker load FAILED: pnet-capture-web"
    else
        warn "    pnet-capture-web:1.0 not fetched (no internet + no local tarball) — install via Dashboard > Docker Devices"
    fi
    docker image inspect pnet-capture-web:1.0 >/dev/null 2>&1 \
        || warn "    pnet-capture-web:1.0 absent — html5 packet capture will not start until installed"
fi


# ── [11/14] Web front: pnetlab-webd on 443 and 80 ─────────────────────────────
# The package generates the self-signed pair /etc/pnetlab/tls/pnetlab.{crt,key} (the System
# page replaces it) and starts pnetlab-webd.socket: 443 serves HTTPS, 80 redirects to it.
# Local plain-http callers (the MCP bridge) dial webd on 127.0.0.1:8024.
step 11 "Checking the web front (pnetlab-webd on 443 and 80)..."
if [ ! -s /etc/pnetlab/tls/pnetlab.crt ] || [ ! -s /etc/pnetlab/tls/pnetlab.key ]; then
    warn "TLS pair /etc/pnetlab/tls/pnetlab.{crt,key} missing: webd cannot serve HTTPS (reinstall pnetlab-go)"
fi
webd_holds_web_ports || warn "pnetlab-webd.socket does not hold 443 and 80 alone: check 'systemctl status pnetlab-webd.socket'"

# ── [store] Laravel store — RETIRED (item C6, store decommission) ────────────
# The Laravel store (formerly the pnetlab-store deb) is gone: the engine-
# native /login/ replaces it, and /opt/unetlab/html/store does not exist on
# fresh installs. The retired Tomcat guacamole /html5 reverse-proxy was
# already dropped — the web console replaced it and updateUserToken() is a
# no-op. Nothing to extract or install here.
log "[store] Laravel store retired — nothing to do."

# ── [11c] Web console runtime deps (frontend/bridges/units are the deb) ───────
# The telnet/VNC/RDP/http console lanes are pnetlab-webd routes
# (go/internal/console). console_mux.py (telnetlib3), guacamole-lite (Node) and
# http_ws_bridge.py are retired; the deb's postinst stops, disables and unmasks their
# old units on upgrade (the unit files are gone). Only the host-shell lane (shell_lane.py, python3-websockets) stays Python.
log "[11c] Web console: shell lane units + webd console lanes..."
systemctl daemon-reload >> "$LOG" 2>&1 || true
# Host-shell lane: PID 1 holds /run/pnet-shell-lane/shell.sock (pnet-shell-lane.socket);
# tmpfiles makes its directory root:www-data 0750 first so webd (www-data) can reach it.
systemd-tmpfiles --create pnet-webconsole.conf >> "$LOG" 2>&1 || true
systemctl stop pnet-shell-lane.service >> "$LOG" 2>&1 || true
systemctl enable pnet-shell-lane.socket pnet-shell-lane.service >> "$LOG" 2>&1 || true
systemctl restart pnet-shell-lane.socket >> "$LOG" 2>&1 || true
systemctl restart pnet-shell-lane.service pnet-token-janitor.timer >> "$LOG" 2>&1 || true
log "  web-console ready (shell=$(systemctl is-active pnet-shell-lane.service 2>/dev/null); console lanes served by pnetlab-webd, restarted in [11d])"

# The telemetry collector and the airduct RF position feed are package units: the package
# enables and starts them.

# ── [11d] AI Lab Builder / MCP server python deps (best-effort) ───────────────
# The toggleable pnetlab-mcp.service (scripts/mcp/pnetlab-mcp.py) needs the
# official `mcp` SDK + uvicorn/httpx for the Streamable-HTTP transport, and the
# `anthropic`/`openai` SDKs for the in-app agent. The service ships DISABLED
# by default and is only turned on from the main dashboard, so a failed install
# here (airgapped site with no provider yet) is non-fatal — the dashboard surfaces
# "MCP unavailable" until the deps + a provider are configured.
log "[11d] Installing AI/MCP python deps (mcp, uvicorn, httpx, anthropic, openai)..."
# Deliberately NOT a blanket --ignore-installed:
#   1. Debian-packaged python modules (jsonschema, typing_extensions, ...) ship
#      with no RECORD file, so pip cannot uninstall them when a dependency needs a
#      newer version ("Cannot uninstall ... uninstall-no-record-file"). A dry run
#      resolves the closure first; every package it would upgrade over such an apt
#      copy is installed alone with --ignore-installed at the resolved version.
#   2. Install the rest normally, under a constraint. A blanket --ignore-installed
#      reinstalls the whole dependency closure and drags in cryptography>=47, which
#      SHADOWS the apt python3-cryptography (46.x) under /usr/local and BREAKS
#      pyOpenSSL (it pins cryptography<47) — taking the Lab PKI + SD-WAN cert paths
#      down with it. mcp itself needs no cryptography, so the constraint keeps any
#      transitive pull apt-compatible and pyOpenSSL intact.
MCP_PIP_CONSTRAINT="$(mktemp)"; echo 'cryptography<47' > "$MCP_PIP_CONSTRAINT"
MCP_PIP_PKGS=(mcp uvicorn httpx anthropic openai)
# The installer runs as root on purpose (system site-packages): silence pip's root warning.
export PIP_ROOT_USER_ACTION=ignore
# Prints name==version for each package in a pip --report install set whose
# currently installed copy has no RECORD file (pip cannot uninstall it).
mcp_norecord_upgrades() {
    python3 - "$1" <<'PY' 2>> "$LOG" || true
import json, sys
from importlib import metadata
with open(sys.argv[1]) as f:
    report = json.load(f)
for item in report.get("install", []):
    meta = item.get("metadata", {})
    name, ver = meta.get("name"), meta.get("version")
    if not name or not ver:
        continue
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        continue
    if dist.read_text("RECORD") is None:
        print(f"{name}=={ver}")
PY
}
# mcp_pip_install [pip source args...]: the two steps above against one source
# (packaged wheels or PyPI). Returns pip's status for the main install.
mcp_pip_install() {
    local report p forced=()
    report="$(mktemp)"
    if pip3 install --break-system-packages "$@" -c "$MCP_PIP_CONSTRAINT" --dry-run --quiet \
            --report "$report" "${MCP_PIP_PKGS[@]}" >> "$LOG" 2>&1; then
        mapfile -t forced < <(mcp_norecord_upgrades "$report")
    else
        forced=(jsonschema)   # resolver dry run unavailable: the known apt casualty
    fi
    rm -f "$report"
    if [ "${#forced[@]}" -gt 0 ]; then
        log "  replacing apt python packages pip cannot uninstall: ${forced[*]}"
        # One pip call per package: a wheel missing for one does not stop the others.
        for p in "${forced[@]}"; do
            pip3 install --break-system-packages "$@" -c "$MCP_PIP_CONSTRAINT" --no-deps \
                --ignore-installed "$p" >> "$LOG" 2>&1 || warn "could not replace $p"
        done
    fi
    pip3 install --break-system-packages "$@" -c "$MCP_PIP_CONSTRAINT" "${MCP_PIP_PKGS[@]}" >> "$LOG" 2>&1
}
# The pnetlab-go package ships the whole mcp/uvicorn/httpx/anthropic/openai closure as wheels,
# resolved under cryptography<47. It carries no cryptography wheel, so the apt python3-cryptography
# (46.x) is never shadowed and pyOpenSSL / Lab PKI stay intact. With wheels on the host pip reads
# only that directory; without them it uses PyPI.
mcp_versions() { python3 -c 'import mcp,uvicorn,httpx;print("mcp+uvicorn+httpx ok")' 2>/dev/null || true; }
if compgen -G "$WHEELS_DIR/*.whl" >/dev/null; then
    if mcp_pip_install --no-index --find-links "$WHEELS_DIR"; then
        log "  AI/MCP deps installed from the packaged wheels in $WHEELS_DIR ($(mcp_versions))"
    else
        warn "AI/MCP python deps not installed from the packaged wheels in $WHEELS_DIR (see $LOG). To retry: bash /opt/unetlab/scripts/mcp/install-deps.sh"
    fi
elif mcp_pip_install; then
    log "  AI/MCP deps installed from PyPI ($(mcp_versions))"
else
    warn "AI/MCP python deps not installed (no packaged wheels in $WHEELS_DIR and no access to PyPI). To retry: bash /opt/unetlab/scripts/mcp/install-deps.sh"
fi
rm -f "$MCP_PIP_CONSTRAINT"

# ── [11d] Web console RDP lane: per-install GUAC_CRYPT_KEY ─────────────────────
# The RDP lane is pnetlab-webd's /guac/ route (guacamole-lite/Node is not used).
# The ONE install-time bit is the per-install GUAC_CRYPT_KEY in guac.env, the
# pnetlab-webd unit's EnvironmentFile. Generate once, reuse on re-install, then
# restart webd so it reads the key.
log "[11d] Configuring web-console RDP lane crypto key..."

GUAC_ENV=/etc/pnet-webconsole/guac.env
GUAC_KEY=""
[ -f "$GUAC_ENV" ] && GUAC_KEY=$(sed -n 's/^GUAC_CRYPT_KEY=//p' "$GUAC_ENV" | head -1)
if [ "${#GUAC_KEY}" -ne 32 ]; then
    GUAC_KEY=$(head -c 24 /dev/urandom | base64 | tr -d '\n')
fi
# Written to a new 0600 file that takes the old one's place: the key is never readable by others,
# whatever mode the old file had.
GUAC_NEW="$(umask 077; mktemp "$GUAC_ENV.XXXXXX")"
printf 'GUAC_CRYPT_KEY=%s\n' "$GUAC_KEY" > "$GUAC_NEW"
chown root:root "$GUAC_NEW"; chmod 600 "$GUAC_NEW"
mv -fT -- "$GUAC_NEW" "$GUAC_ENV"
GUAC_NEW=

systemctl daemon-reload >> "$LOG" 2>&1 || true
systemctl restart pnetlab-webd.service >> "$LOG" 2>&1 || warn "pnetlab-webd failed to restart (console lanes down)"
sleep 1
if grep -q '127.0.0.1:8024' < <(ss -ltn 2>/dev/null); then
    log "  pnetlab-webd listening on 127.0.0.1:8024 (labstate + console lanes)"
else
    warn "pnetlab-webd is NOT listening on :8024 — check 'journalctl -u pnetlab-webd'"
fi
log "  web-console rdp key set (webd=$(systemctl is-active pnetlab-webd.service 2>/dev/null))"

# ── [12/14] sudoers — RETIRED (B7): the privilege broker handles root ops ──────
step 12 "sudoers: removing any legacy www-data grant (pnetlab-brokerd took over)..."
# Stock PNetLab granted www-data full passwordless root. Every engine and store
# call site now rides pnetlab-brokerd (allowlisted, argument-validated verbs on
# /run/pnetlab/broker.sock); the 6.7.10+ pnetlab deb no longer ships
# /etc/sudoers.d/unetlab. Remove leftovers from older installs (dpkg keeps
# obsolete conffiles on disk across upgrades). Known-dead without the grant:
# the stock online-upgrade flow (undesirable on this build — it would clobber
# the custom debs) and the uncalled Scand* artisan commands.
rm -f /etc/sudoers.d/unetlab

# ── [13/14] Permission fixes (node boot through orchestration) ────────────────
step 13 "Applying permission fixes..."

# Default KSM ON for fresh installs (parity with the old UKSM kernel, which
# auto-enabled itself). The in-tree 6.12 KSM boots with run=0; ovfstartup replays
# /opt/unetlab/ksm at every boot and the System Status toggle rewrites that file.
# A fresh install never seeded it, so KSM silently stayed off (found by the
# fresh-VM gate). Seed once — never overwrite a user's later choice.
if [ ! -f /opt/unetlab/ksm ]; then
    echo 1 > /opt/unetlab/ksm
    log "  seeded /opt/unetlab/ksm = 1 (KSM on by default)"
fi
if [ -e /sys/kernel/mm/ksm/run ]; then
    cat /opt/unetlab/ksm > /sys/kernel/mm/ksm/run 2>/dev/null || true
fi

# baking the customs as a non-root user can leave html unreadable to www-data
chmod -R a+rX "$HTML" 2>/dev/null || true
chmod -R a+rX "$HTML/templates" 2>/dev/null || true
# webd serves Logs (/Logs/, admin only) and Exports (/Exports/, any session); both
# must be www-data-owned
mkdir -p /opt/unetlab/data/Logs
chown -R www-data:www-data /opt/unetlab/data/Logs 2>/dev/null || true
chmod -R 775 /opt/unetlab/data/Logs 2>/dev/null || true
# lab export API (apiExportLabs) zips into here -> must be www-data-owned, or
# every export fails with "Cannot ZIP file (80073)" (zip can't write into a
# missing dir); webd's /Exports/ listing reads it too
mkdir -p /opt/unetlab/data/Exports
chown -R www-data:www-data /opt/unetlab/data/Exports 2>/dev/null || true
chmod -R 775 /opt/unetlab/data/Exports 2>/dev/null || true
# runtime dirs the engine writes
for d in /opt/unetlab/labs /opt/unetlab/data; do
    mkdir -p "$d"; chown www-data:www-data "$d" 2>/dev/null || true
done
# /opt/unetlab/tmp MUST stay group 'unl' + setgid (the deb default = root:unl 2777). Node run
# dirs are created here and, for node types that drop to the per-tenant user (IOL runs as
# unl<tid>), must be writable by that user. The setgid makes children inherit group 'unl' so
# the tenant user can write its run dir; chowning tmp to www-data:www-data (as a generic
# "runtime dir") BREAKS IOL ("Cannot open AF_UNIX sockets", wrapper "Child is no more running").
mkdir -p /opt/unetlab/tmp
if getent group unl >/dev/null 2>&1; then chown root:unl /opt/unetlab/tmp 2>/dev/null || true; fi
chmod 2777 /opt/unetlab/tmp 2>/dev/null || true

# Belt-and-suspenders strip of the xml.cisco.com null-route (`127.0.0.127 xml.cisco.com`). The
# SOURCE injector in pnetlab-go.postinst is already neutered in [7/14] and a boot-time strip is baked
# into ovfstartup.sh, so this is just a final build-time cleanup. It "disables phone-home" for OLD
# IOU images, but the new x86_64 IOS-XE IOL images FAIL to come up with it null-routed (BinOS
# smart-licensing). (Verified: with it removed, L2 `Switch>` and L3 `Router>` both boot.)
{ grep -aq '[[:space:]]xml\.cisco\.com' /etc/hosts && sed -i --follow-symlinks '/[[:space:]]xml\.cisco\.com/d' /etc/hosts; } 2>/dev/null || true

# ── [14/14] Engine database ───────────────────────────────────────────────────
# The pnetlab-go postinst creates and migrates the engine database (SQLite), adds the admin
# account and writes the release label; this step only reports it.

if [ -f "$SCRIPT_DIR/Azam/Patches/apply-fixes.sh" ]; then
    bash "$SCRIPT_DIR/Azam/Patches/apply-fixes.sh" >> "$LOG" 2>&1 || warn "Azam/Patches/apply-fixes.sh reported warnings"
fi

step 14 "Checking the engine database..."
if /usr/sbin/pnetlab-ctl db check -file /var/lib/pnetlab/db/pnetlab.db >> "$LOG" 2>&1; then
    log "  Offline mode, captcha off, admin user: admin / pnet"
else
    warn "engine database check failed (re-run: dpkg-reconfigure pnetlab-go)"
fi

# ── Networking: prevent the one-time PRE-WIZARD boot hang ─────────────────────
# On a freshly-installed (not-yet-wizard-configured) box, netplan/systemd-networkd
# still own eth0 while ifupdown's networking.service is enabled with only the deb's partial
# nat0 stanza. `ifup -a` then deadlocks ~5 min on nat0's BLOCKING `up service udhcpd restart`
# — `service` maps to a synchronous `systemctl restart`, whose job can't run until
# networking.service finishes, while networking.service waits on that restart. The first-boot
# wizard (ovfconfig.sh) cures the disease (removes netplan -> makes ifupdown the single owner;
# the 6.5 ref boots in ~7 s post-wizard). Until then, harden two ways — both safe and a no-op
# once the system is configured:
#   1) make the udhcpd restart NON-BLOCKING so the deadlock can't form (the wizard template
#      already writes it that way);
#   2) cap networking.service's start timeout so any residual stall is bounded, not 5 min.
log "Hardening networking against the pre-wizard ifup hang..."
sed -i 's#service udhcpd restart#systemctl --no-block restart udhcpd#g' /etc/network/interfaces 2>/dev/null
mkdir -p /etc/systemd/system/networking.service.d
cat > /etc/systemd/system/networking.service.d/10-timeout.conf <<'NETTMO'
# Bound ifupdown's start time. Healthy (post-wizard) boots finish in <1s; this only caps a
# pathological pre-wizard stall so the box reaches multi-user in ~90s instead of ~5min.
[Service]
TimeoutStartSec=90
NETTMO
systemctl daemon-reload >> "$LOG" 2>&1 || true

# ── OVF-on-boot (systemd): replace the dead Upstart trigger with systemd + build the bridges ────
# PNetLab's first-boot wizard ran from Upstart (/etc/init/ovfconfig.conf) — dead under systemd,
# so the bridges (pnet0..9, nat0) were never built and ovfstartup.sh never ran. Wire it the systemd way:
#   - net.ifnames=0 (grub) so the primary NIC is eth0 (the wizard/cloud model hardcodes eth0..eth9);
#   - a deterministic /etc/network/interfaces (no interactive dialog): pnet0 mgmt-bridge (DHCP over
#     eth0), pnet1..9 cloud bridges, nat0 NAT cloud (10.0.137.254/24 + udhcpd + MASQUERADE out pnet0);
#   - hand the NIC to ifupdown (remove netplan, disable systemd-networkd);
#   - a systemd oneshot (pnetlab-ovfstartup.service) running /opt/ovf/ovfstartup.sh every boot.
# Effective after the post-install reboot (NIC renames to eth0 + ifupdown brings the bridges up).
log "Wiring OVF-on-boot (systemd ovfstartup + bridges; net.ifnames=0)..."
if ! grep -q 'net.ifnames=0' /etc/default/grub 2>/dev/null; then
    sed -i 's/^GRUB_CMDLINE_LINUX_DEFAULT="/GRUB_CMDLINE_LINUX_DEFAULT="net.ifnames=0 /' /etc/default/grub
    sed -i 's/^GRUB_CMDLINE_LINUX="/GRUB_CMDLINE_LINUX="net.ifnames=0 /' /etc/default/grub
fi

# ── Reclaim the kdump crashkernel reservation (~1 GiB) ────────────────────────
# A lab appliance never kernel-dumps, yet Ubuntu's kdump-tools ships
# /etc/default/grub.d/kdump-tools.cfg which appends crashkernel=<size> to the
# cmdline (~512M-1024M reserved, RAM that could hold another vIOS-class node).
# Robust removal against the grub.d drop-in re-adding it:
#   1) purge kdump-tools + crash (removes the grub.d/kdump-tools.cfg source), and
#   2) drop a LATE grub.d override (99-*, sorts AFTER kdump-tools.cfg) that strips
#      any crashkernel= from the cmdline at every grub-mkconfig — so even a future
#      kdump-tools reinstall can't re-arm the reservation.
apt-get purge -y kdump-tools crash >> "$LOG" 2>&1 || true
mkdir -p /etc/default/grub.d
cat > /etc/default/grub.d/99-pnetlab-no-crashkernel.cfg <<'NOCK'
# PNetLab: strip crashkernel= (lab appliance never kdumps; reclaim ~1 GiB).
# Sorts after grub.d/kdump-tools.cfg so it removes the reservation even if that
# package is ever reinstalled. Also neutralises crashkernel= baked into
# GRUB_CMDLINE_LINUX / _DEFAULT by /etc/default/grub.
GRUB_CMDLINE_LINUX_DEFAULT="$(echo "$GRUB_CMDLINE_LINUX_DEFAULT" | sed -e 's/crashkernel=[^ ]*//g' -e 's/  */ /g' -e 's/^ //' -e 's/ $//')"
GRUB_CMDLINE_LINUX="$(echo "$GRUB_CMDLINE_LINUX" | sed -e 's/crashkernel=[^ ]*//g' -e 's/  */ /g' -e 's/^ //' -e 's/ $//')"
NOCK

update-grub >> "$LOG" 2>&1 || warn "update-grub failed"

# A repair run (--force-reinstall) keeps the host's interfaces file: it may carry a static
# address or cloud bridges the owner set up.
if [ "$PRESERVE_HOST" = 1 ]; then
    log "Keeping /etc/network/interfaces (repair run)."
else
# ── Network Introspection: Preserve Static IP if configured on host ─────────
_DETECTED_IP=""
_PREFIX="24"
_DEF_GW=""
_DEF_DEV=""
_DETECTED_DNS=""
_IS_STATIC=0

while read -r _t1 _t2 _t3 _t4 _t5 _rest; do
    if [ "$_t1" = "default" ]; then
        _prev=""
        for _arg in "$_t1" "$_t2" "$_t3" "$_t4" "$_t5" $_rest; do
            if [ "$_prev" = "via" ]; then _DEF_GW="$_arg"; fi
            if [ "$_prev" = "dev" ]; then _DEF_DEV="$_arg"; fi
            _prev="$_arg"
        done
        break
    fi
done < <(ip -4 route show default 2>/dev/null || true)

if [ -n "${_DEF_DEV:-}" ]; then
    _ADDR_LINE=$(ip -4 -o addr show dev "$_DEF_DEV" 2>/dev/null | head -n1 || true)
    if [ -n "$_ADDR_LINE" ]; then
        _CIDR=$(echo "$_ADDR_LINE" | awk '{print $4}')
        _DETECTED_IP="${_CIDR%/*}"
        _PREFIX="${_CIDR#*/}"
        if grep -qv "dynamic" <<< "$_ADDR_LINE"; then
            _IS_STATIC=1
        fi
    fi
fi

# Prefer active netplan YAML (do NOT read stale /etc/netplan.disabled/*.yaml from pre-install snapshots)
for _np in /etc/netplan/*.yaml; do
    [ -f "$_np" ] || continue
    if grep -q "addresses:" "$_np"; then
        _NP_IP=$(grep -A2 "addresses:" "$_np" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/[0-9]+' | head -n1 || true)
        if [ -n "$_NP_IP" ]; then
            _DETECTED_IP="${_NP_IP%/*}"
            _PREFIX="${_NP_IP#*/}"
            _IS_STATIC=1
        fi
        _NP_GW=$(grep -A3 "routes:" "$_np" 2>/dev/null | grep -oE 'via:[[:space:]]+[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | awk '{print $2}' | head -n1 || true)
        [ -z "$_NP_GW" ] && _NP_GW=$(grep -oE 'gateway4:[[:space:]]+[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' "$_np" 2>/dev/null | awk '{print $2}' | head -n1 || true)
        [ -n "$_NP_GW" ] && _DEF_GW="$_NP_GW"
        _NP_DNS=$(grep -A3 "nameservers:" "$_np" 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | grep -vE '^(127\.0\.0\.53|127\.0\.0\.1)$' | head -n1 || true)
        [ -n "$_NP_DNS" ] && _DETECTED_DNS="$_NP_DNS"
    fi
done

if [ -z "$_DETECTED_DNS" ]; then
    _DETECTED_DNS=$(grep '^nameserver' /etc/resolv.conf 2>/dev/null | awk '{print $2}' | grep -vE '^(127\.0\.0\.53|127\.0\.0\.1)$' | head -n1 || true)
    _DETECTED_DNS="${_DETECTED_DNS:-8.8.8.8}"
fi

cidr2netmask() {
    local cidr="$((10#${1:-24}))" i
    [ "$cidr" -lt 0 ] 2>/dev/null && cidr=24
    [ "$cidr" -gt 32 ] 2>/dev/null && cidr=32
    local mask=""
    local full_octets=$((cidr / 8))
    local partial_octet=$((cidr % 8))
    for i in 0 1 2 3; do
        if [ "$i" -lt "$full_octets" ]; then
            mask="${mask}255"
        elif [ "$i" -eq "$full_octets" ] && [ "$partial_octet" -gt 0 ]; then
            mask="${mask}$((256 - (1 << (8 - partial_octet))))"
        else
            mask="${mask}0"
        fi
        [ "$i" -lt 3 ] && mask="${mask}."
    done
    echo "$mask"
}

_DETECTED_NETMASK=$(cidr2netmask "${_PREFIX:-24}")

if [ "$_IS_STATIC" -eq 1 ] && [ -n "$_DETECTED_IP" ] && [ -n "$_DEF_GW" ]; then
    cat > /etc/network/interfaces <<IFACES
# PNetLab bridges (OVF-on-boot). eth0 == primary NIC after net.ifnames=0.
auto lo
iface lo inet loopback

iface eth0 inet manual

# Static management bridge (Preserved from host network configuration)
allow-hotplug pnet0
iface pnet0 inet static
    address $_DETECTED_IP
    netmask $_DETECTED_NETMASK
    gateway $_DEF_GW
    dns-nameservers $_DETECTED_DNS
    pre-up ip link set dev eth0 up
    bridge_ports eth0
    bridge_stp off
IFACES
else
    cat > /etc/network/interfaces <<'IFACES'
# PNetLab bridges (OVF-on-boot). eth0 == primary NIC after net.ifnames=0.
auto lo
iface lo inet loopback

iface eth0 inet manual

# Dynamic DHCP management bridge
allow-hotplug pnet0
iface pnet0 inet manual
    up dhcpcd -b pnet0
    down dhcpcd -k pnet0 || true
    pre-up ip link set dev eth0 up
    bridge_ports eth0
    bridge_stp off
IFACES
fi
# Cloud N -> (N+1)th VM NIC mapping (backlog #7): pnetN bridges to ethN when that NIC exists
# (Cloud1->eth1 = 2nd VM NIC, Cloud2->eth2 = 3rd, ...). bridge_ports stays 'none' so `ifup` never
# fails on a 1-NIC box; a guarded post-up enslaves ethN only when present (absent NIC -> no-op).
for _i in $(seq 1 9); do
cat >> /etc/network/interfaces <<IFACES

auto pnet${_i}
iface pnet${_i} inet manual
    bridge_ports none
    bridge_stp off
    post-up [ -e /sys/class/net/eth${_i} ] && ip link set dev eth${_i} master pnet${_i} up || true
IFACES
done
cat >> /etc/network/interfaces <<'IFACES'

# NAT cloud
auto natmac
iface natmac inet manual
    pre-up ip link add natmac address 00:01:01:01:01:01 type dummy

auto nat0
iface nat0 inet static
    bridge_ports natmac
    bridge_stp off
    address 10.0.137.254
    netmask 255.255.255.0
    post-up ip link set nat0 address 00:aa:aa:aa:aa:aa
    up systemctl --no-block restart udhcpd
IFACES
fi
# Mgmt bridge MAC = the physical NIC (eth0) MAC, not systemd's machine-id-derived one.
# systemd's /usr/lib/systemd/network/99-default.link sets MACAddressPolicy=persistent, which
# gives the pnet0 bridge its OWN stable MAC derived from /etc/machine-id instead of eth0's.
# Consequence: at install, DHCP runs on eth0 (NIC MAC) -> lease X; after the first reboot
# DHCP runs on the pnet0 bridge with the machine-id MAC -> the DHCP server sees a brand-new
# client -> the mgmt IP changes (the one-time .NNN -> .NNN+1 jump users hit post-install).
# Override the policy for pnet0 (sorts before 99-default, so it wins): MACAddressPolicy=none
# leaves the MAC unset, so the kernel ADOPTS eth0's MAC when eth0 is enslaved -> the bridged
# DHCP client presents the SAME MAC the installer used -> same lease/IP. Verified on the UKSM
# kernel (a policy=none bridge adopts its port's MAC; a default bridge does not). .link files
# are applied by systemd-udevd, so this works even though systemd-networkd is disabled below.
mkdir -p /etc/systemd/network
cat > /etc/systemd/network/98-pnet0-mac.link <<'LINK'
[Match]
OriginalName=pnet0

[Link]
MACAddressPolicy=none
LINK
mkdir -p /etc/netplan.disabled
mv -f /etc/netplan/*.yaml /etc/netplan.disabled/ 2>/dev/null || true
# Make the handoff DURABLE: tell cloud-init to stop managing the network, otherwise it regenerates
# /etc/netplan/50-cloud-init.yaml on the next boot and fights ifupdown for eth0 (the pnet0 bridge
# port). With this, ifupdown is the single, deterministic owner across reboots (matches real PNetLab).
cat > /etc/cloud/cloud.cfg.d/99-disable-network-config.cfg <<'CICFG'
network: {config: disabled}
CICFG
rm -f /etc/netplan/*.yaml 2>/dev/null || true
# MASK (not just disable) systemd-networkd so a cloud-init-regenerated netplan
# can't socket-activate it and steal eth0 back from ifupdown on a later boot
# (the usual cause of "pnet0 + all clouds vanished from the modal").
systemctl disable systemd-networkd.socket systemd-networkd >> "$LOG" 2>&1 || true
systemctl mask systemd-networkd.socket systemd-networkd >> "$LOG" 2>&1 || true
# Rebuild the initrd of every installed kernel, after the mask: dracut copies the masked units
# into it. An initrd built before the mask runs systemd-networkd with DHCP on every NIC, and a
# lease that arrives before the switch to the real root stays on eth0, a port of pnet0, as a
# second address with its own default route. This build also takes in the boot splash theme.
update-initramfs -u -k all >> "$LOG" 2>&1 || warn "update-initramfs failed: until the next initramfs rebuild eth0 can come up with its own DHCP address, and the boot splash does not show"
systemctl unmask networking >> "$LOG" 2>&1 || true
systemctl enable networking >> "$LOG" 2>&1 || true
# pnetlab-ovfstartup.service and pnetlab-pnet-bridges.service are package units under
# /lib/systemd/system. Earlier installers wrote a copy of each under /etc/systemd/system, which
# hides the package's unit: an unchanged copy is removed, a file with other content is kept.
drop_installer_unit_copy() { # UNIT SHA256...: the checksums of the copies installers wrote
    local unit="$1" copy="/etc/systemd/system/$1" sum known
    shift
    [ -f "$copy" ] && [ ! -L "$copy" ] && [ -f "/lib/systemd/system/$unit" ] || return 0
    sum="$(sha256sum < "$copy")"
    for known in "$@"; do
        [ "${sum%% *}" = "$known" ] || continue
        # the enable link points at the copy; the enable below makes it again
        systemctl disable "$unit" >> "$LOG" 2>&1 || true
        rm -f -- "$copy"
        log "  removed $copy (the package's unit applies)"
        return 0
    done
    warn "$copy hides the package's unit and was edited on this host: kept"
}
drop_installer_unit_copy pnetlab-ovfstartup.service \
    4132215b0ceef3726e7919dc52b9f4f72db0a3b21efd3070ebf10fd0b9fe82c8 \
    685c27ff0456a66c0a76bb72abd184f1384ed7e9b2432784a2895da3a82cb237
drop_installer_unit_copy pnetlab-pnet-bridges.service \
    e644e36f98117666463eef859a9603d67766b05f34e2991c99cff08b471517d4
systemctl daemon-reload >> "$LOG" 2>&1 || true
systemctl enable pnetlab-ovfstartup.service >> "$LOG" 2>&1 || true
echo "$(dmidecode --string system-uuid 2>/dev/null)" > /opt/ovf/.configured 2>/dev/null || true

# Cloud bridge DEVICES (pnet0..9 + nat0) — created BEFORE ifupdown so the GUI's
# listNetworkTypes() sysfs scan always finds them and the modal always lists the
# clouds, even if the eth0/netplan handoff later fails to address/enslave them.
# Deb ships /opt/ovf/pnet-bridges.sh; this oneshot just runs it early. ovfstartup
# also calls it (belt-and-suspenders for boxes predating this unit).
chmod +x /opt/ovf/pnet-bridges.sh 2>/dev/null || true
systemctl daemon-reload >> "$LOG" 2>&1 || true
systemctl enable pnetlab-pnet-bridges.service >> "$LOG" 2>&1 || true

# Swappiness, dirty-page caps and the XRd inotify limits are package and pnetlab-host-tune
# sysctl files (99-pnetlab-perf.conf, 90-pnetlab-*.conf), applied above.

# ── I/O scheduler: 'none' for virtual/flash-backed disks ─────────────────────
# The appliance's disk is a hypervisor vdisk (virtio-blk / VMware vSCSI) or NVMe,
# where the host/controller already schedules I/O — an in-guest elevator
# (mq-deadline) only adds latency and CPU. Discriminate the SCSI case by VENDOR
# (VMware/QEMU/Hyper-V), NOT by rotational: VMware vdisks report rotational=1, so
# a rotational guard would both misfire here AND is the wrong signal. Vendor match
# leaves bare-metal SATA/SAS (incl. spinning disks) on mq-deadline. virtio-blk is
# always virtual; NVMe already defaults to none (set explicitly for clarity).
cat > /etc/udev/rules.d/60-pnetlab-ioscheduler.rules <<'IOSCHED'
# PNetLab: no-op I/O scheduler for hypervisor/flash-backed virtual disks.
ACTION=="add|change", KERNEL=="vd[a-z]", ATTR{queue/scheduler}="none"
ACTION=="add|change", KERNEL=="nvme[0-9]*n[0-9]*", ATTR{queue/scheduler}="none"
ACTION=="add|change", KERNEL=="sd[a-z]", ATTRS{vendor}=="VMware*", ATTR{queue/scheduler}="none"
ACTION=="add|change", KERNEL=="sd[a-z]", ATTRS{vendor}=="QEMU*",   ATTR{queue/scheduler}="none"
ACTION=="add|change", KERNEL=="sd[a-z]", ATTRS{vendor}=="Msft*",   ATTR{queue/scheduler}="none"
IOSCHED
udevadm control --reload >> "$LOG" 2>&1 || true
udevadm trigger --subsystem-match=block --action=change >> "$LOG" 2>&1 || true


# ── Restart web stack ─────────────────────────────────────────────────────────
# Slice-5 cutover: the web console is the default in-browser console, so Tomcat is
# stripped — stop + disable + mask tomcat9 (frees :8080). guacd + the webd /guac/ lane
# (the RDP lane) stay up. Reversible: `systemctl unmask --now tomcat9` + move the
# parked war from webapps.disabled/ back into webapps/.
# tomcat9 is not packaged for this release, so a fresh host has no unit: act only on
# a host that still carries one.
_tc=$(systemctl list-unit-files --no-legend tomcat9.service 2>/dev/null | awk '{print $2}' || true)
if [ -n "$_tc" ] && [ "$_tc" != masked ]; then
    log "  masking tomcat9 (web console default, Tomcat stripped)"
    systemctl stop tomcat9 >> "$LOG" 2>&1 || true
    systemctl disable tomcat9 >> "$LOG" 2>&1 || true
    systemctl mask tomcat9 >> "$LOG" 2>&1 || warn "tomcat9 mask failed"
fi

# ── Prune desktop/hardware daemons unused by a headless lab appliance ─────────
# Reclaims ~150-250 MB idle RAM + trims boot time (apt-daily-upgrade alone was
# ~49 s of boot blame on the gate). MASK the clearly-inapplicable ones so nothing
# can dbus/socket-activate them back:
#   fwupd         — firmware updater; airgapped VM, no firmware to flash
#   packagekit    — background package mgmt D-Bus service; pnetlab uses apt/dpkg directly
#   ModemManager  — cellular modem manager; no WWAN hardware
#   multipathd    — dm-multipath for SAN; single-vdisk appliance never uses it
# udisks2 is only DISABLED (not masked): pnetlab manages images via qemu-img, not
# udisks, but it is D-Bus-activatable, so disabling stops the boot autostart while
# leaving an on-demand safety valve if some flow ever invokes it.
log "Masking unused desktop/hardware daemons (fwupd/packagekit/ModemManager/multipathd; udisks2 disabled)..."
for _svc in fwupd packagekit ModemManager multipathd; do
    systemctl disable --now "$_svc" >> "$LOG" 2>&1 || true
    systemctl mask "$_svc" >> "$LOG" 2>&1 || true
done
systemctl disable --now udisks2 >> "$LOG" 2>&1 || true
# Periodic apt work, MOTD news and unattended-upgrades are masked by the package, and the
# APT::Periodic policy file is the pnetlab-host-tune item apt-no-auto-upgrade.

# ── Silence systemd 259 OSC 3008 "context" prompt markers ─────────────────────
# Ubuntu 26.04 ships systemd 259, whose /usr/lib/systemd/profile.d/80-systemd-osc-
# context.sh makes bash emit OSC 3008 "Hierarchical Context Signalling" escapes at
# every prompt (session machineid/user/host/bootid/pid/cwd + per-command exit).
# Terminals that don't implement OSC 3008 — SecureCRT, older PuTTY, serial/console
# scrapes, xterm.js — render them as literal garbage on the shell line, e.g.
#   ...;end=<uuid>;exit=failure;status=108;start=<uuid>;...;type=shell;cwd=/root
# Divert the emitter out of the profile.d *.sh glob so no login sources it. Using
# dpkg-divert (not rm/blank) keeps it disabled across any future systemd reinstall.
# Reversible: dpkg-divert --rename --remove /usr/lib/systemd/profile.d/80-systemd-osc-context.sh
_OSC=/usr/lib/systemd/profile.d/80-systemd-osc-context.sh
if [ -e "$_OSC" ] && ! grep -q . < <(dpkg-divert --list "$_OSC" 2>/dev/null); then
    log "Diverting systemd OSC 3008 context prompt emitter (garbles non-OSC-3008 terminals)..."
    dpkg-divert --quiet --rename --divert "${_OSC}.disabled" "$_OSC" >> "$LOG" 2>&1 \
        || warn "osc-context divert failed"
fi

# ── Hostname + FQDN (kills the 15s www-data sudo DNS hang) ─────────────────────
HN=pnetlab
if [ "$PRESERVE_HOST" = 1 ]; then
    HN="$(hostname -s 2>/dev/null || true)"
    [ -n "$HN" ] || HN="$(cut -d. -f1 /etc/hostname 2>/dev/null || true)"
    [ -n "$HN" ] || HN=pnetlab
    log "Keeping the hostname $HN (repair run)."
else
    echo 'pnetlab' > /etc/hostname
    hostname pnetlab 2>/dev/null || true
fi
# sudo canonicalizes the hostname via getaddrinfo(AI_CANONNAME). With a `search <domain>` in
# resolv.conf (VMware-NAT pushes `localdomain`) glibc tries `<host>.<domain>` FIRST; on an
# OFFLINE box that lookup hits systemd-resolved (127.0.0.53) and BLOCKS 3x5s = 15s before
# falling back to the bare name. EVERY www-data `sudo` (node boot, docker, scand) then paid
# 15s. Make the FQDN resolve from FILES (no DNS) for localdomain + any current search domains.
# A search word that is not a domain name is skipped ("." in the systemd-resolved stub file means
# no search domain).
hosts_search_domains() { # localdomain, then every valid search domain once, one per line
    {
        echo localdomain
        sed -n 's/^search[[:space:]]\{1,\}//p' /etc/resolv.conf 2>/dev/null | tr -s '[:space:]' '\n' || true
    } | tr 'A-Z' 'a-z' | sed 's/\.$//' | awk '
        length($0) < 1 || length($0) > 253 || seen[$0]++ { next }
        {
            n = split($0, label, ".")
            for (i = 1; i <= n; i++)
                if (length(label[i]) > 63 || label[i] !~ /^[a-z0-9]([a-z0-9-]*[a-z0-9])?$/) next
            print
        }'
}
hosts_has_name() { # NAME: 0 when /etc/hosts carries it
    awk -v name="$1" '
        BEGIN { name = tolower(name) }
        { sub(/#.*/, ""); for (i = 2; i <= NF; i++) if (tolower($i) == name) found = 1 }
        END { exit !found }' /etc/hosts
}
# An earlier installer took any search word ("search ." too) and wrote "127.0.1.1 HOST.WORD HOST".
# A repair run removes such a line when the name has an empty label ("pnetlab.."). Nothing but that
# exact form for the names it can have used here goes; a file that is not a plain one is left alone.
hosts_drop_bad_lines() {
    local f=/etc/hosts h="$HN" re
    case "$h" in ''|*[!A-Za-z0-9_-]*) h=pnetlab ;; esac
    re="^127\.0\.1\.1 (pnetlab\.([^[:space:]#]*\.)?\.[^[:space:]#]* pnetlab|$h\.([^[:space:]#]*\.)?\.[^[:space:]#]* $h)\$"
    [ -e "$f" ] || [ -L "$f" ] || return 0
    if [ -L "$f" ] || [ ! -f "$f" ]; then
        warn "$f is not a plain file: not checked for lines of an earlier installer"
        return 0
    fi
    LC_ALL=C grep -aqE -- "$re" "$f" || return 0
    if [ "$(stat -c %h -- "$f" 2>/dev/null)" != 1 ]; then
        warn "$f has more than one hard link: the host name lines with an empty label in it are left"
        return 0
    fi
    if LC_ALL=C sed -i -E "/$re/d" "$f" 2>>"$LOG"; then
        log "  Removed the host name lines with an empty label from $f."
    else
        warn "cannot remove the host name lines with an empty label from $f"
    fi
}
if [ "$PRESERVE_HOST" = 1 ]; then hosts_drop_bad_lines; fi
hosts_add() { # LINE: as a line of its own also when the file does not end with a newline
    [ -z "$(tail -c 1 /etc/hosts 2>/dev/null | tr '\0' x)" ] || echo >> /etc/hosts
    printf '%s\n' "$1" >> /etc/hosts
}
while IFS= read -r d; do
    hosts_has_name "$HN.$d" || hosts_add "127.0.1.1 $HN.$d $HN"
done < <(hosts_search_domains)

# Belt-and-suspenders for the store's phone-home removal: null-route the (now-disabled) pnetlab.com
# center/telemetry hosts server-side. The store already refuses them at Query::make() + points all
# APP_* at disabled.invalid; this catches any server-side literal reference too.
for _h in user.pnetlab.com authen.pnetlab.com uploader.pnetlab.com admin.pnetlab.com cloud.pnetlab.com; do
    grep -qiE "[[:space:]]${_h}([[:space:]]|\$)" /etc/hosts || hosts_add "127.0.0.1 ${_h}"
done

# ── Cisco IOU license (iourc) ─────────────────────────────────────────────────
# IOU is host-locked to hostid+hostname, so a fixed/shipped iourc is wrong on every other box ->
# IOL nodes fail the license check and die at boot. Generate the correct iourc for THIS host with
# the py3 keygen (stock CiscoIOUKeygen.py is python2 and crashes on python3). It deliberately does
# NOT add the xml.cisco.com phone-home null-route.
# ORDER MATTERS: run this AFTER the /etc/hosts FQDN block above. The keygen's hostid is IP-derived
# (glibc gethostid -> gethostbyname(hostname)); without the `127.0.1.1 pnetlab` line the bare
# hostname resolves to the transient DHCP mgmt IP, baking a key tied to an address that changes on
# the first ovf boot -> the stable runtime hostid (127.0.1.1) never matches. With the line present,
# hostid is the permanent 127.0.1.1 regardless of the mgmt IP, so the key stays valid after reboot.
if [ "$PRESERVE_HOST" = 1 ] && [ -s /opt/unetlab/addons/iol/bin/iourc ]; then
    log "  Keeping the existing Cisco IOU license (iourc) (repair run)."
elif [ -f /opt/unetlab/addons/iol/bin/CiscoIOUKeygen3.py ]; then
    chmod 0755 /opt/unetlab/addons/iol/bin/CiscoIOUKeygen3.py 2>/dev/null || true
    if python3 /opt/unetlab/addons/iol/bin/CiscoIOUKeygen3.py >>"$LOG" 2>&1; then
        chmod 0644 /opt/unetlab/addons/iol/bin/iourc 2>/dev/null || true
        log "  Generated Cisco IOU license (iourc) for host '$(hostname)' (hostid $(hostid))"
    else
        warn "  CiscoIOUKeygen3.py failed — IOL nodes will not be licensed"
    fi
fi

# ── Verification ──────────────────────────────────────────────────────────────
log ""
log "=== Verification ==="
# Every initrd of an installed kernel carries no systemd-networkd, or a masked one. A host
# without dracut passes: only dracut's initrd has networkd.
initrd_networkd_off() {
    local k list n=0
    command -v dracut >/dev/null || return 0
    for k in /boot/vmlinuz-*; do
        [ -f "/boot/initrd.img-${k#/boot/vmlinuz-}" ] || continue
        list="$(lsinitrd "/boot/initrd.img-${k#/boot/vmlinuz-}")" || return 1
        n=$((n + 1))
        grep -q 'usr/lib/systemd/systemd-networkd$' <<< "$list" || continue
        grep -Eq 'etc/systemd/system/systemd-networkd\.service -> .*/dev/null$' <<< "$list" || return 1
    done
    [ "$n" -gt 0 ]
}
check() { local d="$1" c="$2" e="$3" r; r=$(eval "$c" 2>/dev/null || true)
    grep -q "$e" <<< "$r" && log "  OK  $d" || warn "FAIL $d (got: ${r:0:60})"; }
# Store is retired (item C6, store decommission): /store/ must be denied in
# its entirety (no more /store/public/ exception) and /login/ (the engine-
# native login) is the thing that must serve now.
check "store .env blocked"     "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/store/.env" "40"
check "store/ denied"          "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/store/" "40"
check "login/ serves"          "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/login/" "200"
check "dir listing off"        "curl -sk https://127.0.0.1/themes/ | grep -qi 'Index of' && echo on || echo off" "off"
# HTTP/2 sends header names in lower case: compare case-insensitively.
check "nosniff header"         "curl -sk -D - -o /dev/null https://127.0.0.1/login/ | tr -d '\r' | tr 'A-Z' 'a-z'" "^x-content-type-options: nosniff"
check "http2 on 443 (ALPN h2)"  "curl -sk --http2 -o /dev/null -w '%{http_version}' https://127.0.0.1/login/" "^2"
check "webd holds 443 and 80"  "webd_holds_web_ports && echo ok"               "ok"
check "guacd 1.6.0"            "/usr/local/sbin/guacd -v 2>&1 | head -1"       "1.6.0"
check "default qemu runs"      "/opt/qemu/bin/qemu-system-x86_64 --version"       "QEMU emulator version"
check "qemu default is stock"  "readlink /opt/qemu"                                "^qemu-[1-9][0-9]*\.[0-9]"
# the legacy zoo arrives via core-assets, not this installer: check it only when present
check "legacy qemu loads"      "[ -e /opt/qemu-5.2.0 ] && /opt/qemu-5.2.0/bin/qemu-system-x86_64 --version || echo zoo-absent" "5.2\|zoo-absent"
check "sudoers grant retired (B7)" "test -f /etc/sudoers.d/unetlab && echo present || echo absent" "absent"
check "templates a+rX"         "stat -c '%A' $HTML/templates"                  "r-x"
# Engine database checks: read as www-data, the file's owner.
check "engine database owner"  "stat -c '%U:%G %a' /var/lib/pnetlab/db/pnetlab.db" "^www-data:www-data 640$"
check "engine database schema" "/usr/sbin/pnetlab-ctl db check -file /var/lib/pnetlab/db/pnetlab.db && echo ok" "ok"
check "admin user exists"      "runuser -u www-data -- sqlite3 /var/lib/pnetlab/db/pnetlab.db \"SELECT username FROM users WHERE username='admin'\"" "admin"
check "ctrl_version = pnetlab-webd --version" "w=\$(/usr/sbin/pnetlab-webd --version 2>/dev/null); r=\$(runuser -u www-data -- sqlite3 /var/lib/pnetlab/db/pnetlab.db \"SELECT control_value FROM control WHERE control_name='ctrl_version'\"); [ -n \"\$w\" ] && [ \"\$r\" = \"\$w\" ] && echo match || echo \"mismatch \$r vs \$w\"" "^match"
check "pnetlab configured"     "dpkg -s pnetlab-go 2>/dev/null | grep Status"     "ok installed"
check "www-data sudo revoked (B7)" "sudo -ln -U www-data 2>&1 | grep -q 'not allowed' && echo revoked || echo granted" "revoked"
check "sudo FQDN (no DNS hang)" "hosts_has_name '${HN}.localdomain' && echo ok" "ok"
check "top works (procps)"     "top -bn1 -w512 >/dev/null 2>&1 && echo ok"     "ok"
check "login->whoami 200"      "curl -s -c '$WORK_TMP/verify-cookies' -X POST http://127.0.0.1:8024/api/auth -H 'Content-Type: application/json' -d '{\"username\":\"admin\",\"password\":\"pnet\"}' >/dev/null; curl -s -b '$WORK_TMP/verify-cookies' http://127.0.0.1:8024/api/auth" "User has been loaded"
# Store is retired (item C6, store decommission): the store deployment/
# runtime-dir/scand/login/menu/devices checks above (Laravel-specific) are
# obsolete and removed. The bare-host redirect now lands on /main/, not the
# store menu.
check "/ routes to main"       "curl -s -o /dev/null -w '%{url_effective}' -L http://127.0.0.1:8024/" "main/"
check "net hang hardening"     "test -f /etc/systemd/system/networking.service.d/10-timeout.conf && grep -c 'systemctl --no-block restart udhcpd' /etc/network/interfaces" "1"
check "iol tmp group unl"      "stat -c '%G' /opt/unetlab/tmp"                 "unl"
check "no xml.cisco.com route" "grep -c 'xml.cisco.com' /etc/hosts || echo 0"  "0"
check "apt state clean"        "apt-get check 2>&1 && echo clean"              "clean"
# session-4 bakes: theme, ovf-on-boot, backend tuning. The store's phone-home
# guards (domain.php/Query.php), .env APP_DEBUG, green-theme-wired-into-blade,
# and "Download Labs hidden" checks are all Laravel-store-specific and are
# now obsolete — the store is retired (item C6, store decommission).
check "chinese lang removed"    "test ! -d $HTML/language/China && ls $HTML/language" "English"
check "ishare2 www-data owned"  "stat -c '%U' $HTML/ishare2"                    "www-data"
check "iol iourc valid for host" "python3 $HTML/../addons/iol/bin/CiscoIOUKeygen3.py --print 2>/dev/null | grep -oE '[0-9a-f]{16}' | grep -qFf - /opt/unetlab/addons/iol/bin/iourc && echo ok" "ok"
check "https (clipboard ctx)"   "test -f /etc/pnetlab/tls/pnetlab.crt && curl -k -s -o /dev/null -w '%{http_code}' https://127.0.0.1/ | grep -qE '200|301|302' && echo ok" "ok"
check "http :80 -> https"       "curl -s -o /dev/null -w '%{http_code} %{redirect_url}' http://127.0.0.1/login/" "^301 https://127.0.0.1/login/$"
check "docker tmpl ram 1024"     "grep -hE '^ram:' $HTML/templates/intel/docker.yml $HTML/templates/amd/docker.yml | grep -c 1024" "2"
check "merged device cfg scripts" "ls $HTML/../config_scripts/config_srlinux.py $HTML/../config_scripts/config_ceos.py >/dev/null 2>&1 && echo ok" "ok"
check "ceos provisioner ready"   "test -x $HTML/../config_scripts/ceos_provision.sh && grep -q 'ceos_provision.sh' $HTML/../config_scripts/docker_image_watcher.sh && echo ok" "ok"
check "iou_import present"       "test -x $HTML/../scripts/iou_import && echo ok" "ok"
check "iol initial-config = 1"   "grep -A2 '^Initial_startup_config:' $HTML/templates/device/iol.yml | grep -c 'value: 1'" "1"
check "c8000vcm deps complete"   "test -f $HTML/templates/intel/c8000vcm.yml -a -f $HTML/../config_scripts/config_c8000vcm.py -a -f $HTML/../config_scripts/prep_c8000vcm.sh && command -v mkisofs >/dev/null && python3 -c 'import pexpect' && echo ok" "ok"
check "ovfstartup svc enabled"  "systemctl is-enabled pnetlab-ovfstartup.service 2>/dev/null" "enabled"
check "legacy ovf svc absent"   "test -e /etc/systemd/system/ovfstartup.service && echo present || echo absent" "absent"
check "host-tune applied"       "pnetlab-host-tune plan 2>&1" "^host-tune: nothing to do$"
check "package files intact"    "dpkg --verify pnetlab-go 2>&1 | wc -l" "^0$"
check "net.ifnames=0 (grub)"    "grep -q 'net.ifnames=0' /etc/default/grub && echo ok" "ok"
check "nat0 + pnet0 in ifaces"  "grep -cE '^auto nat0|^allow-hotplug pnet0' /etc/network/interfaces" "2"
check "pnet0 mac=NIC (.link)"   "grep -q 'MACAddressPolicy=none' /etc/systemd/network/98-pnet0-mac.link 2>/dev/null && echo ok" "ok"
check "cloud NIC enslave (9)"   "grep -c 'master pnet' /etc/network/interfaces"                "9"
check "netplan handed off"      "ls /etc/netplan/*.yaml 2>/dev/null | wc -l"    "0"
check "cloud-init net disabled" "grep -hq 'config: disabled' /etc/cloud/cloud.cfg.d/99-disable-network-config.cfg && echo ok" "ok"
check "networkd masked"         "systemctl is-enabled systemd-networkd 2>/dev/null" "masked"
check "networkd masked (initrd)" "initrd_networkd_off && echo ok" "^ok$"
check "pnet-bridges script"     "test -x /opt/ovf/pnet-bridges.sh && echo ok" "ok"
check "pnet-bridges svc enabled" "systemctl is-enabled pnetlab-pnet-bridges.service 2>/dev/null" "enabled"
check "ovfstartup calls bridges" "grep -c 'pnet-bridges.sh' /opt/ovf/ovfstartup.sh" "1"
check "net.ifnames=0 (grub.cfg)" "grep -q 'net.ifnames=0' /boot/grub/grub.cfg && echo ok" "ok"
check "xrd inotify tuned"       "sysctl -n fs.inotify.max_user_instances"       "64000"
check "xrd config_script"       "test -x /opt/unetlab/config_scripts/config_xrd.py && echo ok" "ok"
check "xrd prep_script"         "test -x /opt/unetlab/config_scripts/prep_xrd.sh && echo ok"   "ok"
check "xrd firstboot.cfg"       "test -f /opt/unetlab/addons/docker/XRD/firstboot.cfg && echo ok" "ok"
check "docker-img watcher svc"  "systemctl is-enabled pnetlab-docker-image-watcher.service"   "enabled"
check "docker console bridge"   "test -x /opt/unetlab/wrappers/docker_console.sh -a -f /opt/unetlab/wrappers/docker_console.py && echo ok" "ok"
check "vios cfg-export hardened" "grep -c 'ANY exec prompt' /opt/unetlab/config_scripts/config_vios.py" "1"
check "vpcs icon = svg"         "grep -h '^icon:' /opt/unetlab/html/templates/intel/vpcs.yml" "icon: PC-2D-Desktop-Generic-S.svg"
check "pnetlab.com null-route"  "grep -c 'user.pnetlab.com' /etc/hosts"         "1"
# web-console (telnet and vnc lanes; opt-in alongside Guacamole)
check "webconsole frontend"     "test -f $HTML/console/console.html && echo ok" "ok"
check "captures aggregator"     "test -f $HTML/console/captures.html && echo ok" "ok"
check "webconsole xterm vendored" "test -f $HTML/console/vendor/xterm.js && echo ok" "ok"
check "webconsole novnc vendored" "test -f $HTML/console/vendor/novnc/core/rfb.js && echo ok" "ok"
check "shell lane active"       "systemctl is-active pnet-shell-lane.service" "active"
check "shell lane socket"       "stat -c '%F %U:%G %a' /run/pnet-shell-lane/shell.sock 2>/dev/null || echo none" "socket pnet-shell:www-data 660"
check "shell lane socket dir"   "stat -c '%F %U:%G %a' /run/pnet-shell-lane 2>/dev/null || echo none" "directory root:www-data 750"
check "shell lane no tcp :8023" "ss -ltnH 'sport = :8023' 2>/dev/null | grep -q . && echo listening || echo free" "free"
# The console lanes are webd routes on 443: a GET without an upgrade answers 426, the
# http lane without a grant 401.
check "shell lane on 443"       "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/shell/" "426"
check "http console on 443"     "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/console/http/x/" "401"
check "http grant store dir"    "test -d /dev/shm/pnet-http-tokens && echo ok" "ok"
check "token janitor timer"     "systemctl is-active pnet-token-janitor.timer"  "active"
check "telnet lane on 443"      "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/telnet/x" "426"
check "vnc lane on 443"         "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/vnc/x" "426"
check "webconsole quickbar"     "grep -c 'action-openconsole-all' $HTML/themes/default/index.html" "1"
# web-console rdp lane ( pnetlab-webd /guac/ -> guacd, no Tomcat, no Node)
check "webconsole guac vendored"  "test -f $HTML/console/vendor/guacamole/guacamole-common.min.js && echo ok" "ok"
check "rdp lane enabled (html)"   "grep -c 'guacamole-common.min.js' $HTML/console/console.html" "1"
check "guac.env key 32 bytes"     "awk -F= '/^GUAC_CRYPT_KEY=/{print length(\$2)}' /etc/pnet-webconsole/guac.env" "32"
check "rdp lane on 443"           "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/guac/x" "426"
# lab-state push server (live topology node status over wss /labstate/)
check "webd (labstate) active"    "systemctl is-active pnetlab-webd.service" "active"
check "webd (labstate) on 8024"   "ss -ltn 2>/dev/null | grep 127.0.0.1:8024 || echo none" "8024"
check "labstate on 443"           "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/labstate/" "426"
check "labstate client wired"     "grep -c 'islands/js/lab-shell\.' $HTML/themes/default/index.html" "1"

# Last package step: drop apt's downloaded-package cache (the updater's
# rollback cache under /var/cache/pnetlab/debs is not touched).

if [ -f "$SCRIPT_DIR/Azam/Customization/scripts/install-azam-skins.py" ]; then
    python3 "$SCRIPT_DIR/Azam/Customization/scripts/install-azam-skins.py" --apply >> "$LOG" 2>&1 || warn "Azam/Customization/scripts/install-azam-skins.py reported warnings"
fi
if [ -f "$SCRIPT_DIR/Azam/eve-pnet/apply-eve-pnet.sh" ]; then
    bash "$SCRIPT_DIR/Azam/eve-pnet/apply-eve-pnet.sh" >> "$LOG" 2>&1 || warn "Azam/eve-pnet/apply-eve-pnet.sh reported warnings"
fi

apt-get clean >> "$LOG" 2>&1 || warn "apt-get clean failed"

date -u +%Y-%m-%dT%H:%M:%SZ >"$INSTALL_COMPLETE_MARK" || die "cannot write $INSTALL_COMPLETE_MARK: the install finished, but until this file exists a new installer run treats this host as fresh. Create it (sudo touch $INSTALL_COMPLETE_MARK) before running the installer again."
finish_progress
log ""
log "=== Installation complete ==="
log "Updates: $(update_hint)"
log "This installer is for fresh hosts: run on this host again, it refuses (--force-reinstall repairs)."
log "Reboot recommended to activate the installed kernel."
log "After reboot, browse to https://<machine-ip>  (login: admin / pnet, offline mode)."
log "Reboot also activates net.ifnames=0 (NIC->eth0) + pnetlab-ovfstartup.service, which builds"
log "pnet0 (mgmt) + pnet1..9 (cloud) + nat0 (NAT cloud, udhcpd + MASQUERADE). pnet0 now adopts the"
log "eth0 NIC MAC (98-pnet0-mac.link), so the mgmt IP is PRESERVED across the bridge handoff."
log "Cloud1->eth1 (2nd VM NIC), Cloud2->eth2, ... map"
log "automatically when those NICs exist (guarded post-up; 1-NIC boxes still boot)."
log "Full log: $LOG"

if [ "$DO_REBOOT" = "1" ]; then
    log "Rebooting in 5 seconds (pass --no-reboot to skip)..."
    sleep 5
    reboot
fi

#!/usr/bin/env bash
# MedChain hospital installer for macOS and Linux, native: one command sets up this computer as one hospital,
# with no Docker and no Python needed.
#
#   curl -fsSL https://raw.githubusercontent.com/Denimworld12/Hospital-Chain/<release>/deploy/install/install-native.sh \
#     | MEDCHAIN_HUB=100.101.1.99 bash
#
# The same steps and the same answers as install.sh (which runs the node in Docker instead, and stays the
# alternative): it assumes Tailscale is installed and this computer is on the organiser's tailnet; checks that,
# the hub and disk space, and says how to fix what is missing; asks for the hospital's name and the join code;
# finds this computer's Tailscale address itself; downloads this release's self-contained node for this computer
# (packaging/bundle/: it brings its own Python), checks it against the release's SHA256SUMS, enrolls with it, and
# starts the hospital in the background: a launchd agent on macOS, a systemd user service on Linux, so it starts
# again when you log in. Its keys are made here and stay here.
#
# Safe to run again: an enrolled computer is not enrolled twice; it refreshes its address and facts, installs
# this release's node if it has not yet, and (re)starts the hospital. It never prints a secret.
#
# Optional settings (environment): MEDCHAIN_HUB, MEDCHAIN_DIR (default ~/MedChain), MEDCHAIN_PORT (8000),
# MEDCHAIN_VERSION (the release to install; default this installer's), MEDCHAIN_BUNDLE (a downloaded bundle
# archive, or an unpacked bundle folder such as /opt/medchain-node from the .deb, instead of downloading one),
# MEDCHAIN_SERVICE (auto, launchd, systemd or none: none runs it in the background without a service).
# MEDCHAIN_DISPLAY_NAME and MEDCHAIN_JOIN_CODE, if set, are used instead of asking (unattended runs).
#
# Exit codes, as install.sh: 0 the hub placed the hospital ("Done"); 1 something failed (it says what, and what to
# do), including a hospital whose program stopped right after starting; 2 started, but not connected yet: the
# hospital runs and keeps trying, but the hub has not placed it (it prints the hospital's own reason).

set -u

INSTALLER_VERSION=1.1.0
VERSION=${MEDCHAIN_VERSION:-v$INSTALLER_VERSION}
RELEASES=${MEDCHAIN_RELEASES:-https://github.com/Denimworld12/Hospital-Chain/releases/download}
DIR=${MEDCHAIN_DIR:-$HOME/MedChain}
PORT=${MEDCHAIN_PORT:-8000}
DIRECTORY_PORT=8100
NEED_GB=3
REGISTER_TRIES=${MEDCHAIN_REGISTER_TRIES:-20}  # x 3 s: how long to wait for the hub to place the hospital
NOT_CONNECTED=2  # exit code: the hospital runs, but the hub has not placed it yet
LABEL=org.medchain.node  # the launchd agent's label; the systemd user unit is medchain-node.service
UNIT=medchain-node.service

ok() { printf '  [ok] %s\n' "$1"; }
CREATED_DIR=""
WORK=""
problem() {
  # a half-done download goes, and a folder this run created and left empty goes again, so "nothing has been
  # changed" stays true
  [ -n "$WORK" ] && rm -rf "$WORK"
  [ -n "$CREATED_DIR" ] && { rmdir "$DIR/program" 2>/dev/null; rmdir "$DIR" 2>/dev/null; }
  printf '\n  [!] %s\n      What to do: %s\n\n  %s\n' "$1" "$2" \
    "${3:-Fix that, then run the same command again. Nothing has been changed on this computer.}" >&2
  exit 1
}
# node/enroll.py's normalize_code: 20 letters and digits from its alphabet, any dashes or spaces dropped
valid_code() {
  local raw
  raw=$(printf '%s' "$1" | tr -cd 'A-Za-z0-9' | tr 'a-z' 'A-Z')
  [ "${#raw}" -eq 20 ] && [ -z "$(printf '%s' "$raw" | tr -d 'ABCDEFGHJKMNPQRSTVWXYZ23456789')" ]
}
# read from the terminal even when this script itself arrives on stdin (curl ... | bash)
ask() { local reply; IFS= read -r -p "$1" reply </dev/tty || reply=""; printf '%s' "$reply"; }
ask_hidden() { local reply; IFS= read -r -s -p "$1" reply </dev/tty || reply=""; printf '\n' >/dev/tty; printf '%s' "$reply"; }
sha256_of() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | awk '{print $1}'; }
# a.b(.c) >= x.y: version_at_least 14.2.1 14
version_at_least() { awk -v have="$1" -v need="$2" 'BEGIN { split(have, h, "."); split(need, n, ".");
  exit !((h[1] + 0 > n[1] + 0) || (h[1] + 0 == n[1] + 0 && h[2] + 0 >= n[2] + 0)) }'; }

printf '\nMedChain hospital installer %s (native)\n-------------------------------------------\n' "$INSTALLER_VERSION"

# ---- 1. This computer: which MedChain program it runs --------------------------------------------
OS_KIND=$(uname -s)
ARCH=$(uname -m)
case "$OS_KIND" in
  Darwin)
    # a Terminal running under Rosetta reports x86_64 on an Apple Silicon Mac: the native program is the arm64 one
    [ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" = 1 ] && ARCH=arm64
    MAC_VERSION=$(sw_vers -productVersion 2>/dev/null)
    case "$ARCH" in
      arm64) TARGET=macos-arm64; NEED_MAC=14 ;;
      x86_64) TARGET=macos-x64; NEED_MAC=13 ;;
      *) problem "This Mac's processor ($ARCH) has no MedChain program." "Use the Docker installer (install.sh) instead." ;;
    esac
    version_at_least "${MAC_VERSION:-0}" "$NEED_MAC" ||
      problem "MedChain needs macOS $NEED_MAC or newer on this Mac; it has macOS ${MAC_VERSION:-unknown}." \
              "Update macOS (Apple menu > System Settings > General > Software Update), or use the Docker installer (install.sh)."
    ;;
  Linux)
    case "$ARCH" in
      x86_64 | amd64) TARGET=linux-x64 ;;
      aarch64 | arm64) TARGET=linux-arm64 ;;
      *) problem "This computer's processor ($ARCH) has no MedChain program." "Use the Docker installer (install.sh) instead." ;;
    esac
    # the bundle's libraries (torch, onnxruntime) are built for glibc 2.28 or newer
    GLIBC=$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{print $2}')
    [ -n "$GLIBC" ] && version_at_least "$GLIBC" 2.28 ||
      problem "MedChain needs a Linux with glibc 2.28 or newer (Ubuntu 20.04, Debian 10, RHEL 8 or later); this one has ${GLIBC:-no glibc}." \
              "Use a newer Linux, or the Docker installer (install.sh)."
    ;;
  *) problem "This installer is for macOS and Linux; this computer runs $OS_KIND." "On Windows, use install-native.ps1." ;;
esac
for tool in curl tar awk; do
  command -v "$tool" >/dev/null 2>&1 || problem "This computer has no '$tool' command, which the installer needs." "Install it with your package manager, then run the same command again."
done
ok "This computer takes the $TARGET MedChain program"

# ---- 2. Tailscale, logged in -------------------------------------------------------------------
TS=$(command -v tailscale || true)
[ -z "$TS" ] && [ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ] && TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
[ -n "$TS" ] || problem "Tailscale is not installed." "Install it from https://tailscale.com/download , sign in, and accept the organiser's invite."
TS_IP=$("$TS" ip -4 2>/dev/null | head -n 1)
[ -n "$TS_IP" ] ||
  problem "Tailscale is not connected." "Open Tailscale (menu bar on a Mac), log in or connect, and make sure you accepted the organiser's invite."
# this computer's MagicDNS name: the first DNSName in the status (Self comes before the peers)
TS_NAME=$("$TS" status --json 2>/dev/null | sed -n 's/.*"DNSName": *"\([^"]*\)".*/\1/p' | head -n 1)
TS_NAME=${TS_NAME%.}
DEVICE=${TS_NAME:-$(hostname)}
ok "Tailscale is connected: this computer is $TS_IP ($DEVICE)"

# ---- 3. The hub, reachable over the tailnet ----------------------------------------------------
HUB=${MEDCHAIN_HUB:-}
[ -n "$HUB" ] || HUB=$(ask "The organiser's hub address (their Tailscale IP, e.g. 100.101.1.99): ")
HUB=$(printf '%s' "$HUB" | tr -d '[:space:]')
[ -n "$HUB" ] || problem "No hub address given." "Ask the organiser for their hub address (a 100.x.y.z Tailscale IP)."
case "$HUB" in *:*) HUB_HOST=${HUB%:*}; HUB_PORT=${HUB##*:} ;; *) HUB_HOST=$HUB; HUB_PORT=$DIRECTORY_PORT ;; esac
HEALTH=$(curl -sk --max-time 6 "https://$HUB_HOST:$HUB_PORT/health" 2>/dev/null </dev/null)
printf '%s' "$HEALTH" | grep -q '"directory"' ||
  problem "The organiser's hub at $HUB_HOST:$HUB_PORT does not answer." \
          "Check the address with the organiser, that their hub is running, and that their computer shows as connected in your Tailscale menu. A work VPN can block Tailscale: disconnect it."
ok "The hub at $HUB_HOST:$HUB_PORT answers"
# how long a join code lasts on this hub, in words: its /health says (a hub from before v1.1.1 does not)
CODE_TTL=$(printf '%s' "$HEALTH" | sed -n 's/.*"code_ttl_minutes": *\([0-9][0-9]*\).*/\1/p')
if [ -z "$CODE_TTL" ]; then CODE_LASTS="a limited time"
elif [ $((CODE_TTL % 60)) -eq 0 ] && [ "$CODE_TTL" -ge 60 ]; then
  CODE_LASTS="$((CODE_TTL / 60)) hour"; [ "$CODE_TTL" -gt 60 ] && CODE_LASTS="${CODE_LASTS}s"
else
  CODE_LASTS="$CODE_TTL minute"; [ "$CODE_TTL" -gt 1 ] && CODE_LASTS="${CODE_LASTS}s"
fi

# ---- 4. Disk space -----------------------------------------------------------------------------
[ -d "$DIR" ] || CREATED_DIR=1
mkdir -p "$DIR" || problem "Cannot create $DIR." "Set MEDCHAIN_DIR to a folder you can write to."
FREE_KB=$(df -Pk "$DIR" | awk 'NR==2 {print $4}')
[ "${FREE_KB:-0}" -ge $((NEED_GB * 1024 * 1024)) ] ||
  problem "Only $((FREE_KB / 1024 / 1024)) GB free where $DIR is; the hospital needs about $NEED_GB GB." \
          "Free some space, or set MEDCHAIN_DIR to a folder on another disk."
ok "$((FREE_KB / 1024 / 1024)) GB free"

# ---- 5. Enrolled already? If not: the hospital's name and the join code, checked before the download ----
ENV_FILE="$DIR/.env"
NODE_ID=$(sed -n 's/^NODE_ID=//p' "$ENV_FILE" 2>/dev/null | head -n 1)
RERUN=""
if [ -n "$NODE_ID" ] && [ -f "$DIR/pki/$NODE_ID/tls.crt" ]; then
  RERUN=1
  ok "This computer is already enrolled ($NODE_ID); keeping its keys"
else
  printf '\nEnrolling this computer. The organiser gives you a join code (it works once, for %s after they make it).\n' "$CODE_LASTS"
  NAME=${MEDCHAIN_DISPLAY_NAME:-}
  CODE=${MEDCHAIN_JOIN_CODE:-}
  if [ -n "$NAME" ] && { [ "${#NAME}" -lt 2 ] || [ "${#NAME}" -gt 60 ]; }; then
    problem "The hospital name in MEDCHAIN_DISPLAY_NAME must be 2 to 60 characters." \
            "Set MEDCHAIN_DISPLAY_NAME to the hospital's name, then run the same command again."
  fi
  while [ "${#NAME}" -lt 2 ] || [ "${#NAME}" -gt 60 ]; do
    ( : </dev/tty ) 2>/dev/null || problem "No hospital name given." "Set MEDCHAIN_DISPLAY_NAME, or run it in a terminal and type the name."
    NAME=$(ask "Your hospital's name, as the dashboard should show it (2 to 60 characters): ")
  done
  [ -n "$CODE" ] || CODE=$(ask_hidden "The join code (like ABCD-EFGH-JKMN-PQRS-TVWX; hidden as you type): ")
  [ -n "$CODE" ] || problem "No join code given." "Set MEDCHAIN_JOIN_CODE to the code the organiser gave you (or type it when asked), then run the same command again."
  valid_code "$CODE" ||
    problem "That is not a join code: a join code is 20 letters and digits in groups of four, like ABCD-EFGH-JKMN-PQRS-TVWX." \
            "Check it with the organiser (or ask for a new one), then run the same command again."
fi

# ---- 6. The MedChain program for this computer -----------------------------------------------------
# kept in $DIR/program/<release>/medchain-node; a release already there is not downloaded again
ARCHIVE="medchain-node-$VERSION-$TARGET.tar.gz"
PROGRAM="$DIR/program/$VERSION/medchain-node"
BUNDLE=${MEDCHAIN_BUNDLE:-}
OLD_RELEASES=""
if [ -n "$BUNDLE" ] && [ -d "$BUNDLE" ]; then
  [ -x "$BUNDLE/medchain-node" ] || problem "$BUNDLE is not a MedChain program folder (it has no medchain-node)." \
                                            "Set MEDCHAIN_BUNDLE to the unpacked folder (the .deb installs it at /opt/medchain-node), or to the downloaded $ARCHIVE."
  PROGRAM=$BUNDLE
  ok "Using the MedChain program in $PROGRAM"
elif [ -x "$PROGRAM/medchain-node" ] && [ -f "$PROGRAM/app/BUNDLE.json" ] && [ -z "$BUNDLE" ]; then
  ok "The MedChain program $VERSION is already on this computer"
else
  mkdir -p "$DIR/program" || problem "Cannot write to $DIR/program." "Set MEDCHAIN_DIR to a folder you can write to."
  WORK=$(mktemp -d "$DIR/program/.download.XXXXXX") || problem "Cannot write to $DIR/program." "Set MEDCHAIN_DIR to a folder you can write to."
  trap 'rm -rf "$WORK"' EXIT
  if [ -n "$BUNDLE" ]; then
    [ -f "$BUNDLE" ] || problem "MEDCHAIN_BUNDLE names $BUNDLE, which does not exist." "Set it to the downloaded $ARCHIVE, or unset it to download it."
    cp "$BUNDLE" "$WORK/bundle.tar.gz" || problem "Cannot copy $BUNDLE." "Check the file, then run the same command again."
    SUMS="$(dirname "$BUNDLE")/SHA256SUMS"
    ARCHIVE=$(basename "$BUNDLE")
    [ -f "$SUMS" ] && cp "$SUMS" "$WORK/SHA256SUMS"
  else
    case "$RELEASES" in
      https://*) ;;
      *) problem "MEDCHAIN_RELEASES is $RELEASES: the MedChain program is downloaded only over https." "Set it to an https:// address, or unset it." ;;
    esac
    printf '\nDownloading the MedChain program (%s, %s)...\n' "$VERSION" "$TARGET"
    curl --proto '=https' --proto-redir '=https' -fL --retry 3 --progress-bar -o "$WORK/bundle.tar.gz" "$RELEASES/$VERSION/$ARCHIVE" </dev/null ||
      problem "Could not download the MedChain program ($RELEASES/$VERSION/$ARCHIVE)." \
              "Check the internet connection. If the address is not found, release $VERSION has no MedChain program for this computer: ask the organiser, or use the Docker installer (install.sh)."
    curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 -o "$WORK/SHA256SUMS" "$RELEASES/$VERSION/SHA256SUMS" </dev/null ||
      problem "Could not download the release's checksums ($RELEASES/$VERSION/SHA256SUMS)." \
              "Check the internet connection, then run the same command again."
  fi
  # the archive must be exactly the one the release lists
  if [ -f "$WORK/SHA256SUMS" ]; then
    WANT=$(awk -v f="$ARCHIVE" '$2 == f || $2 == "*" f {print $1}' "$WORK/SHA256SUMS" | head -n 1)
    [ -n "$WANT" ] || problem "The release's SHA256SUMS does not list $ARCHIVE." "Ask the organiser; do not use this download."
    [ "$(sha256_of "$WORK/bundle.tar.gz")" = "$WANT" ] ||
      problem "The downloaded MedChain program does not match the release's checksum: it is damaged or not the real one." \
              "Run the same command again. If it says this again, tell the organiser; do not use this download."
    ok "The download matches the release's checksum"
  else
    printf '  (no SHA256SUMS beside %s: it is not checked)\n' "$BUNDLE"
  fi
  mkdir -p "$WORK/unpacked" && tar -xzf "$WORK/bundle.tar.gz" -C "$WORK/unpacked" </dev/null &&
    [ -x "$WORK/unpacked/medchain-node/medchain-node" ] ||
    problem "The MedChain program could not be unpacked." "Check the free space in $DIR, then run the same command again."
  "$WORK/unpacked/medchain-node/medchain-node" version </dev/null >/dev/null 2>&1 ||
    problem "The MedChain program does not run on this computer." \
            "Send the organiser the output of: \"$WORK/unpacked/medchain-node/medchain-node\" version . Meanwhile the Docker installer (install.sh) works." \
            "Nothing has been changed on this computer; the hospital's previous program is still in place."
  # the releases already here stay until this one is running (see step 10); one that fails puts the hospital back on one of them
  for old in "$DIR"/program/*/; do
    [ -d "$old" ] && [ "${old%/}" != "$DIR/program/$VERSION" ] && OLD_RELEASES="$OLD_RELEASES${old%/}
"
  done
  rm -rf "$DIR/program/$VERSION" && mkdir -p "$DIR/program/$VERSION" &&
    mv "$WORK/unpacked/medchain-node" "$PROGRAM" ||
    problem "The MedChain program could not be put in $DIR/program." "Check the free space in $DIR, then run the same command again."
  rm -rf "$WORK"
  WORK=""
  trap - EXIT
  ok "The MedChain program $VERSION is in $PROGRAM"
fi
NODE="$PROGRAM/medchain-node"
"$NODE" version </dev/null >/dev/null 2>&1 ||
  problem "The MedChain program does not run on this computer." \
          "Send the organiser the output of: \"$NODE\" version . Meanwhile the Docker installer (install.sh) works."

# ---- 7. This computer's facts, for the dashboard's proof of origin -----------------------------
if [ "$OS_KIND" = Darwin ]; then
  OS="$(sw_vers -productName) $(sw_vers -productVersion)"
  BOOTED=$(sysctl -n kern.boottime | sed -n 's/^{ sec = \([0-9]*\),.*/\1/p')  # "{ sec = 1712345678, usec = ... }"
else
  OS=$(sed -n 's/^PRETTY_NAME="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' /etc/os-release 2>/dev/null)
  OS="${OS:-Linux} ($(uname -r))"
  BOOTED=$(awk '/^btime/ {print $2}' /proc/stat 2>/dev/null)
fi
export MEDCHAIN_HOST_NAME MEDCHAIN_HOST_OS MEDCHAIN_HOST_BOOTED_AT MEDCHAIN_TAILSCALE_DEVICE
MEDCHAIN_HOST_NAME=$(hostname)
MEDCHAIN_HOST_OS=$OS
MEDCHAIN_HOST_BOOTED_AT=$BOOTED
MEDCHAIN_TAILSCALE_DEVICE=$DEVICE

# ---- 8. Enroll (once), or refresh an enrolled computer's settings -------------------------------
if [ -n "$RERUN" ]; then
  # refresh what can change: this computer's Tailscale address, its facts, and its port when MEDCHAIN_PORT asks
  # for another one (peers pin the key, not the address: no new join code is needed)
  NODE_PORT=${MEDCHAIN_PORT:-$(sed -n 's/^NODE_PORT=//p' "$ENV_FILE" | head -n 1)}
  PORT=$NODE_PORT
  { grep -Ev '^(NODE_PORT|ADVERTISE_ADDR|MEDCHAIN_HOST_NAME|MEDCHAIN_HOST_OS|MEDCHAIN_HOST_BOOTED_AT|MEDCHAIN_TAILSCALE_DEVICE)=' "$ENV_FILE"
    printf 'NODE_PORT=%s\nADVERTISE_ADDR=%s:%s\nMEDCHAIN_HOST_NAME=%s\nMEDCHAIN_HOST_OS=%s\nMEDCHAIN_HOST_BOOTED_AT=%s\nMEDCHAIN_TAILSCALE_DEVICE=%s\n' \
      "$NODE_PORT" "$TS_IP" "$NODE_PORT" "$MEDCHAIN_HOST_NAME" "$MEDCHAIN_HOST_OS" "$MEDCHAIN_HOST_BOOTED_AT" "$MEDCHAIN_TAILSCALE_DEVICE"
  } >"$ENV_FILE.new" && mv "$ENV_FILE.new" "$ENV_FILE"
else
  enrolled=""
  for _ in 1 2 3; do
    while [ "${#NAME}" -lt 2 ] || [ "${#NAME}" -gt 60 ]; do
      NAME=$(ask "Your hospital's name, as the dashboard should show it (2 to 60 characters): ")
    done
    [ -n "$CODE" ] || CODE=$(ask_hidden "The join code (like ABCD-EFGH-JKMN-PQRS-TVWX; hidden as you type): ")
    MEDCHAIN_JOIN_CODE=$CODE
    MEDCHAIN_DISPLAY_NAME=$NAME
    export MEDCHAIN_JOIN_CODE MEDCHAIN_DISPLAY_NAME
    ALSO=()
    [ -n "$TS_NAME" ] && ALSO=(--also "$TS_NAME")
    "$NODE" enroll --kit "$DIR" --hub "$HUB_HOST:$HUB_PORT" --advertise "$TS_IP" ${ALSO[@]+"${ALSO[@]}"} --port "$PORT" </dev/null
    code=$?
    unset MEDCHAIN_JOIN_CODE
    if [ $code -eq 0 ]; then enrolled=1; break; fi
    if [ $code -eq 3 ]; then
      ( : </dev/tty ) 2>/dev/null || problem "That name is taken." \
        "Set MEDCHAIN_DISPLAY_NAME to a name no other hospital uses, then run the same command again."
      printf 'That name is taken: choose another one (the same join code still works).\n'
      NAME=""
      continue
    fi
    problem "Enrollment failed (the reason is just above)." \
            "If the code expired, was used or was mistyped, ask the organiser for a new join code, then run the same command again."
  done
  [ -n "$enrolled" ] || problem "No free name after three tries." "Pick a name no other hospital uses, then run the same command again."
  NODE_ID=$(sed -n 's/^NODE_ID=//p' "$ENV_FILE" | head -n 1)
fi

# ---- 9. Start (or restart) the hospital, in the background ---------------------------------------
# a hospital this computer ran with the Docker installer holds the same keys and port: it stops before this one starts
if command -v docker >/dev/null 2>&1 && [ -f "$DIR/deploy/node.yml" ] &&
   [ -n "$(docker compose --project-directory "$DIR" -f "$DIR/deploy/node.yml" ps -q 2>/dev/null </dev/null)" ]; then
  printf 'This computer runs the hospital in Docker: stopping that one, so the native program replaces it...\n'
  docker compose --project-directory "$DIR" -f "$DIR/deploy/node.yml" down </dev/null >/dev/null 2>&1 ||
    problem "The hospital's Docker container could not be stopped." \
            "Run: docker compose --project-directory \"$DIR\" -f \"$DIR/deploy/node.yml\" down , then run the same command again." \
            "This computer is enrolled; its keys are in $DIR."
fi
# Docker not running now: its container (restart: unless-stopped) would come back next to this one when Docker starts
if command -v docker >/dev/null 2>&1 && [ -f "$DIR/deploy/node.yml" ] && ! docker info >/dev/null 2>&1 </dev/null; then
  printf '  [!] Docker is not running, so a hospital this computer ran in Docker could not be checked. If it ran one,
'
  printf '      run this once Docker is up: docker compose --project-directory "%s" -f "%s/deploy/node.yml" down
' "$DIR" "$DIR"
fi
# the node checks in with the hub only when it starts: a running one is restarted, so step 10 sees the hub's answer of now
SERVICE=${MEDCHAIN_SERVICE:-auto}
if [ "$SERVICE" = auto ]; then
  if [ "$OS_KIND" = Darwin ]; then SERVICE=launchd
  elif command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1 </dev/null; then SERVICE=systemd
  else SERVICE=none
  fi
fi
mkdir -p "$DIR/logs"
LOG="$DIR/logs/node.log"
# how many times the program has started so far: a service manager restarts one that crashes, so a crash shows as
# more than one new start by the end of step 10
starts() { local n; n=$(grep -c 'starting hospital' "$LOG" 2>/dev/null); printf '%s' "${n:-0}"; }
STARTS_BEFORE=$(starts)
xml() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }
printf '\n'
start_hospital() {
case "$SERVICE" in
  launchd)
    PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
    DOMAIN="gui/$(id -u)"
    mkdir -p "$HOME/Library/LaunchAgents"
    # started at login and kept running (restarted if it stops); `launchctl bootout` (the Stop command) ends it
    cat >"$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(xml "$NODE")</string><string>start</string>
    <string>--kit</string><string>$(xml "$DIR")</string>
    <string>--log</string><string>$(xml "$LOG")</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>ProcessType</key><string>Background</string>
</dict>
</plist>
PLIST
    launchctl bootout "$DOMAIN/$LABEL" </dev/null >/dev/null 2>&1
    "$NODE" stop --kit "$DIR" </dev/null >/dev/null 2>&1  # one started by hand (MEDCHAIN_SERVICE=none) before
    launchctl bootstrap "$DOMAIN" "$PLIST" </dev/null ||
      problem "macOS could not start the hospital's background service ($PLIST)." \
              "Run the same command again. If it says this again, send the organiser this message." \
              "This computer is enrolled; its keys are in $DIR."
    STOP="launchctl bootout $DOMAIN/$LABEL"
    WHERE="It starts by itself when you log in."
    ;;
  systemd)
    UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
    mkdir -p "$UNIT_DIR"
    # systemd needs quoting for paths with spaces
    q() { printf '"%s"' "$(printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g')"; }
    cat >"$UNIT_DIR/$UNIT" <<UNIT
[Unit]
Description=MedChain hospital node ($DIR)
After=network-online.target

[Service]
ExecStart=$(q "$NODE") start --kit $(q "$DIR") --log $(q "$LOG")
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
UNIT
    "$NODE" stop --kit "$DIR" </dev/null >/dev/null 2>&1  # one started by hand (MEDCHAIN_SERVICE=none) before
    { systemctl --user daemon-reload && systemctl --user enable "$UNIT" && systemctl --user restart "$UNIT"; } </dev/null >/dev/null 2>&1 ||
      problem "systemd could not start the hospital's service ($UNIT_DIR/$UNIT)." \
              "Run 'systemctl --user status $UNIT' and send the organiser what it says; or run the same command again with MEDCHAIN_SERVICE=none." \
              "This computer is enrolled; its keys are in $DIR."
    STOP="systemctl --user stop $UNIT"
    WHERE="It starts by itself when you log in."
    ;;
  none)
    "$NODE" stop --kit "$DIR" </dev/null >/dev/null 2>&1
    nohup "$NODE" start --kit "$DIR" --log "$LOG" </dev/null >/dev/null 2>&1 &
    STOP="\"$NODE\" stop --kit \"$DIR\""
    WHERE="It does not start by itself after a restart: run the same command again then."
    ;;
  *) problem "MEDCHAIN_SERVICE is '$SERVICE'." "Set it to auto, launchd, systemd or none (or unset it)." ;;
esac
}
start_hospital

# ---- 10. Did the hub let it in? -------------------------------------------------------------------
printf 'Waiting for the hub to place this hospital (up to %ss)...\n' "$((REGISTER_TRIES * 3))"
registered=""
line=""
for _ in $(seq 1 "$REGISTER_TRIES"); do
  line=$("$NODE" registered --kit "$DIR" 2>/dev/null </dev/null)
  code=$?
  [ $code -eq 0 ] && { registered=1; break; }
  [ $code -eq 3 ] && {
    case "$SERVICE" in
      launchd) launchctl bootout "gui/$(id -u)/$LABEL" </dev/null >/dev/null 2>&1; rm -f "$PLIST" ;;
      systemd) systemctl --user disable --now "$UNIT" </dev/null >/dev/null 2>&1 ;;
    esac
    "$NODE" stop --kit "$DIR" </dev/null >/dev/null 2>&1
    problem "The organiser removed this computer from the network: the hub refuses its keys (${line#the hub refuses this hospital: })." \
      "Delete the folder $DIR, ask the organiser for a new join code, then run the same command again." \
      "This computer's hospital has been stopped; nothing else was changed."
  }
  sleep 3
done
# node.registered prints one line; keep its last, so an answer from a slow node is not lost
line=$(printf '%s\n' "$line" | sed '/^[[:space:]]*$/d' | tail -n 1)
if [ -z "$registered" ]; then
  # not placed: a hospital whose program is not even running (it crashed at start) is a failure, with the program's
  # own last words; one that runs but has not reached the hub yet is "started, not connected"
  if ! "$NODE" running --kit "$DIR" </dev/null >/dev/null 2>&1 || [ $(($(starts) - STARTS_BEFORE)) -gt 1 ]; then
    printf "\n  The hospital's last 20 log lines:\n" >&2
    "$NODE" logs --kit "$DIR" -n 20 </dev/null 2>&1 | sed 's/^/    /' >&2
    PREVIOUS=""
    while IFS= read -r old; do
      [ -n "$old" ] && [ -x "$old/medchain-node/medchain-node" ] && "$old/medchain-node/medchain-node" version </dev/null >/dev/null 2>&1 && { PREVIOUS=$old; break; }
    done <<<"$OLD_RELEASES"
    if [ -n "$PREVIOUS" ]; then
      "$NODE" stop --kit "$DIR" </dev/null >/dev/null 2>&1
      rm -rf "$DIR/program/$VERSION"
      PROGRAM="$PREVIOUS/medchain-node"
      NODE="$PROGRAM/medchain-node"
      start_hospital
      problem "The new MedChain program ($VERSION) started, then stopped: the hospital is back on its previous program ($(basename "$PREVIOUS"))." \
        "Send the log lines above to the organiser. Running the same command again tries $VERSION again." \
        "This computer is enrolled; its keys are in $DIR."
    fi
    problem "The hospital started, then stopped: its program is not running, or keeps stopping (its last log lines are just above)." \
      "Send those lines to the organiser. Running the same command again (no new join code needed) fixes a one-off hiccup." \
      "This computer is enrolled; its keys are in $DIR."
  fi
  printf '\nStarted, but not connected yet: the hub has not placed hospital %s.\n' "$NODE_ID"
  printf '  The hospital says: %s\n' "${line:-nothing (it did not answer)}"
  printf '  - It keeps trying by itself. If this lasts, send that line to the organiser and check the hub address with them.\n'
  printf '  - Run the same command again to check (no new join code needed).\n'
else
  printf '\nDone. This computer is running hospital %s.\n' "$NODE_ID"
  printf "  - The organiser sees this computer's name and live numbers on the dashboard's Nodes page within a minute.\n"
fi
# this release is running (placed, or at least not crashing): the releases it replaced can go
while IFS= read -r old; do [ -n "$old" ] && rm -rf "$old"; done <<<"$OLD_RELEASES"
printf '  - Keep it plugged in and awake, with Tailscale running. %s\n' "$WHERE"
printf "  - Your hospital's files and keys are in %s (don't share that folder).\n\n" "$DIR"
printf '  Watch it:  "%s" logs --kit "%s" -f\n  Leave:     "%s" leave --kit "%s"\n  Stop:      %s\n' \
  "$NODE" "$DIR" "$NODE" "$DIR" "$STOP"
# a hospital that started but has not reached the hub ends with its own code, so a script can tell it from both
# success (0) and failure (1)
[ -n "$registered" ] || exit "$NOT_CONNECTED"

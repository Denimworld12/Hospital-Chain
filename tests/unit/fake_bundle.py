"""A stand-in native node bundle for the install-native tests: the real layout (medchain-node/medchain-node, or
medchain-node.cmd on Windows, and app/BUNDLE.json), with a launcher that records each call instead of running a
node and answers as the environment says (ENROLL_EXIT, REGISTER_EXIT and REGISTER_LINE, NODE_RUNNING...).
"""

import hashlib
import importlib.util
import json
import shutil
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("build_bundle", ROOT / "packaging" / "bundle" / "build_bundle.py")
build_bundle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_bundle)

SEP = "\x1f"
VERSION = "v9.9.9"

# the launcher, as bash: every call is one line of the log, one argv entry per field
LAUNCHER = f"""\
{{ printf '%s{SEP}' "$@"; printf '\\n'; }} >>"$STUB_LOG"
kit=""; prev=""
for a in "$@"; do [ "$prev" = --kit ] && kit=$a; prev=$a; done
case "$1" in
  version) echo "medchain-node {VERSION} (fake)"; exit "${{VERSION_EXIT:-0}}" ;;
  enroll)
    # the join code arrives in the environment, never as an argument
    [ -n "${{MEDCHAIN_JOIN_CODE:-}}" ] && printf 'code:%s\\n' "$MEDCHAIN_JOIN_CODE" >>"$STUB_LOG.env"
    printf 'name:%s\\n' "${{MEDCHAIN_DISPLAY_NAME:-}}" >>"$STUB_LOG.env"
    if [ "${{ENROLL_EXIT:-0}}" = 0 ]; then
      mkdir -p "$kit/pki/$ENROLLED_ID" && echo cert >"$kit/pki/$ENROLLED_ID/tls.crt"
      printf 'NODE_ID=%s\\nNODE_PORT=8000\\n' "$ENROLLED_ID" >"$kit/.env"
    fi
    exit "${{ENROLL_EXIT:-0}}" ;;
  registered) echo "${{REGISTER_LINE:-registered as $ENROLLED_ID}}"; exit "${{REGISTER_EXIT:-0}}" ;;
  running) if [ "${{NODE_RUNNING:-1}}" = 1 ]; then echo running; exit 0; fi; echo "not running"; exit 1 ;;
  logs) printf 'starting hospital\\nconfig error: NODE_PORT is not a number\\n' ;;
esac
exit 0
"""


def write_tree(root: Path, bash: str | None = None, windows: bool = False) -> Path:
    """An unpacked bundle at root/medchain-node. `windows`: it also has the Windows launcher, medchain-node.cmd: on
    Windows a .cmd running the bash script with `bash` (Git for Windows' in CI), elsewhere (PowerShell 7 on a Mac or
    Linux, which runs any executable file) the bash script itself under that name."""
    b = root / "medchain-node"
    (b / "app").mkdir(parents=True, exist_ok=True)
    (b / "app" / "BUNDLE.json").write_text(json.dumps({"version": VERSION, "target": "test"}))
    script = b / "medchain-node"
    script.write_text("#!/usr/bin/env bash\n" + LAUNCHER, newline="\n")
    script.chmod(0o755)
    if windows and bash:
        (b / "medchain-node.cmd").write_text(f'@"{bash}" "%~dp0medchain-node" %*\r\n@exit /b %ERRORLEVEL%\r\n',
                                             newline="")
    elif windows:
        shutil.copy2(script, b / "medchain-node.cmd")
    return b


def archive(dest: Path, target: str, bash: str | None = None, sums: bool = True, tamper: bool = False) -> Path:
    """The release's file for `target` in dest (as the release names it), with a SHA256SUMS beside it."""
    dest.mkdir(parents=True, exist_ok=True)
    zipped = target.startswith("windows")
    tree = write_tree(dest / ".tree", bash, windows=zipped)
    path = dest / build_bundle.archive_name(target, VERSION)
    if zipped:
        with zipfile.ZipFile(path, "w") as z:
            for f in sorted(tree.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(tree.parent).as_posix())
    else:
        with tarfile.open(path, "w:gz") as t:
            t.add(tree, arcname="medchain-node")
    if sums:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if tamper:
            digest = "0" * 64
        (dest / "SHA256SUMS").write_text(f"{'1' * 64}  {build_bundle.archive_name('linux-arm64', VERSION)}\n{digest}  {path.name}\n")
    return path


def calls(log: Path) -> list[list[str]]:
    return [line.split(SEP)[:-1] for line in log.read_text().splitlines()] if log.exists() else []


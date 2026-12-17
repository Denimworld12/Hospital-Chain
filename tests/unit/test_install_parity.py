"""install.sh and install.ps1 against the same stub hub and the same node answers: the same outcome and exit code.

install.sh asks the hub with the real curl here (not a stub), so both installers really talk HTTPS to one /health.
"""

import shutil

import pytest
import test_install_ps1 as ps1
import test_install_sh as sh
from stub_hub import StubHub

pytestmark = pytest.mark.skipif(shutil.which(ps1.POWERSHELL) is None or shutil.which("bash") is None
                                or shutil.which("curl") is None, reason="needs bash, curl and PowerShell")

NOT_YET = "not registered yet (directory unreachable: [Errno 111] Connection refused)"
UNATTENDED = {"MEDCHAIN_DISPLAY_NAME": "St Mary's", "MEDCHAIN_JOIN_CODE": ps1.CODE, "MEDCHAIN_REGISTER_TRIES": "1"}

# (scenario, the hub's /health or None for the directory's, the node's answers, exit code, what both say)
CASES = [
    ("placed", None, {}, 0, "Done. This"),
    ("started, not connected", None, {"REGISTER_EXIT": "1", "REGISTER_LINE": NOT_YET}, 2, f"The hospital says: {NOT_YET}"),
    ("program stopped", None, {"REGISTER_EXIT": "1", "NODE_RUNNING": "0"}, 1, "config error: NODE_PORT is not a number"),
    ("refused", None, {"REGISTER_EXIT": "3", "REGISTER_LINE": "the hub refuses this hospital: removed"}, 1,
     "the hub refuses its keys (removed)"),
    ("not the hub", '{"service": "something else"}', {}, 1, "does not answer"),
    ("a 90-minute code", '{"service": "directory", "code_ttl_minutes": 90}', {}, 0, "for 90 minutes after they make it"),
]


@pytest.mark.parametrize("health, node, code, says", [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_both_installers_tell_the_same_story(tmp_path, health, node, code, says):
    hub = StubHub(tmp_path)
    try:
        if health:
            hub.health = health
        env = {**UNATTENDED, **node}
        (tmp_path / "sh").mkdir()
        (tmp_path / "ps1").mkdir()
        r_sh, _ = sh.run_installer(tmp_path / "sh", stub_curl=False, MEDCHAIN_HUB=hub.address, **env)
        r_ps, _ = ps1.run_installer(tmp_path / "ps1", hub.address, **env)
    finally:
        hub.close()
    out_sh, out_ps = r_sh.stdout + r_sh.stderr, r_ps.stdout + r_ps.stderr
    assert (r_sh.returncode, r_ps.returncode) == (code, code), f"install.sh:\n{out_sh}\ninstall.ps1:\n{out_ps}"
    assert says in out_sh and says in out_ps, f"install.sh:\n{out_sh}\ninstall.ps1:\n{out_ps}"

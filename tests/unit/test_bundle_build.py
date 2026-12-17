"""packaging/bundle/: the lock files, the targets, and the release workflow's promises (nothing is published unless
asked; the bundles are unsigned and say so), checked without building a bundle (CI builds and smoke-tests each one:
.github/workflows/bundles.yml)."""

import importlib.util
import re

import pytest
import yaml

from chain_harness import ROOT

spec = importlib.util.spec_from_file_location("build_bundle", ROOT / "packaging" / "bundle" / "build_bundle.py")
build_bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_bundle)

WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "bundles.yml").read_text())
PIN = re.compile(r"^([A-Za-z0-9_.\[\]-]+)==([^\s;\\]+)", re.M)


def top_level_pins(text: str) -> dict[str, str]:
    return {name.split("[")[0].lower(): version.split("+")[0] for name, version in PIN.findall(text)}


@pytest.mark.parametrize("target", sorted(build_bundle.TARGETS))
def test_each_lock_installs_exactly_the_node_requirements_for_its_target(target):
    lock = (build_bundle.LOCKS / f"{target}.txt").read_text()
    wanted = top_level_pins(build_bundle.requirements_for(target))
    locked = top_level_pins(lock)
    # the platform marker picks xgboost-cpu on Linux and xgboost elsewhere: the lock holds the one that applies
    xgb = "xgboost-cpu" if build_bundle.TARGETS[target]["os"] == "linux" else "xgboost"
    wanted = {k: v for k, v in wanted.items() if not k.startswith("xgboost") or k == xgb}
    for name, version in wanted.items():
        assert locked.get(name) == version, f"{target}: {name} is {locked.get(name)} in the lock, {version} wanted"
    hashes = lock.count("--hash=sha256:")
    assert hashes >= len(locked), "every wheel is pinned by hash"


def test_only_intel_macs_differ_from_node_requirements_and_only_where_no_wheel_exists():
    base = top_level_pins((ROOT / "node" / "requirements.txt").read_text())
    for target, t in build_bundle.TARGETS.items():
        pins = top_level_pins(build_bundle.requirements_for(target))
        differ = {k for k in base if pins.get(k) != base[k]}
        assert differ == set(t.get("overrides", {})), target
    assert set(build_bundle.TARGETS["macos-x64"]["overrides"]) == {"torch", "numpy", "onnxruntime"}


def test_every_runtime_is_a_pinned_python_build_standalone():
    for target, t in build_bundle.TARGETS.items():
        filename, sha = t["runtime"]
        assert re.fullmatch(r"[0-9a-f]{64}", sha), target
        assert t["triple"] in filename and f"cpython-{build_bundle.PYTHON}." in filename, target


def test_the_installers_ask_for_the_files_the_build_makes():
    """install-native.sh and .ps1 build the release file's name themselves: it must be what build_bundle.py names."""
    sh = (ROOT / "deploy" / "install" / "install-native.sh").read_text()
    ps1 = (ROOT / "deploy" / "install" / "install-native.ps1").read_text()
    assert build_bundle.archive_name("linux-x64", "VER") == "medchain-node-VER-linux-x64.tar.gz"
    assert 'ARCHIVE="medchain-node-$VERSION-$TARGET.tar.gz"' in sh
    assert build_bundle.archive_name("windows-x64", "VER") == "medchain-node-VER-windows-x64.zip"
    assert '$archive = "medchain-node-$Version-$Target.zip"' in ps1
    for target, t in build_bundle.TARGETS.items():
        if t["os"] == "windows":
            assert f'$Target = "{target}"' in ps1
        else:
            assert f"TARGET={target}" in sh, f"install-native.sh never picks {target}"


def test_the_workflow_builds_and_smoke_tests_every_target():
    for job in ("build", "smoke"):
        targets = {m["target"] for m in WORKFLOW["jobs"][job]["strategy"]["matrix"]["include"]}
        assert targets == set(build_bundle.TARGETS), job
    assert WORKFLOW["jobs"]["smoke"]["needs"] == "build"
    steps = " ".join(str(s.get("uses", "")) for s in WORKFLOW["jobs"]["smoke"]["steps"])
    assert "setup-python" not in steps, "the smoke test runs with the bundle's own Python only"


def test_the_workflow_publishes_nothing_unless_asked():
    on = WORKFLOW[True] if True in WORKFLOW else WORKFLOW["on"]  # PyYAML reads the bare key `on` as True
    upload = on["workflow_dispatch"]["inputs"]["upload_to_release"]
    assert upload["type"] == "boolean" and upload["default"] is False
    for name, job in WORKFLOW["jobs"].items():
        perms = job.get("permissions", {})
        writes = {k for k, v in perms.items() if v == "write"}
        if name == "release":
            assert writes == {"contents"}
            assert "workflow_dispatch" in job["if"] and "upload_to_release == 'true'" in job["if"]
        else:
            assert not writes, f"{name} must not be able to publish"
    assert WORKFLOW["permissions"] == {"contents": "read"}
    text = (ROOT / ".github" / "workflows" / "bundles.yml").read_text()
    assert "gh release create" not in text, "it never creates a release"


def test_the_signing_step_is_a_stub_that_runs_only_with_secrets_and_never_pretends():
    step = next(s for s in WORKFLOW["jobs"]["build"]["steps"] if "sign" in s.get("name", ""))
    assert step["if"] == "env.SIGNING_CONFIGURED == 'true'"
    assert "secrets." in WORKFLOW["jobs"]["build"]["env"]["SIGNING_CONFIGURED"]
    assert "exit 1" in step["run"], "with credentials but no signing code it fails rather than ship 'signed' bundles"
    assert '"signed": False' in (ROOT / "packaging" / "bundle" / "build_bundle.py").read_text()


def test_the_bundle_readme_says_plainly_what_an_unsigned_build_shows():
    text = build_bundle.README
    assert "NOT code-signed" in text
    assert "Open Anyway" in text and "right-click" in text, "macOS Gatekeeper"
    assert "More info, then Run anyway" in text, "Windows SmartScreen"
    assert "No telemetry and no auto-update" in text

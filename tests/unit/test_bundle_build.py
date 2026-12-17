"""packaging/bundle/: the lock files, the targets, and the release workflow's promises (nothing is published unless
asked; the bundles are unsigned and say so), checked without building a bundle (CI builds and smoke-tests each one:
.github/workflows/bundles.yml)."""

import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

spec = importlib.util.spec_from_file_location("build_bundle", ROOT / "packaging" / "bundle" / "build_bundle.py")
build_bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_bundle)

smoke_spec = importlib.util.spec_from_file_location("smoke_bundle", ROOT / "packaging" / "bundle" / "smoke_bundle.py")
smoke_bundle = importlib.util.module_from_spec(smoke_spec)
smoke_spec.loader.exec_module(smoke_bundle)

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
    assert set(build_bundle.TARGETS["macos-x64"]["overrides"]) == {"torch", "numpy", "onnxruntime", "xgboost"}


def test_every_runtime_is_a_pinned_python_build_standalone():
    for target, t in build_bundle.TARGETS.items():
        filename, sha = t["runtime"]
        assert re.fullmatch(r"[0-9a-f]{64}", sha), target
        assert t["triple"] in filename and f"cpython-{build_bundle.PYTHON}." in filename, target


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
    commands = [s.get("run", "") for job in WORKFLOW["jobs"].values() for s in job.get("steps", [])]
    assert not any("gh release create" in c for c in commands), "it never creates a release"


def test_the_signing_step_is_a_stub_that_runs_only_with_secrets_and_never_pretends():
    step = next(s for s in WORKFLOW["jobs"]["build"]["steps"] if "sign" in s.get("name", ""))
    assert step["if"] == "env.SIGNING_CONFIGURED == 'true'"
    assert "secrets." in WORKFLOW["jobs"]["build"]["env"]["SIGNING_CONFIGURED"]
    assert "exit 1" in step["run"], "with credentials but no signing code it fails rather than ship 'signed' bundles"
    for target in build_bundle.TARGETS:
        assert build_bundle.bundle_info("v1.2.3", target, f"{target}.txt")["signed"] is False


def test_the_bundle_readme_says_plainly_what_an_unsigned_build_shows():
    text = build_bundle.README
    assert "NOT code-signed" in text
    assert "Open Anyway" in text and "right-click" in text, "macOS Gatekeeper"
    assert "More info, then Run anyway" in text, "Windows SmartScreen"
    assert "No telemetry and no auto-update" in text


def test_the_smoke_job_of_each_target_runs_even_when_another_target_failed_to_build():
    smoke = WORKFLOW["jobs"]["smoke"]
    assert smoke["if"] == "${{ !cancelled() }}", "a failed build leg must not skip the other targets' smoke legs"
    assert smoke["strategy"]["fail-fast"] is False and WORKFLOW["jobs"]["build"]["strategy"]["fail-fast"] is False
    assert WORKFLOW["jobs"]["checksums"]["needs"] == "smoke", "SHA256SUMS still needs every smoke leg to pass"
    runners = {m["target"]: m["runner"] for m in smoke["strategy"]["matrix"]["include"]}
    assert runners["macos-arm64"] == "macos-15" and runners["macos-x64"] == "macos-15-intel"


def release_check(tmp_path, version, event="workflow_dispatch", upload="true", tag_at_head=True, installers="1.2.0"):
    """Run the workflow's own `check` step in a throwaway repository: a tag, a commit and the two installers."""
    script = next(s["run"] for s in WORKFLOW["jobs"]["check"]["steps"] if "run" in s)
    repo = tmp_path / "repo"
    (repo / "deploy" / "install").mkdir(parents=True)
    (repo / "deploy" / "install" / "install-native.sh").write_text(f"set -u\nINSTALLER_VERSION={installers}\n")
    (repo / "deploy" / "install" / "install-native.ps1").write_text(f'    $InstallerVersion = "{installers}"\n')

    def git(*a):
        return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    git("-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
    tagged = git("rev-parse", "HEAD").strip()
    if not tag_at_head:
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "two")
    git("tag", "v1.2.0", tagged)
    env = {**os.environ, "VERSION": version, "EVENT": event, "UPLOAD": upload, "GITHUB_SHA": git("rev-parse", "HEAD").strip(),
           "GITHUB_REF_TYPE": "branch"}
    return subprocess.run(["bash", "-c", script], cwd=repo, env=env, capture_output=True, text=True)


needs_git_and_bash = pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None,
                                        reason="needs git and bash")


@needs_git_and_bash
def test_a_publishing_run_must_be_the_tagged_commit_of_a_well_formed_version_whose_installers_match(tmp_path):
    assert release_check(tmp_path / "ok", "v1.2.0").returncode == 0


@needs_git_and_bash
@pytest.mark.parametrize("kwargs, says", [
    ({"version": "1.2"}, "must look like v1.2.3"),
    ({"version": "v1.2.0-rc1"}, "must look like v1.2.3"),
    ({"version": "v1.2.0", "tag_at_head": False}, "run the workflow from the tag"),
    ({"version": "v1.2.0", "installers": "1.1.0"}, "installs 1.1.0 by default, not 1.2.0"),
    ({"version": "v1.3.0", "installers": "1.3.0"}, "there is no tag v1.3.0"),
])
def test_a_run_that_could_publish_the_wrong_bundles_is_refused(tmp_path, kwargs, says):
    r = release_check(tmp_path, **kwargs)
    assert r.returncode != 0 and says in r.stdout + r.stderr, r.stdout + r.stderr


@needs_git_and_bash
def test_a_test_run_that_publishes_nothing_needs_only_a_well_formed_version(tmp_path):
    assert release_check(tmp_path, "v1.2.0", upload="false", tag_at_head=False, installers="1.1.0").returncode == 0


def test_the_windows_foreign_dll_check_wants_the_visual_cpp_runtime_from_inside_the_bundle():
    loaded = [r"C:\b\runtime\python.exe", r"C:\b\runtime\Lib\site-packages\torch\lib\c10.dll",
              r"C:\Windows\System32\kernel32.dll", r"C:\Windows\SysWOW64\ntdll.dll",
              r"C:\b\runtime\vcruntime140.dll", r"C:\Windows\System32\msvcp140.dll",
              r"C:\Windows\System32\VCOMP140.DLL", r"D:\Tools\libomp.dll"]
    foreign = smoke_bundle.foreign_paths(loaded, r"c:\B", windows=True, windir=r"C:\Windows")
    assert foreign == [r"C:\Windows\System32\msvcp140.dll", r"C:\Windows\System32\VCOMP140.DLL",
                       r"D:\Tools\libomp.dll"]


def test_the_unix_foreign_library_check_allows_the_bundle_and_the_operating_system_only(tmp_path):
    bundle = tmp_path / "medchain-node"
    bundle.mkdir()
    loaded = [f"{bundle}/runtime/lib/libpython3.12.so", "/usr/lib/x86_64-linux-gnu/libc.so.6",
              "/opt/homebrew/opt/libomp/lib/libomp.dylib", "/usr/local/lib/libgomp.so.1"]
    assert smoke_bundle.foreign_paths(loaded, str(bundle)) == loaded[2:]


def test_a_bundle_with_a_path_too_long_for_windows_is_refused_at_build_time(tmp_path):
    bundle = tmp_path / "medchain-node"
    ok = bundle / "runtime" / "Lib"
    ok.mkdir(parents=True)
    (ok / "a.py").write_text("")
    build_bundle.check_path_lengths(bundle)
    too_long = bundle / "runtime" / ("d" * 80) / ("e" * 80)
    too_long.mkdir(parents=True)
    (too_long / "f.pyc").write_text("")
    with pytest.raises(SystemExit, match="Windows refuses paths over 259"):
        build_bundle.check_path_lengths(bundle)


def test_onnxruntime_tools_are_pruned_and_the_rest_of_the_package_is_kept(tmp_path):
    runtime = tmp_path / "runtime"
    site = build_bundle.site_packages(runtime, "linux-x64")
    (site / "onnxruntime" / "tools" / "ort_format_model").mkdir(parents=True)
    (site / "onnxruntime" / "tools" / "ort_format_model" / "x.py").write_text("")
    (site / "onnxruntime" / "capi").mkdir()
    (site / "onnxruntime" / "capi" / "onnxruntime_pybind11_state.so").write_text("")
    build_bundle.prune(runtime, "linux-x64")
    assert not (site / "onnxruntime" / "tools").exists()
    assert (site / "onnxruntime" / "capi" / "onnxruntime_pybind11_state.so").is_file()


def test_the_visual_cpp_runtime_is_copied_next_to_python_or_the_build_fails(tmp_path, monkeypatch):
    system = tmp_path / "Windows" / "System32"
    system.mkdir(parents=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows"))
    for name in ("msvcp140.dll", "vcruntime140.dll"):
        (system / name).write_bytes(b"x")
    with pytest.raises(SystemExit, match="is not in"):
        build_bundle.copy_vc_runtime(runtime)
    for name in ("vcruntime140_1.dll", "vcomp140.dll"):
        (system / name).write_bytes(b"x")
    build_bundle.copy_vc_runtime(runtime)
    assert {p.name for p in runtime.iterdir()} == {"msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll",
                                                   "vcomp140.dll"}


def test_the_windows_foreign_library_check_allows_defender_but_not_the_system_vc_runtime():
    bundle = r"C:\x\medchain-node"
    defender = r"C:\ProgramData\Microsoft\Windows Defender\Platform\4.18.26100.4-0\MpOAV.dll"
    vc = r"C:\Windows\System32\msvcp140.dll"
    other = r"C:\ProgramData\Other\x.dll"
    loaded = [bundle + r"\runtime\python312.dll", r"C:\Windows\System32\kernel32.dll", defender, vc, other]
    assert smoke_bundle.foreign_paths(loaded, bundle, windows=True) == [vc, other]

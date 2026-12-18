"""The README and the docs name only pages the dashboard has, and lead with an install command that works (#68).

Since the Network tab replaced Overview, Topology and Nodes, those page names (and "the admin page") send an
organiser who follows the docs literally to a page that is not there. The Quick start must lead with the Docker
installer: a release serves the native one only once its bundles are attached to the GitHub release."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
RETIRED = re.compile(r"\*\*(NODES|TOPOLOGY|OVERVIEW|JOIN CODES)\*\*|admin page|Join codes page")


def console_tabs():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the console's pages are read from dashboard/src/routes.js")
    script = "import(process.argv[1]).then(m => console.log(JSON.stringify(m.APP_TABS)))"
    out = subprocess.run([node, "-e", script, (ROOT / "dashboard/src/routes.js").as_uri()],
                         capture_output=True, text=True, check=True).stdout
    return {t["label"]: [p["label"] for p in t["pages"]] for t in json.loads(out)}


def test_every_console_path_the_docs_give_is_a_page_the_dashboard_has():
    tabs = console_tabs()
    assert "Network" in tabs and "Members" in tabs["Network"]
    # Settings is left out: "Settings > ..." is also how the docs point at the Windows settings app
    names = "|".join(re.escape(t) for t in tabs if t != "Settings")
    ref = re.compile(rf"(?<![\w>] )(?<!\w)({names}) > ([A-Z][\w-]*(?: [a-z][\w-]*)*)")
    refs = [(doc, n, m.group(1), m.group(2), line.strip()) for doc in DOCS
            for n, line in enumerate(doc.read_text().splitlines(), 1) for m in ref.finditer(line)]
    assert refs, "the docs no longer point at any console page"
    bad = [f"{doc.relative_to(ROOT)}:{n}: {tab} > {page}" for doc, n, tab, page, _ in refs
           if not any(label == page or page.startswith(label + " ") for label in tabs[tab])]
    assert not bad, f"pages the console does not have (it has {tabs}):\n" + "\n".join(bad)


def test_the_docs_name_no_retired_dashboard_page():
    stale = [f"{doc.relative_to(ROOT)}:{n}: {line.strip()}" for doc in DOCS
             for n, line in enumerate(doc.read_text().splitlines(), 1) if RETIRED.search(line)]
    assert not stale, "retired page names (now Network > Members, Network > Invites, and the Signed check-ins card on Security):\n" \
                      + "\n".join(stale)


def test_the_quick_start_leads_with_the_docker_installer():
    readme = (ROOT / "README.md").read_text()
    quick = readme[readme.index("## Quick start"):readme.index("**3. Or run the whole network on one computer**")]
    named = re.findall(r"deploy/install/([\w.-]+)", quick)
    assert named, "the Quick start names no installer"
    missing = [n for n in named if not (ROOT / "deploy/install" / n).is_file()]
    assert not missing, f"the Quick start names installers that are not in deploy/install/: {missing}"
    assert named[0] in ("install.sh", "install.ps1"), named[0]

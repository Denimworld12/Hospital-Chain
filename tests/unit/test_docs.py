"""The README and the docs name only pages the dashboard has, and lead with an install command that works (#68).

Since the Network tab replaced Overview, Topology and Nodes, those page names (and "the admin page") send an
organiser who follows the docs literally to a page that is not there. The Quick start must lead with the Docker
installer: a release serves the native one only once its bundles are attached to the GitHub release."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
RETIRED = re.compile(r"\*\*(NODES|TOPOLOGY|OVERVIEW|JOIN CODES)\*\*|admin page|Join codes page")


def test_the_docs_name_no_retired_dashboard_page():
    stale = [f"{doc.relative_to(ROOT)}:{n}: {line.strip()}" for doc in DOCS
             for n, line in enumerate(doc.read_text().splitlines(), 1) if RETIRED.search(line)]
    assert not stale, "retired page names (now Network > Members, Network > Invites, Security > Signed check-ins):\n" \
                      + "\n".join(stale)


def test_the_quick_start_leads_with_the_docker_installer():
    readme = (ROOT / "README.md").read_text()
    quick = readme[readme.index("## Quick start"):readme.index("**3. Or run the whole network on one computer**")]
    first = re.search(r"deploy/install/(install[\w.-]*)", quick)
    assert first and first.group(1) in ("install.sh", "install.ps1"), first and first.group(1)
    assert "When your organiser's release offers native downloads" in quick

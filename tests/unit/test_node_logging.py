"""A healthy node start logs no `HTTP/1.1 401 Unauthorized` lines (issue 72): httpx's per-request INFO lines are
quieted by the node's logging setup (node/__main__.py), while MedChain's own INFO lines still show."""

import logging

import httpx
import pytest

from node.__main__ import configure_logging


@pytest.fixture
def restore_levels():
    saved = {name: logging.getLogger(name).level for name in ("httpx", "httpcore")}
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


def test_a_refused_request_while_waiting_for_the_token_logs_no_401_line(caplog, restore_levels):
    configure_logging()
    caplog.set_level(logging.INFO)  # the root logger at INFO, as `python -m node` runs it
    refused = httpx.MockTransport(lambda request: httpx.Response(401))
    with httpx.Client(transport=refused) as client:
        assert client.post("https://hub.example/ingest").status_code == 401
    logging.getLogger("medchain.db").info("waiting for the hub to accept this hospital's telemetry token")
    assert "401" not in caplog.text
    assert "waiting for the hub to accept" in caplog.text

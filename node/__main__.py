"""`python -m node`: run the node on the port its config names (HTTPS when the config has `tls:`, asking callers
for their certificate so a hospital's identity can be pinned on both ends; see node/pinning.py)."""

import logging

import uvicorn

from .config import load_config
from .main import create_app
from .pinning import uvicorn_config


def configure_logging() -> None:
    """INFO for MedChain's own lines; httpx and httpcore only from WARNING, since they log every request at INFO
    and a healthy start's first minute is full of expected `401 Unauthorized` answers while the hub has not
    yet accepted this hospital's token (node/writer.py says that once, in words)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main() -> None:
    configure_logging()
    cfg = load_config()
    tls = {"cert": cfg.tls.cert, "key": cfg.tls.key, "ca": cfg.tls.ca} if cfg.tls else {}
    uvicorn.Server(uvicorn_config(create_app(cfg), host=cfg.host, port=cfg.port, log_level="warning", **tls)).run()


if __name__ == "__main__":
    main()

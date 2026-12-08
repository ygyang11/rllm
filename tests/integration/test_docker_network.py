"""A sandbox moved onto the gateway network reaches the gateway's port on the host and nothing else.

Runs real containers; skips when no Docker daemon is reachable.
"""

import http.server
import shlex
import socket
import threading
import uuid

import pytest


def _docker_available() -> bool:
    try:
        import docker

        return docker.from_env().ping()
    except Exception:
        return False


@pytest.mark.skipif(not _docker_available(), reason="needs a reachable Docker daemon")
def test_isolated_sandbox_reaches_only_the_gateway():
    import docker
    from docker.errors import NotFound

    from rllm.sandbox.backends.docker import DockerSandbox, GatewayNetwork

    # Stands in for the gateway, which listens on every interface.
    with socket.socket() as s:
        s.bind(("", 0))
        port = s.getsockname()[1]
    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def probe(url: str) -> str:
        code = f"import urllib.request as u\ntry:\n    print(u.urlopen({url!r}, timeout=10).status)\nexcept Exception as e:\n    print(type(e).__name__)"
        return sandbox.exec(f"python3 -c {shlex.quote(code)}", timeout=60).strip()

    network = GatewayNetwork(port)
    network.start()
    sandbox = None
    try:
        sandbox = DockerSandbox(name=f"net-{uuid.uuid4().hex[:6]}", image="python:3.11-slim")
        sandbox.isolate(network.name)

        assert probe(f"{network.url}/") == "200"
        assert probe("https://pypi.org/simple/") == "URLError"
        assert probe("http://1.1.1.1/") == "URLError"
    finally:
        if sandbox is not None:
            sandbox.close()
        network.close()
        server.shutdown()
        server.server_close()

    client = docker.from_env()
    with pytest.raises(NotFound):
        client.networks.get(network.name)
    with pytest.raises(NotFound):
        client.containers.get(f"{network.name}-relay")

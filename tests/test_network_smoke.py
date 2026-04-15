"""Network smoke tests: pytest -m network."""

from __future__ import annotations

import pytest


@pytest.mark.network
def test_network_https_get_example_com() -> None:
    import urllib.request

    with urllib.request.urlopen("https://example.com/", timeout=15) as resp:
        assert resp.status == 200

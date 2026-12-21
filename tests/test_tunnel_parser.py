import json

import pytest

from colab_agent.constants import MARKER
from colab_agent.runtime.tunnel import parse_ready


def test_ready() -> None:
    data = {
        "tunnel_url": "https://good-1.trycloudflare.com",
        "port": 8080,
        "gpu": "CPU",
        "model": "m",
        "profile": "custom",
    }
    assert parse_ready("logs\n" + MARKER + json.dumps(data) + "\nend") == data
    for bad in [
        "logs",
        MARKER + "{}",
        MARKER + json.dumps(dict(data, tunnel_url="https://good.trycloudflare.com.evil")),
    ]:
        with pytest.raises(ValueError):
            parse_ready(bad)

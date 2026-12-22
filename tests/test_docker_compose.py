"""docker-compose 的埠只能綁本機。

領域理由:服務預設不檢查金鑰,Postgres 用的是公開的預設密碼。Docker 的 ``8000:7860``
寫法會綁所有網路介面,同一個網路的人就能讀病人摘要或花掉模型額度。
"""

from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parents[1] / "docker-compose.yml"


def test_every_published_port_is_bound_to_loopback() -> None:
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    ports = [str(port) for service in services.values() for port in service.get("ports", [])]

    assert ports
    assert [port for port in ports if not port.startswith("127.0.0.1:")] == []

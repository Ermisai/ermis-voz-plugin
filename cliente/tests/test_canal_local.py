"""O canal local entre o daemon e quem fala com ele: socket Unix no macOS e Linux, TCP com segredo no Windows."""

import asyncio
import json

from ermis_voz import daemon as daemon_mod
from ermis_voz.config import Config
from ermis_voz.daemon import Daemon


async def test_tcp_com_segredo(tmp_path, monkeypatch):
    monkeypatch.setattr(daemon_mod, "HOME", tmp_path)
    monkeypatch.setattr(daemon_mod, "USA_TCP", True)
    monkeypatch.setattr(daemon_mod, "PORTA_PATH", tmp_path / "daemon.porta")
    d = Daemon(Config())

    async def comando(req):
        return {"ok": True, "eco": req["cmd"]}

    d.comando = comando
    server = await d._serve_socket()
    try:
        assert daemon_mod.rodando()
        assert await daemon_mod.pedir({"cmd": "status"}, timeout=2) == {"ok": True, "eco": "status"}
        porta = json.loads((tmp_path / "daemon.porta").read_text())["porta"]
        reader, writer = await asyncio.open_connection("127.0.0.1", porta)
        writer.write(b"segredo-errado\n" + json.dumps({"cmd": "status"}).encode() + b"\n")
        assert await asyncio.wait_for(reader.read(), 2) == b""  # sem o segredo, o daemon fecha
        writer.close()
    finally:
        server.close()

import socket
import pytest

from pipeline.launch import launch


def test_port_in_use_detects_listener():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    try:
        assert launch.port_in_use(s.getsockname()[1]) is True
    finally:
        s.close()


def test_port_in_use_false_when_free():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert launch.port_in_use(port) is False


def test_start_refuses_when_port_busy(monkeypatch):
    monkeypatch.delenv("NUZ_BRIDGE_PORT", raising=False)
    monkeypatch.setattr(launch, "port_in_use", lambda port: True)
    with pytest.raises(SystemExit) as e:
        launch.start("seaglass-3.0-b9f4d332", None, False)
    assert str(e.value) == "port 8888 in use: another mGBA/bridge is running (run ./stop.sh)"


def test_start_rejects_unknown_rom_dir(monkeypatch):
    monkeypatch.setattr(launch, "port_in_use", lambda port: False)
    with pytest.raises(SystemExit) as e:
        launch.start("no-such-rom-00000000", None, False)
    assert "no-such-rom-00000000" in str(e.value)

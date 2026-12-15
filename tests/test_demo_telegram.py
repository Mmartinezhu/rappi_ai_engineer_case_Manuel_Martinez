import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
XLSX = Path("C:/Users/User/Downloads/rappi_delivery_case_data.xlsx")


def _modulo():
    spec = importlib.util.spec_from_file_location("demo_telegram", RAIZ / "scripts" / "demo_telegram.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.skipif(not XLSX.exists(), reason="requiere el Excel del caso")
def test_demo_sends_new_then_suppresses_the_repeat_then_sends_the_escalation(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    enviados = []
    respuestas = iter(["", "", "", "s"])
    m = _modulo()
    codigo = m.main(["--xlsx", str(XLSX), "--carpeta", str(tmp_path)],
                    enviar=lambda t, activado=False: enviados.append(t) or {"estado": "enviado", "message_id": len(enviados)},
                    entrada=lambda _: next(respuestas))
    assert codigo == 0
    assert len(enviados) == 2
    assert "Alerta alta" in enviados[0] and "Alerta crítica" in enviados[1]
    assert all(t.startswith("[Ejemplo de prueba]") for t in enviados)


def test_demo_refuses_to_send_without_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    xlsx = tmp_path / "libro.xlsx"
    xlsx.write_bytes(b"")
    assert _modulo().main(["--xlsx", str(xlsx), "--carpeta", str(tmp_path)], entrada=lambda _: "") == 2

"""The phone fetches its own updates over Wi-Fi, and a guest never gets a made-up shutdown."""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from interfaces import web

KEY = {"x-jarvis-token": web.ACCESS_TOKEN}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(web, "_APK", tmp_path / "Jarvis.apk")
    return TestClient(web.app)


def test_the_app_is_offered_with_its_fingerprint(client):
    web._APK.write_bytes(b"an app")
    about = {"version": "9.9.9", "size": 6, "sha256": hashlib.sha256(b"an app").hexdigest()}
    web._APK.with_name("Jarvis.apk.json").write_text(json.dumps(about), encoding="utf-8")
    assert client.get("/api/phone/app", headers=KEY).json() == about
    assert client.get("/api/phone/app/file", headers=KEY).content == b"an app"
    web._APK.write_bytes(b"half")                                 # being rebuilt: not offered
    assert client.get("/api/phone/app", headers=KEY).json() == {}
    assert client.get("/api/phone/app/file", headers=KEY).status_code == 404


def test_only_a_paired_phone_may_have_it(client, monkeypatch):
    monkeypatch.setattr(web, "_record_failure", lambda r: None)
    for path in ("/api/phone/app", "/api/phone/app/file"):
        assert client.get(path).status_code == 401


def test_a_model_cannot_claim_a_shutdown(providers):
    from brain import llm
    providers[0].reset("I've sent the shutdown command; the laptop will power off shortly.")
    said = llm.run_agent("tell the laptop it may shut down once everyone has gone home", [])
    assert "Nothing has been switched off" in said


def test_a_guest_asking_for_the_laptop_is_refused_in_code():
    from brain import demo
    for t in ("Shut down the laptop", "please restart the computer", "read my clipboard", "Set the volume to 100", "what's on my calendar today?"):
        assert demo._his_alone(t), t
    for t in ("What's the weather in Mumbai?", "Tell me a joke", "How tall is Mount Everest?", "Turn the lights red"):
        assert not demo._his_alone(t), t


def test_a_plain_sum_in_calculator_needs_no_model():
    from tools.pilot import _sum
    assert _sum("work out 48 times 25") == ("48", "*", "25")
    assert _sum("subtract 5 from 1,020") == ("1020", "-", "5")
    assert _sum("find the square root of 9") is None and _sum("divide 5 by 0") is None

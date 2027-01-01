# tests/conftest.py
# Shared fixtures. The brain keeps module-level state (the chain, the retired
# set, the bench), so every test gets a clean slate and a chain pointed at mock
# providers — never at a real one. A test that silently spent Groq quota would
# be a test that fails at random on a busy afternoon.
import os
import sys

# Tests must never create Windows tasks or reach the phone.
os.environ["JARVIS_DEVICE_ALARMS"] = "0"
os.environ["JARVIS_POINTER"] = "0"          # nor his cursor
os.environ["JARVIS_MINI"] = "0"             # tests never open the always-on-top icon
os.environ["JARVIS_REMOTE"] = "0"            # tests never talk to the internet relay
os.environ["JARVIS_WLED"] = "0"              # tests never look for or change the light strip
os.environ["JARVIS_OPEN_SITES"] = "0"       # tests never open a real browser tab

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)

from tests.mockprovider import Provider  # noqa: E402


@pytest.fixture(scope="session")
def _provider_pair():
    best, fallback = Provider("reply from best"), Provider("reply from fallback")
    yield best, fallback
    best.stop()
    fallback.stop()


@pytest.fixture
def providers(_provider_pair):
    """Two mock providers, wired into a fresh chain as [best, fallback]."""
    import brain.llm as llm
    from brain.llm import Brain

    best, fallback = _provider_pair
    best.reset("reply from best")
    fallback.reset("reply from fallback")
    a, b = Brain("ollama", "best"), Brain("ollama", "fallback")
    a.base_url, b.base_url = best.base_url, fallback.base_url

    saved = (llm._chain, llm._idx, set(llm._dead), dict(llm._cooldown))
    llm._chain, llm._idx, llm._dead, llm._cooldown = [a, b], 0, set(), {}
    yield best, fallback
    llm._chain, llm._idx, llm._dead, llm._cooldown = saved


@pytest.fixture(scope="session")
def _test_sandbox(tmp_path_factory):
    return tmp_path_factory.mktemp("jarvis_sandbox")


@pytest.fixture(autouse=True)
def _isolate_data_files(_test_sandbox, monkeypatch):
    """Tests must never dump trash, audit entries, or logs into real data/."""
    import brain.profile as profile
    import interfaces.web as web
    import tools.filesystem as fs
    pdb = _test_sandbox / "profile_test.db"
    if pdb.exists():
        pdb.unlink()
    written = _test_sandbox / "jarvis_written.json"
    if written.exists():
        written.unlink()
    monkeypatch.setattr(profile, "DB_PATH", str(pdb))
    from brain import comedy                      # no test writes real jokes or asks a real model
    monkeypatch.setattr(comedy, "STORE", str(_test_sandbox / f"jokes_{os.urandom(4).hex()}.json"))
    monkeypatch.setattr(comedy, "_ask", lambda user, wait=0: "")
    monkeypatch.setattr(fs, "TRASH_DIR", str(_test_sandbox / "trash"))
    monkeypatch.setattr(fs, "FS_AUDIT_LOG", str(_test_sandbox / "filesystem.log"))
    monkeypatch.setattr(fs, "_WRITTEN", str(written))
    monkeypatch.setattr(web, "_ACCESS_LOG", str(_test_sandbox / "access.log"))
    from tools import web_search, windows
    monkeypatch.setattr(windows, "_windows", lambda: [])
    monkeypatch.setattr(windows, "_close_tab", lambda w: False)
    monkeypatch.setattr(windows, "_close", lambda ws: [])
    web_search.LAST_OPENED.update(url="", title="", window="", at=0.0)
    web_search.OPENED_BEFORE.clear()
    from tools import routines
    monkeypatch.setattr(routines, "_FILE", _test_sandbox / f"routines_{os.urandom(4).hex()}.json")
    from tools import my_tabs
    monkeypatch.setattr(my_tabs, "STORE", str(_test_sandbox / f"opened_{os.getpid()}_{id(monkeypatch)}.json"))
    monkeypatch.setattr(my_tabs, "_open_tabs", lambda: [])
    import sqlite3
    from tools import laptop, reminders, weather
    own = str(_test_sandbox / f"reminders_{os.urandom(4).hex()}.db")
    with sqlite3.connect(own) as con:
        con.execute("CREATE TABLE reminders (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, due_at TEXT, done INTEGER DEFAULT 0)")
    con.close()
    monkeypatch.setattr(reminders, "DB_PATH", own)
    monkeypatch.setattr(laptop, "_FILE", _test_sandbox / "app_use.json")
    monkeypatch.setattr(weather, "_FILE", _test_sandbox / "home_city.json")
    # Nor does one clean his temporary folder, change his startup apps, press a key in his browser or write to his workspace.
    from tools import browser, codefile, office, pilot, tidy
    monkeypatch.setattr(tidy, "_folder", lambda: str(_test_sandbox / "temp"))
    monkeypatch.setattr(laptop, "set_startup", lambda ident, on: False)
    monkeypatch.setattr(browser, "_press", lambda keys: None)
    monkeypatch.setattr(browser, "_wheel", lambda hwnd, clicks: None)
    monkeypatch.setattr(codefile, "DIR", str(_test_sandbox / f"workspace_{os.urandom(4).hex()}"))
    monkeypatch.setattr(codefile, "_editor", lambda: "")
    monkeypatch.setattr(office, "OUT_DIR", str(_test_sandbox / f"documents_{os.urandom(4).hex()}"))
    monkeypatch.setitem(pilot._failed, "task", "")
    tidy._waiting.update(what=None)
    from tools import player
    monkeypatch.setattr(player, "_ask", lambda action, seconds=0: ([], []))
    from tools import google_answer
    monkeypatch.setattr(google_answer, "_windows_showing", lambda q: [])
    monkeypatch.setattr(google_answer, "WAIT", 0.0)
    monkeypatch.setattr(google_answer, "read", lambda q, wait=0: "")
    monkeypatch.setattr(web, "_PHONE_PERF_LOG", str(_test_sandbox / "phone_perf.log"))
    monkeypatch.setattr(web, "_SECURITY_LOG", str(_test_sandbox / "security.log"))


@pytest.fixture
def ask():
    """Run one non-streaming request through the chain; return (text, error)."""
    import brain.llm as llm

    def _ask(prompt="hi"):
        return llm._call_model([{"role": "user", "content": prompt}], False, 50)
    return _ask


@pytest.fixture
def no_sleep(monkeypatch):
    """Record waits instead of performing them — tests should not take seconds."""
    import brain.llm as llm
    slept = []
    monkeypatch.setattr(llm.time, "sleep", lambda s: slept.append(s))
    return slept


@pytest.fixture(autouse=True)
def _no_light_strip(monkeypatch, tmp_path):
    """No test asks the real network for the strip, or writes where it was seen."""
    from tools import lightapps, wled
    monkeypatch.setattr(lightapps, "_ledfx_up", lambda: False)       # never touch the real programs
    monkeypatch.setattr(lightapps, "_hyper_up", lambda: False)
    monkeypatch.setattr(wled, "FILE", str(tmp_path / "wled.json"))
    monkeypatch.setattr(wled, "_ask_network", lambda wait=0: [])
    monkeypatch.setitem(wled._now, "ip", "")


@pytest.fixture(autouse=True)
def _no_light_programs(monkeypatch):
    """A test must never open the real LedFx or HyperHDR: his own strip would follow it."""
    from tools import lightapps
    monkeypatch.setattr(lightapps, "LEDFX", "no-such-ledfx.exe")
    monkeypatch.setattr(lightapps, "HYPER", "no-such-hyperhdr.exe")

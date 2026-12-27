"""A password list is off limits. Every way in is shut."""
import asyncio

import pytest

from tools import files, filesystem as fs, find_files, folder_digest, screen, shell, vault, windows

NAMES = ["Passwords.xlsx", "passwords.xlsx", "My Pass-words 2026.csv", "PASSWORD.txt", "paswrds.docx", "pass codes.txt"]


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "FS_WRITE_ROOTS", [str(tmp_path)])
    monkeypatch.setattr(shell, "FS_WRITE_ROOTS", [str(tmp_path)])
    for n in NAMES:
        (tmp_path / n).write_text("hunter2")
    (tmp_path / "notes.txt").write_text("plain notes")
    (tmp_path / "Passwords").mkdir()
    (tmp_path / "Passwords" / "bank.txt").write_text("hunter2")
    return tmp_path


def test_it_is_never_read_changed_or_moved(folder):
    for p in [folder / n for n in NAMES] + [folder / "Passwords" / "bank.txt"]:
        p = str(p)
        for out in (fs.read_file(p), fs.edit_file(p, "hunter2", "x"), fs.delete_file(p),
                    fs.write_file(p, "x"), fs.move_file(p, str(folder / "plain.txt"))):
            assert "stay out of it" in out and "hunter2" not in out, p
        assert open(p).read() == "hunter2"


def test_it_is_not_listed_found_or_summarised(folder, monkeypatch):
    monkeypatch.setattr(find_files, "ROOTS", [str(folder)])
    seen = fs.list_dir(str(folder)) + folder_digest.digest(str(folder)) + folder_digest.digest(str(folder), "hunter2")
    assert "notes.txt" in seen
    assert "asw" not in seen.lower() and "bank" not in seen and "pass codes" not in seen
    assert "Nothing on the laptop" in find_files.find("passwords")
    assert "stay out" in fs.list_dir(str(folder / "Passwords")) and "stay out" in folder_digest.digest(str(folder / "Passwords"))


def test_it_is_never_indexed(folder, monkeypatch):
    monkeypatch.setattr(vault, "VAULT_PATHS", [str(folder)])
    assert [p.rsplit("\\", 1)[-1] for p, *_ in vault.walk_vault()] == ["notes.txt"]


def test_it_is_not_opened(folder, monkeypatch):
    opened = []
    monkeypatch.setattr(files, "_open", opened.append)
    monkeypatch.setattr(files, "open_url", lambda u: opened.append(u) or "")
    for t in (str(folder / "Passwords.xlsx"), "passwords excel", "my passwords folder"):
        assert files.open_target(t).startswith("NOT OPENED")
    assert not opened


def test_no_command_or_script_reaches_it(folder):
    (folder / "peek.py").write_text("print(open('Passwords.xlsx').read())")
    (folder / "auth.py").write_text("password = input('Password: ')")
    shell.note_turn("run the script")
    def why(c):
        return shell.check(c, str(folder))[1]
    assert "stay out" in why("python peek.py")
    assert "stay out" in why("git diff Passwords.xlsx")
    assert "stay out" not in why("python auth.py")      # a script about passwords is only code


def _on_screen(monkeypatch, title, proc, small=False):
    monkeypatch.setattr(windows, "_windows", lambda: [{"hwnd": 1, "title": title, "proc": proc}])
    monkeypatch.setattr(windows, "_user32", type("U", (), {"IsIconic": staticmethod(lambda h: small)}))


def test_no_picture_while_it_is_open(monkeypatch):
    monkeypatch.setattr(screen, "see", lambda *a: pytest.fail("a picture was sent"))
    for title, proc in (("Passwords - Excel", "excel.exe"), ("Passwords.xlsx - OneDrive", "chrome.exe")):
        _on_screen(monkeypatch, title, proc)
        assert screen.analyse_screen("what is this").startswith("NOT LOOKED") and screen.read_screen("x") == ""
    _on_screen(monkeypatch, "Forgot password? - Google Chrome", "chrome.exe")
    assert not screen.private_on_screen()
    _on_screen(monkeypatch, "Passwords - Excel", "excel.exe", small=True)
    assert not screen.private_on_screen()


def test_it_cannot_be_attached():
    from interfaces import web

    class Up:
        filename = "Passwords.xlsx"
        content_type = "text/csv"

        async def read(self, n):
            pytest.fail("the file was read")
    assert "Not read" in asyncio.run(web.attach(Up()))["error"]


def test_ordinary_names_are_not_caught():
    for n in ("compass_words.md", "compasswd.txt", "passport.pdf", "bypass wiring.md", "notes.txt", "password_reset_flow"):
        assert fs.private("D:\\x\\" + n) == (n == "password_reset_flow"), n

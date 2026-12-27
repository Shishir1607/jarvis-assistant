"""ID documents and credential files must never enter the vault index."""
import tools.vault as vault


def test_id_and_token_files_are_not_indexed(tmp_path, monkeypatch):
    for name in ("My_Aadhar_New.pdf", "aadhaar.txt", "token.txt", "tokens_notes.md"):
        (tmp_path / name).write_text("x")
    monkeypatch.setattr(vault, "VAULT_PATHS", [str(tmp_path)])
    monkeypatch.setattr(vault, "_should_skip_dir", lambda name: False)
    found = {p.replace("\\", "/").rsplit("/", 1)[-1] for p, *_ in vault.walk_vault()}
    assert found == {"tokens_notes.md"}

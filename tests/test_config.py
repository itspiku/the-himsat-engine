import re
from pathlib import Path

from himsat.config import Settings

EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"


def test_the_example_env_file_loads(monkeypatch):
    """The first step of every deployment is to copy .env.example to .env."""
    for name in re.findall(r"^(HIMSAT_\w+)=", EXAMPLE.read_text(encoding="utf-8"), re.M):
        monkeypatch.delenv(name, raising=False)
    s = Settings(_env_file=EXAMPLE)
    assert s.auto_dispatch_levels == ["high"] and s.llm_languages == ["en"] and s.admin_api_keys == []
    assert s.cors_origins == ["https://himsat.example.org"] and s.sms_provider == "none" and not s.sam_model


def test_no_comment_follows_a_value():
    """systemd's EnvironmentFile would read such a comment as part of the value."""
    lines = EXAMPLE.read_text(encoding="utf-8").splitlines()
    assert not [x for x in lines if not x.startswith("#") and "#" in x]
    known = {f"HIMSAT_{n.upper()}" for n in Settings.model_fields} | {"POSTGRES_PASSWORD"}
    assert {x.split("=")[0] for x in lines if x and not x.startswith("#")} <= known


def test_lists_accept_commas_json_and_nothing(monkeypatch):
    for text, want in (("high,medium", ["high", "medium"]), ('["high"]', ["high"]), ("", []), ("[]", [])):
        monkeypatch.setenv("HIMSAT_AUTO_DISPATCH_LEVELS", text)
        assert Settings(_env_file=None).auto_dispatch_levels == want


def test_the_database_follows_the_data_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("HIMSAT_DATABASE_URL", raising=False)
    assert Settings(_env_file=None, data_dir=tmp_path).database_url == f"sqlite:///{(tmp_path / 'himsat.db').as_posix()}"
    assert Settings(_env_file=None, data_dir=tmp_path, database_url="postgresql://x").database_url == "postgresql://x"

# promptpath: ignore-file (this file names providers on purpose)
from pathlib import Path

from promptpath.scan import effective_zone, scan

DEMO = Path(__file__).parent.parent / "examples" / "demo-app"


def providers(findings):
    return {(f.provider, effective_zone(f)) for f in findings}


def test_demo_app_reaches_three_us_providers(monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    found = providers(scan(DEMO))
    assert found == {("openai", "US"), ("anthropic", "US"), ("azure-openai", "US")}


def test_openai_base_url_redirects_sdk_to_local(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:8080/v1")
    found = providers(scan(DEMO))
    assert ("openai", "LOCAL") in found
    assert ("openai", "US") not in found
    assert ("anthropic", "US") in found


def test_comments_are_ignored(tmp_path):
    (tmp_path / "a.py").write_text("# we used to call api.openai.com here\nx = 1\n")
    assert scan(tmp_path) == []


def test_base_url_in_code_redirects(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    (tmp_path / "app.py").write_text(
        "from openai import OpenAI\nclient = OpenAI(base_url='http://localhost:8080/v1')\n")
    zones = {(f.provider, effective_zone(f)) for f in scan(tmp_path)}
    assert ("openai", "LOCAL") in zones and ("openai", "US") not in zones


def test_eu_provider(tmp_path):
    (tmp_path / "m.py").write_text("from mistralai import Mistral\n")
    assert providers(scan(tmp_path)) == {("mistral", "EU")}


def test_env_values_are_never_reported(tmp_path):
    (tmp_path / ".env").write_text("OPENAI_API_KEY=sk-secret-123\n")
    (f,) = scan(tmp_path)
    assert "sk-secret" not in f.detail


def test_exclude_and_markdown(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.py").write_text("from openai import OpenAI\n")
    (tmp_path / "README.md").write_text("Calls api.openai.com\n")
    (tmp_path / "app.py").write_text("from anthropic import Anthropic\n")
    assert providers(scan(tmp_path, ("tests",))) == {("anthropic", "US")}

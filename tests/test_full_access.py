"""Full access mode, the installed-app catalogue, shell blocking, whole-computer search and spoken replies."""
import os

import pytest

from test_agent_safety import make_ctx
from workmate.agent.control import DENY
from workmate.agent.tools import system

CATALOG = [{"name": "Calculator", "id": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"},
           {"name": "Spotify", "id": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"},
           {"name": "Visual Studio Code", "id": "Microsoft.VisualStudioCode"},
           {"name": "Command Prompt", "id": r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\cmd.exe"},
           {"name": "Windows PowerShell", "id": r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"},
           {"name": "Anaconda Prompt", "id": "Anaconda.Prompt"},
           {"name": "Windows Terminal", "id": "Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"},
           {"name": "kali-linux", "id": "KaliLinux.54290C8133FEE_ey8k8hqnwqnmg!kali"},
           {"name": "Helper", "id": "Microsoft.Something", }]


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(system, "_catalog", list(CATALOG))


def test_find_app_matches_loosely(catalog):
    assert system.find_app("calculator")["name"] == "Calculator"
    assert system.find_app("spotify")["name"] == "Spotify"
    assert system.find_app("visual studio code")["name"] == "Visual Studio Code"
    assert system.find_app("calculater")["name"] == "Calculator"          # typo / speech recognition slip


@pytest.mark.parametrize("name", ["command prompt", "cmd", "powershell", "windows powershell", "anaconda prompt",
                                  "windows terminal", "terminal", "kali", "kali-linux", "bash", "wsl"])
def test_shells_are_never_found_or_listed(catalog, name):
    assert system.find_app(name) is None
    listed = system.list_apps(None, {}).value
    assert not any(system.is_shell(n) for n in listed)


@pytest.mark.parametrize("name", ["cmd", "Command Prompt", "PowerShell", "Windows Terminal", "kali", "pwsh"])
def test_launch_app_refuses_shells(tmp_path, catalog, name):
    ctx, run, _ = make_ctx(tmp_path)
    ctx.db.set_pref("sys.full_access", "1")
    r = run.run("launch_app", {"app": name})
    assert not r.ok and "not allowed" in r.error


def test_full_access_skips_folder_and_app_prompts(tmp_path):
    (tmp_path / "deep" / "er").mkdir(parents=True)
    (tmp_path / "deep" / "er" / "note.txt").write_text("hello", encoding="utf-8")
    ctx, run, asked = make_ctx(tmp_path, decision=DENY)
    assert not run.run("read_document", {"path": str(tmp_path / "deep" / "er" / "note.txt")}).ok   # asked + denied
    ctx.db.set_pref("sys.full_access", "1")
    asked.clear()
    r = run.run("read_document", {"path": str(tmp_path / "deep" / "er" / "note.txt")})
    assert r.ok and not asked
    assert ctx.permissions.computer_control and ctx.permissions.app_allowed("spotify")


def test_full_access_still_asks_for_sensitive_actions(tmp_path):
    f = tmp_path / "keep.txt"
    f.write_text("data", encoding="utf-8")
    ctx, run, asked = make_ctx(tmp_path, decision=DENY)
    ctx.db.set_pref("sys.full_access", "1")
    r = run.run("delete_file", {"path": str(f)})
    assert not r.ok and asked and f.exists()


def test_full_access_never_writes_system_folders(tmp_path):
    ctx, run, _ = make_ctx(tmp_path)
    ctx.db.set_pref("sys.full_access", "1")
    r = run.run("write_text_file", {"path": os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "x.txt"),
                                    "content": "no"})
    assert not r.ok and "system folders" in r.error


def test_search_computer_finds_nested_files(tmp_path, monkeypatch):
    nested = tmp_path / "Work" / "2026" / "Clients"
    nested.mkdir(parents=True)
    (nested / "Budget Plan Final.xlsx").write_bytes(b"x")
    (tmp_path / "AppData").mkdir()
    (tmp_path / "AppData" / "budget plan.xlsx").write_bytes(b"x")      # skipped folder
    monkeypatch.setattr(system, "_start_dirs", lambda: [tmp_path])
    ctx, run, asked = make_ctx(tmp_path, decision=DENY)
    assert not run.run("search_computer", {"name": "budget plan"}).ok and asked    # asks when not in full access
    ctx.db.set_pref("sys.full_access", "1")
    r = run.run("search_computer", {"name": "budget plan"})
    assert r.ok and [os.path.basename(p) for p in r.value] == ["Budget Plan Final.xlsx"]


def test_open_url_only_web_addresses(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(os, "startfile", lambda p: seen.append(p), raising=False)
    ctx, run, _ = make_ctx(tmp_path)
    ctx.db.set_pref("sys.full_access", "1")
    assert run.run("open_url", {"url": "youtube.com"}).ok and seen == ["https://youtube.com"]
    assert not run.run("open_url", {"url": r"C:\Windows\System32\cmd.exe"}).ok
    assert not run.run("open_url", {"url": "file:///C:/x.bat"}).ok and len(seen) == 1


def test_system_info(tmp_path):
    ctx, run, _ = make_ctx(tmp_path)
    r = run.run("system_info", {})
    assert r.ok and "Memory" in r.summary and "Date and time" in r.summary


def test_speech_text_is_readable():
    from workmate.agent.core import speech_text
    out = speech_text("**Done!** I opened `C:\\Users\\me\\Desktop\\report.pdf` for you.\n\nFiles:\n- C:\\a.xlsx")
    assert "**" not in out and "`" not in out and "Files" not in out and "C:\\" not in out
    assert out.startswith("Done!")

def test_speech_keeps_folder_names_with_spaces(tmp_path):
    from workmate.agent.core import speech_text
    d = tmp_path / "My Big Folder"
    d.mkdir()
    assert speech_text(f"README.md was found in {d} and is now open.") == \
        "README.md was found in My Big Folder and is now open."
    assert speech_text(r"Saved to C:\nowhere\x\report.pdf.") == "Saved to report.pdf."

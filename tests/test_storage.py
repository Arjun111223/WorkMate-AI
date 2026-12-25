from workmate.core.settings import Settings
from workmate.storage.database import Database


def test_messages_and_activity_roundtrip():
    db = Database(":memory:")
    db.add_message("user", "hello")
    db.add_message("assistant", "hi there")
    msgs = db.recent_messages()
    assert [m.role for m in msgs] == ["user", "assistant"]
    assert db.recent_user_requests()[0].text == "hello"
    db.add_activity("started", "system")
    db.add_activity("stop pressed", "security")
    assert db.recent_activity(1)[0].text == "stop pressed"
    assert [a.text for a in db.recent_activity(10, "system")] == ["started"]
    db.clear_activity(keep_security=True)
    assert [a.category for a in db.recent_activity()] == ["security"]


def test_preferences_hide_system_keys():
    db = Database(":memory:")
    db.set_pref("report format", "Word")
    db.set_pref("report format", "Excel")
    db.set_pref("sys.computer_control", "1")
    assert db.get_pref("report format") == "Excel"
    assert db.all_prefs() == {"report format": "Excel"}
    assert db.counts()["preferences"] == 1
    db.delete_pref("report format")
    assert db.get_pref("report format", "none") == "none"


def test_folder_permissions():
    db = Database(":memory:")
    db.set_folder_permission(r"C:\Docs", True, False)
    db.set_folder_permission(r"C:\Docs", True, True)
    perms = db.folder_permissions()
    assert len(perms) == 1 and perms[0].can_write
    db.remove_folder_permission(r"C:\Docs")
    assert db.folder_permissions() == []


def test_settings_roundtrip_and_sanitise(tmp_path):
    p = tmp_path / "settings.json"
    s = Settings.load(p)
    assert s.character_size == "medium" and s.always_on_top
    s.character_size = "large"
    s.position = [10, 20]
    s.save()
    s2 = Settings.load(p)
    assert s2.character_size == "large" and s2.position == [10, 20]
    p.write_text('{"character_size": "huge", "fps": 999, "position": "x"}', encoding="utf-8")
    s3 = Settings.load(p)
    assert (s3.character_size, s3.fps, s3.position) == ("medium", 30, None)

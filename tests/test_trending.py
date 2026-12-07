import time

from storypipe import trending


def test_manual_context_and_staleness(tmp_path, monkeypatch):
    monkeypatch.setattr(trending, "MANUAL_PATH", tmp_path / "manual.md")
    assert trending.manual_context() is None
    assert trending.manual_is_stale() is True

    trending.MANUAL_PATH.write_text("trending sound: XYZ\n")
    assert trending.manual_context() == "trending sound: XYZ"
    assert trending.manual_is_stale() is False

    old = time.time() - 8 * 24 * 3600
    import os
    os.utime(trending.MANUAL_PATH, (old, old))
    assert trending.manual_is_stale() is True


def test_remind_if_stale_prints_when_stale(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(trending, "MANUAL_PATH", tmp_path / "manual.md")
    trending.remind_if_stale()
    assert "trending/manual.md" in capsys.readouterr().out

    trending.MANUAL_PATH.write_text("fresh\n")
    capsys.readouterr()
    trending.remind_if_stale()
    assert capsys.readouterr().out == ""

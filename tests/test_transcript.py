import pytest

from storypipe import cli, transcript


def test_phrase_across_segments_but_not_silence():
    data = [(1, 1, 2, "Don't"), (2, 2.1, 3, "STOP!"), (3, 7, 8, "now")]
    assert list(transcript.matches(data, "DON’T stop")) == [(1, 3, "Don't STOP!")]
    assert not list(transcript.matches(data, "stop now"))
    assert not list(transcript.matches(data, "sto"))
    with pytest.raises(SystemExit):
        list(transcript.matches(data, "?!"))


def test_local_recognition_does_not_sample_random_fallbacks(monkeypatch):
    import sys
    from types import SimpleNamespace

    options = {}

    class LocalSpeech:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, samples, **kwargs):
            options.update(kwargs)
            return [], None

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=LocalSpeech))
    monkeypatch.setitem(sys.modules, "soundfile", SimpleNamespace(read=lambda *a, **kw: ([], 16000)))
    monkeypatch.setattr(transcript.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))
    assert not list(transcript.recognize("recording.mov", 1))
    assert options.get("temperature") == 0
    assert options["word_timestamps"]


def test_project_search_cache(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "duo"
    folder.mkdir()
    video = folder / "duo.mov"
    video.write_bytes(b"first")
    (folder / "project.yaml").write_text("recording: duo.mov\n")
    monkeypatch.setattr(cli.config, "load", lambda: {"projects_dir": tmp_path})
    calls = []

    def recognize(path, track):
        assert path == video
        calls.append(track)
        return [(1, 59.9, 60.4, "Hello!"), (1, 60.5, 61, "there")]

    monkeypatch.setattr(transcript, "recognize", recognize)
    args = ["transcript", str(video)]
    cli.main(args)
    assert capsys.readouterr().out == "00:59.900 01:01.000 Hello! there\n"
    cli.main(args + ["--query", "hello"])
    assert capsys.readouterr().out == "00:59.900 01:00.400 Hello! there\n"
    assert calls == [1]
    cli.main(args + ["--track", "2"])
    cli.main(args + ["--force"])
    video.write_bytes(b"changed recording")
    cli.main(args)
    assert calls == [1, 2, 1, 1]

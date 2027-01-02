package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

// Storydesk and storypipe/sound.py agree on which songs are new: the board reads the sidecar the real
// Python import writes, so an imported song never starts a second import.
func TestPendingSongsMatchPythonImport(t *testing.T) {
	repo, _ := filepath.Abs("..")
	python := filepath.Join(repo, ".venv/bin/python")
	if _, err := os.Stat(python); err != nil {
		t.Skip("requires the storypipe venv")
	}
	if _, err := exec.LookPath("ffmpeg"); err != nil {
		t.Skip("requires FFmpeg")
	}
	root := t.TempDir()
	music := filepath.Join(root, songsDir)
	os.MkdirAll(music, 0o755)
	song := filepath.Join(music, "Artist - Song (Lyrics).mp3")
	if out, err := exec.Command("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=300:d=20", song).CombinedOutput(); err != nil {
		t.Fatalf("%s: %v", out, err)
	}
	os.WriteFile(filepath.Join(music, "notes.txt"), []byte("not a song"), 0o644)
	if got := pendingSongs(root); len(got) != 1 || got[0] != songsDir+"/Artist - Song (Lyrics).mp3" {
		t.Fatalf("before import: %v", got)
	}
	script := "import sys; from pathlib import Path; from storypipe import sound; root = Path(sys.argv[1]); " +
		"sound.ROOT = root; sys.exit(sound.sync({'sounds': {'dir': root / 'assets/sounds'}}))"
	cmd := exec.Command(python, "-c", script, root)
	cmd.Dir = repo
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("%s: %v", out, err)
	}
	if got := pendingSongs(root); len(got) != 0 {
		t.Fatalf("after import: %v", got)
	}
	tracks := scanMusic(root)
	if len(tracks) != 1 || tracks[0].Name != "artist-song" || tracks[0].Len < 19.9 || tracks[0].Len > 20.1 {
		t.Fatalf("picker: %+v", tracks)
	}
}

func TestImportSongsRunsOncePerFolderState(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, songsDir), 0o755)
	os.WriteFile(filepath.Join(root, songsDir, "a.mp3"), []byte("x"), 0o644)
	s := &server{root: root}
	s.importSongs()
	path := filepath.Join(root, songsDir, "a.mp3")
	info, _ := os.Stat(path)
	os.WriteFile(path, []byte("more"), 0o644)
	os.Chtimes(path, info.ModTime(), info.ModTime())
	s.importSongs()
	if len(s.jobs) != 0 {
		t.Fatal("imported a growing file")
	}
	s.importSongs()
	if len(s.jobs) != 1 || s.jobs[0].Kind != "sound-import" {
		t.Fatal("stable file not imported")
	}
	retry := &server{root: root, songsSeen: s.songsSeen, songsTried: s.songsTried}
	retry.importSongs()
	if len(retry.jobs) != 0 {
		t.Fatal("retried unchanged failed import")
	}
}

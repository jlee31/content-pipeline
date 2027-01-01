package main

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"testing"
)

func TestBoardReadsPythonHandPostTracking(t *testing.T) {
	root := t.TempDir()
	for _, d := range []string{storiesDir, scriptsDir, reviewDir, "work"} {
		if err := os.MkdirAll(filepath.Join(root, d), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	os.WriteFile(filepath.Join(root, storiesDir, "hand.md"), []byte("Hand post story\nbody"), 0o644)
	os.WriteFile(filepath.Join(root, scriptsDir, "hand.md"), []byte("title: Hand post story\nhook: I posted this by hand.\n---\nbody"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "hand-post-story.mp4"), []byte("mp4"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "hand-post-story.txt"), []byte("Hand post story\n"), 0o644)

	repo, err := filepath.Abs("..")
	if err != nil {
		t.Fatal(err)
	}
	py := filepath.Join(repo, ".venv", "bin", "python")
	if _, err := os.Stat(py); err != nil {
		t.Skip("no .venv; run from a checkout with storypipe's venv set up")
	}
	script := `
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from storypipe import config, handpost
cfg = config.load()
root = Path(sys.argv[2])
cfg = {**cfg, "review_dir": root / "output/review", "work_dir": root / "work",
       "posted_file": root / "posted.txt",
       "publish": {**(cfg.get("publish") or {}), "intended": ["youtube", "tiktok", "instagram"]}}
handpost.record(cfg, "hand-post-story", "youtube", url="https://youtu.be/handYT01", by="alex",
                at="2026-12-24T15:00:00+00:00")
print((root / "work" / "post-tracking.json").read_text())
`
	cmd := exec.Command(py, "-c", script, repo, root)
	cmd.Dir = repo
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("python handpost: %v\n%s", err, out)
	}

	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	board := s.board()
	raw, _ := json.Marshal(board["tracking"])
	var tracking postTracking
	if err := json.Unmarshal(raw, &tracking); err != nil {
		t.Fatal(err)
	}
	item, ok := tracking.Items["hand-post-story"]
	if !ok {
		t.Fatalf("tracking missing python item: %s", raw)
	}
	if len(item.Recorded) != 1 || item.Recorded[0] != "youtube" {
		t.Fatalf("recorded = %v", item.Recorded)
	}
	if len(item.Missing) != 2 {
		t.Fatalf("missing = %v", item.Missing)
	}

	stories, _ := board["stories"].([]storyJSON)
	var found *storyJSON
	for i := range stories {
		if stories[i].ID == "hand-post-story" {
			found = &stories[i]
			break
		}
	}
	if found == nil {
		t.Fatalf("story not on board: %+v", stories)
	}
	if len(found.Recorded) != 1 || found.Recorded[0] != "youtube" || !contains(found.MissingPlatforms, "tiktok") {
		t.Fatalf("story tracking: %+v", found)
	}
	if _, err := os.Stat(filepath.Join(root, reviewDir, "hand-post-story.mp4")); err != nil {
		t.Fatal("review file was removed before every platform was recorded")
	}
}

func TestHandPostRequiresPlatformAndURL(t *testing.T) {
	root := t.TempDir()
	for _, d := range []string{storiesDir, scriptsDir, reviewDir} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	os.WriteFile(filepath.Join(root, storiesDir, "hand.md"), []byte("Hand post story\nbody"), 0o644)
	os.WriteFile(filepath.Join(root, scriptsDir, "hand.md"), []byte("title: Hand post story\nhook: Hook.\n---\nbody"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "hand-post-story.mp4"), []byte("mp4"), 0o644)
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}

	if _, err := s.act(action{Do: "hand-post", Key: "hand", Platform: "youtube"}); err == nil {
		t.Fatal("hand-post without URL or remote id should fail")
	}
	if _, err := s.act(action{Do: "hand-post", Key: "hand", URL: "https://youtu.be/handYT01"}); err == nil {
		t.Fatal("hand-post without platform should fail")
	}
}

func TestUnpostNeedsAKnownPlatform(t *testing.T) {
	root := t.TempDir()
	for _, d := range []string{storiesDir, scriptsDir, reviewDir} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	os.WriteFile(filepath.Join(root, storiesDir, "hand.md"), []byte("Hand post story\nbody"), 0o644)
	os.WriteFile(filepath.Join(root, scriptsDir, "hand.md"), []byte("title: Hand post story\nhook: Hook.\n---\nbody"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "hand-post-story.mp4"), []byte("mp4"), 0o644)
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}

	for _, platform := range []string{"", "vimeo", "--force"} {
		if _, err := s.act(action{Do: "unpost", Key: "hand", Platform: platform}); err == nil {
			t.Fatalf("unpost with platform %q should fail", platform)
		}
	}
	if _, err := s.act(action{Do: "meme-unpost", Key: "nope", Platform: "youtube"}); err == nil {
		t.Fatal("unpost of an unknown meme should fail")
	}
}

func contains(list []string, want string) bool {
	for _, v := range list {
		if v == want {
			return true
		}
	}
	return false
}

func TestBoardSendsANewStorysPostToRead(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, storiesDir), 0o755); err != nil {
		t.Fatal(err)
	}
	post := "AITA for keeping my seat\n\nI booked it.\r\n\r\nShe cried\nat the gate.\n"
	if err := os.WriteFile(filepath.Join(root, storiesDir, "1230-01.md"), []byte(post), 0o644); err != nil {
		t.Fatal(err)
	}
	s := &server{root: root, durs: map[string]float64{}}
	got := s.board()["stories"].([]storyJSON)
	if len(got) != 1 || got[0].Hook != "AITA for keeping my seat" || got[0].Words != 8 {
		t.Fatalf("new story = %+v", got)
	}
	if want := []string{"I booked it.", "She cried\nat the gate."}; !reflect.DeepEqual(got[0].Body, want) {
		t.Fatalf("body = %q, want %q", got[0].Body, want)
	}
}

package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestPathsMatchConfig(t *testing.T) {
	b, err := os.ReadFile("../config.yaml")
	if err != nil {
		t.Fatal(err)
	}
	cfg := string(b)
	for _, want := range []string{"stories_dir: " + storiesDir, "scripts_dir: " + scriptsDir, "review_dir: " + reviewDir,
		"projects_dir: " + projectsDir, "cuts_dir: " + cutsDir, "dir: " + memesDir, "- " + recordingsDir, "dir: " + musicDir} {
		if !strings.Contains(cfg, want) {
			t.Errorf("config.yaml has no %q: update desk/paths.go", want)
		}
	}
}

func TestFootageListsSymlinkedLegacyFolderOnce(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, recordingsDir), 0o755)
	os.WriteFile(filepath.Join(root, recordingsDir, "rec.mov"), nil, 0o644)
	os.MkdirAll(filepath.Join(root, legacyVideos), 0o755)
	os.Symlink(filepath.Join("..", recordingsDir), filepath.Join(root, legacyVideos, "gta6"))
	got := scanFootage(root, nil)
	if len(got) != 1 || got[0].File != filepath.Join(recordingsDir, "rec.mov") {
		t.Fatalf("footage = %+v", got)
	}
}

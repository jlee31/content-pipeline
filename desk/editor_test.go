package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestEditedOpen(t *testing.T) {
	s := studioFixture(t)
	file := filepath.Join(s.root, testFolder, "memes", "edit.md")
	draft := "clip: " + testVideo + "\nstart: 0\nend: 0.6\ncaption: Hello\n---\n"
	write := func(path, text string) {
		t.Helper()
		if err := os.WriteFile(path, []byte(text), 0755); err != nil {
			t.Fatal(err)
		}
	}
	write(file, "invalid saved text")
	write(filepath.Join(s.root, "open"), "#!/bin/sh\necho \"$@\" > \"$OPEN_LOG\"\n")
	t.Setenv("OPEN_LOG", filepath.Join(s.root, "opened"))
	t.Setenv("PATH", s.root+":"+os.Getenv("PATH"))
	body, _ := json.Marshal(map[string]string{"draft": draft})
	a := action{Do: "meme-open-capcut", Text: string(body)}
	if _, err := s.act(a); err == nil {
		t.Fatal("accepted missing ID")
	}
	a.Key = "edit"
	write(filepath.Join(s.root, "posted.txt"), "edit\n")
	if _, err := s.act(a); err == nil {
		t.Fatal("accepted posted meme")
	}
	write(filepath.Join(s.root, "posted.txt"), "")
	if _, err := s.act(a); err != nil {
		t.Fatal(err)
	}
	j := waitJob(t, s, a.Key)
	opened, _ := os.ReadFile(os.Getenv("OPEN_LOG"))
	realRoot, _ := filepath.EvalSymlinks(s.root)
	if !j.OK || !strings.HasPrefix(string(opened), "-a CapCut "+filepath.Join(realRoot, "work/editor-export/edit/edit-")) {
		t.Fatalf("%s %v", opened, j.Lines)
	}
}

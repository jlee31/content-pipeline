package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestEditedOpen(t *testing.T) {
	for _, editor := range []string{"capcut", "palmier"} {
		t.Run(editor, func(t *testing.T) { testEditedOpen(t, editor) })
	}
}

func testEditedOpen(t *testing.T, editor string) {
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
	write(filepath.Join(filepath.Dir(file), ".edit.editor-session.md"), draft)
	if len(scanMemes(s.root)) != 1 {
		t.Fatal("temporary draft leaked onto board")
	}
	if editor == "palmier" {
		fixtures, _ := filepath.Abs("../tests")
		t.Setenv("PYTHONPATH", s.root+":"+fixtures)
		write(filepath.Join(s.root, "sitecustomize.py"), "from storypipe import palmier\nfrom fake_editor import FakePalmier\npalmier.Palmier = FakePalmier\nfrom storypipe import agent\nfrom pathlib import Path\nagent.revise_meme=lambda cfg,path,notes,draft,llm: Path(path).write_text(draft.replace('Hello','Changed'))\n")
	}
	write(filepath.Join(s.root, "open"), "#!/bin/sh\necho \"$@\" >> \"$OPEN_LOG\"\n")
	t.Setenv("OPEN_LOG", filepath.Join(s.root, "opened"))
	t.Setenv("PATH", s.root+":"+os.Getenv("PATH"))
	body, _ := json.Marshal(map[string]string{"draft": draft})
	a := action{Do: "meme-open-" + editor, Text: string(body)}
	if _, err := s.act(a); err == nil {
		t.Fatal("accepted missing ID")
	}
	a.Key = "edit"
	revise := action{Do: "meme-revise", Key: a.Key, Text: draft, Notes: "change caption", Reopen: true}
	if _, err := s.act(revise); err == nil {
		t.Fatal("accepted reopen without handoff")
	}
	write(filepath.Join(s.root, "posted.txt"), "edit\n")
	if _, err := s.act(a); err == nil {
		t.Fatal("accepted posted meme")
	}
	write(filepath.Join(s.root, "posted.txt"), "")
	if _, err := s.act(a); err != nil {
		t.Fatal(err)
	}
	j := waitJob(t, s, a.Key)
	current, err := s.currentEdit()
	realFile, _ := filepath.EvalSymlinks(file)
	if err != nil || current.Meme != a.Key || current.File != realFile || current.Editor != editor || current.At.IsZero() || (current.Timeline != nil) != (editor == "palmier") {
		t.Fatalf("%+v %v %v", current, err, j.Lines)
	}
	opened, _ := os.ReadFile(os.Getenv("OPEN_LOG"))
	if editor == "palmier" {
		if !j.OK || strings.TrimSpace(string(opened)) != "-a PalmierPro" || !strings.Contains(j.Lines[len(j.Lines)-1], "layout") {
			t.Fatalf("%s %v", opened, j.Lines)
		}
		write(os.Getenv("OPEN_LOG"), "")
		if _, err := s.act(revise); err != nil {
			t.Fatal(err)
		}
		again := waitJob(t, s, a.Key)
		reopened, _ := os.ReadFile(os.Getenv("OPEN_LOG"))
		if !again.OK || string(reopened) != string(opened) {
			t.Fatalf("%s %v", reopened, again.Lines)
		}
		return
	}
	realRoot, _ := filepath.EvalSymlinks(s.root)
	calls := strings.Split(strings.TrimSpace(string(opened)), "\n")
	prefix := filepath.Join(realRoot, "work/editor-export/edit/edit-")
	// CapCut ignores the file it is opened with, so the export is also revealed for dragging in.
	if !j.OK || len(calls) != 2 || !strings.HasPrefix(calls[0], "-a CapCut "+prefix) || !strings.HasPrefix(calls[1], "-R "+prefix) {
		t.Fatalf("%s %v", opened, j.Lines)
	}
}

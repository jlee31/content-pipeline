package main

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

type editorResult struct {
	Video     string
	Meme      string
	Duration  float64
	Timeline  string
	Layers    int
	Fallbacks []string
}

func (s *server) openEdited(m *Meme, action, text string) (string, error) {
	if m.Status == "posted" || s.safe(m.File) == "" {
		return "", fmt.Errorf("this draft cannot be opened for editing")
	}
	var in struct{ Draft string }
	if json.Unmarshal([]byte(text), &in) != nil || strings.TrimSpace(in.Draft) == "" || len(in.Draft) > 32000 || strings.ContainsRune(in.Draft, 0) {
		return "", fmt.Errorf("invalid meme draft")
	}
	f, err := os.CreateTemp("", "storydesk-editor-*.txt")
	if err != nil {
		return "", err
	}
	_, err = f.WriteString(in.Draft)
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		os.Remove(f.Name())
		return "", err
	}
	command, title := "editor-export", "CapCut edits: "
	if action == "meme-open-palmier" {
		command, title = "palmier-edit", "Palmier edits: "
	}
	j := s.start(title+m.ID, m.ID, action)
	go func() {
		defer os.Remove(f.Name())
		ok := s.runStorypipe(j, command, m.File, "--draft-file", f.Name())
		if ok {
			ok = s.launchEditor(j)
		}
		s.finish(j, ok)
	}()
	return "preparing " + m.ID, nil
}

func (s *server) launchEditor(j *Job) bool {
	var result editorResult
	if len(j.Lines) == 0 || json.Unmarshal([]byte(j.Lines[len(j.Lines)-1]), &result) != nil {
		s.log(j, "invalid editor response")
		return false
	}
	if j.Kind == "meme-open-palmier" {
		if result.Timeline == "" || result.Layers < 1 {
			s.log(j, "missing Palmier timeline")
			return false
		}
		if err := exec.Command("open", "-a", "PalmierPro").Run(); err != nil {
			s.log(j, err.Error())
			return false
		}
		message := fmt.Sprintf("Palmier opened %d layers", result.Layers)
		if len(result.Fallbacks) > 0 {
			message += " · baked into video: " + strings.Join(result.Fallbacks, ", ")
		}
		s.log(j, message)
		return true
	}
	if result.Video == "" || result.Meme != j.Key {
		s.log(j, "invalid editor response")
		return false
	}
	// CapCut opens to its home screen and ignores a file handed to it, so reveal the export to drag in.
	launched := exec.Command("open", "-a", "CapCut", result.Video).Run() == nil
	if err := exec.Command("open", "-R", result.Video).Run(); err != nil {
		s.log(j, err.Error())
		return false
	}
	if launched {
		s.log(j, "CapCut is open; drag "+filepath.Base(result.Video)+" from Finder into Create project")
	} else {
		s.log(j, "CapCut isn't installed as \"CapCut\"; revealed the edited clip in Finder instead")
	}
	return true
}

type currentEdit struct {
	Meme, File, Editor string
	Timeline           *string
	At                 time.Time
}

func (s *server) currentEdit() (currentEdit, error) {
	var current currentEdit
	data, err := os.ReadFile(filepath.Join(s.root, "work/editor-export/current.json"))
	if err == nil {
		err = json.Unmarshal(data, &current)
	}
	return current, err
}

// Pin the destination before the revision so another handoff cannot redirect it.
func (s *server) reviseAndOpen(m *Meme, args []string) (string, error) {
	current, err := s.currentEdit()
	file, fileErr := filepath.EvalSymlinks(s.safe(m.File))
	if err != nil || fileErr != nil || current.Meme != m.ID || current.File != file || (current.Editor != "capcut" && current.Editor != "palmier") {
		return "", fmt.Errorf("open this draft in an editor first")
	}
	command := "editor-export"
	if current.Editor == "palmier" {
		command = "palmier-edit"
	}
	j := s.start("revise and reopen "+m.ID, m.ID, "meme-open-"+current.Editor)
	go func() {
		ok := s.runStorypipe(j, args...) && s.runStorypipe(j, command, m.File) && s.launchEditor(j)
		s.finish(j, ok)
	}()
	return "revising " + m.ID, nil
}

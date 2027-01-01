package main

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"strings"
)

type editorResult struct {
	Video    string
	Meme     string
	Duration float64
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
	j := s.start("CapCut edits: "+m.ID, m.ID, action)
	go func() {
		defer os.Remove(f.Name())
		ok := s.runStorypipe(j, "editor-export", m.File, "--draft-file", f.Name())
		if ok {
			ok = s.launchEditor(j)
		}
		s.finish(j, ok)
	}()
	return "preparing " + m.ID, nil
}

func (s *server) launchEditor(j *Job) bool {
	var result editorResult
	if len(j.Lines) == 0 || json.Unmarshal([]byte(j.Lines[len(j.Lines)-1]), &result) != nil || result.Video == "" || result.Meme != j.Key {
		s.log(j, "invalid editor response")
		return false
	}
	if err := exec.Command("open", "-a", "CapCut", result.Video).Run(); err != nil {
		if err := exec.Command("open", "-R", result.Video).Run(); err != nil {
			s.log(j, err.Error())
			return false
		}
		s.log(j, "CapCut isn't installed as \"CapCut\"; revealed the cut clip in Finder instead")
	}
	return true
}

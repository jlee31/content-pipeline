package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// Opening a cached transcript and adjusting boundaries are short reads. The other
// actions are cancellable jobs, so long renders need no long-lived WebKit request.
func (s *server) studioAction(a action) (string, error) {
	switch a.Notes {
	case "open", "snap", "transcribe", "scenes", "preview", "save", "rank", "hooks":
	default:
		return "", fmt.Errorf("unknown Studio action")
	}
	if len(a.Text) > 1024*1024 || !json.Valid([]byte(a.Text)) {
		return "", fmt.Errorf("invalid Studio request")
	}
	s.projectMu.Lock()
	defer s.projectMu.Unlock()
	p := projectOf(s.root, s.safe(a.Key))
	if p == nil || p.Missing || p.Video != a.Key {
		return "", fmt.Errorf("select an existing project recording")
	}
	if a.Notes == "open" || a.Notes == "snap" {
		ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
		defer cancel()
		return s.runStudio(ctx, a)
	}
	if s.keyBusy(a.Key) {
		return "", fmt.Errorf("this recording already has a job in progress")
	}
	j := s.start("Studio · "+a.Notes+" · "+p.Name, a.Key, "studio")
	go func() {
		ctx, cancel := context.WithTimeout(j.ctx, maxJob)
		defer cancel()
		reply, err := s.runStudio(ctx, a)
		if err != nil {
			s.log(j, err.Error())
		} else {
			s.mu.Lock()
			j.studioReply = reply
			s.mu.Unlock()
		}
		s.finish(j, err == nil)
	}()
	return strconv.Itoa(j.ID), nil
}

func (s *server) runStudio(ctx context.Context, a action) (string, error) {
	cmd := exec.CommandContext(ctx, filepath.Join(s.root, ".venv/bin/python"), "-m", "storypipe.studio", a.Notes, a.Key)
	cmd.Dir = s.root
	cmd.Stdin = strings.NewReader(a.Text)
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Cancel = func() error { return syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }
	cmd.WaitDelay = 10 * time.Second
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	data, err := cmd.Output()
	if err != nil {
		if ctx.Err() != nil {
			return "", ctx.Err()
		}
		// Runtime warnings and FFmpeg diagnostics can precede the final user-facing error.
		lines := strings.Split(strings.TrimSpace(stderr.String()), "\n")
		msg := lines[len(lines)-1]
		if msg == "" {
			msg = err.Error()
		}
		return "", fmt.Errorf("studio %s: %.500s", a.Notes, msg)
	}
	if !json.Valid(data) || len(data) == 0 || data[0] != '{' {
		return "", fmt.Errorf("invalid Studio response")
	}
	return strings.TrimSpace(string(data)), nil
}

func (s *server) studioResult(a action) (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, j := range s.jobs {
		if j.Kind != "studio" || a.Key != j.Key || strconv.Itoa(j.ID) != a.Text {
			continue
		}
		if j.Canceled {
			return "", fmt.Errorf("studio job canceled")
		}
		if j.Running {
			return "", nil
		}
		if j.OK {
			return j.studioReply, nil
		}
		if len(j.Lines) > 0 {
			return "", fmt.Errorf("%s", j.Lines[len(j.Lines)-1])
		}
		return "", fmt.Errorf("studio job failed")
	}
	return "", fmt.Errorf("studio result expired, reopen the project")
}

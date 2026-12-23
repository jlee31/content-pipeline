package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const statsRefreshInterval = 20 * time.Hour

func (s *server) statsReport() (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, filepath.Join(s.root, ".venv/bin/python"), "-m", "storypipe", "stats", "--json")
	cmd.Dir = s.root
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		if detail := strings.TrimSpace(stderr.String()); detail != "" {
			line := detail[strings.LastIndex(detail, "\n")+1:]
			return "", fmt.Errorf("could not read YouTube stats: %s", line)
		}
		return "", fmt.Errorf("could not read YouTube stats: %w", err)
	}
	var report struct {
		Rows       []json.RawMessage `json:"rows"`
		LastPulled time.Time         `json:"last_pulled"`
	}
	if err := json.Unmarshal(out, &report); err != nil {
		return "", fmt.Errorf("invalid YouTube stats report: %w", err)
	}
	if len(report.Rows) != 0 && time.Since(report.LastPulled) >= statsRefreshInterval {
		s.startStatsPull(true)
	}
	return string(out), nil
}

func (s *server) startStatsPull(automatic bool) bool {
	s.statsMu.Lock()
	defer s.statsMu.Unlock()
	if s.busy("stats-pull") || (automatic && time.Since(s.statsAttempt) < statsRefreshInterval) {
		return false
	}
	s.statsAttempt = time.Now()
	s.storypipe("YouTube stats", "youtube-stats", "stats-pull", "stats", "pull")
	return true
}

package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os"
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
			return "", fmt.Errorf("could not read stats: %s", line)
		}
		return "", fmt.Errorf("could not read stats: %w", err)
	}
	var report struct {
		Rows       []json.RawMessage `json:"rows"`
		LastPulled time.Time         `json:"last_pulled"`
	}
	if err := json.Unmarshal(out, &report); err != nil {
		return "", fmt.Errorf("invalid stats report: %w", err)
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
	s.storypipe("platform stats", "youtube-stats", "stats-pull", "stats", "pull")
	return true
}

func (s *server) statsEnter(text string) (string, error) {
	var in struct {
		Item           string   `json:"item_id"`
		Platform       string   `json:"platform"`
		Views          *float64 `json:"views"`
		Likes          *float64 `json:"likes"`
		Comments       *float64 `json:"comments"`
		Shares         *float64 `json:"shares"`
		Saves          *float64 `json:"saves"`
		Reach          *float64 `json:"reach"`
		AvgViewSeconds *float64 `json:"avg_view_seconds"`
		AvgViewPct     *float64 `json:"avg_view_pct"`
		PublicAt       string   `json:"public_at"`
		Privacy        string   `json:"privacy"`
	}
	if err := json.Unmarshal([]byte(text), &in); err != nil {
		return "", fmt.Errorf("stats entry must be JSON")
	}
	if in.Item == "" || in.Platform == "" {
		return "", fmt.Errorf("stats entry needs item_id and platform")
	}
	args := []string{"stats", "enter", "--item", in.Item, "--platform", in.Platform}
	add := func(flag string, value *float64) {
		if value != nil {
			args = append(args, flag, fmt.Sprintf("%g", *value))
		}
	}
	add("--views", in.Views)
	add("--likes", in.Likes)
	add("--comments", in.Comments)
	add("--shares", in.Shares)
	add("--saves", in.Saves)
	add("--reach", in.Reach)
	add("--avg-view-seconds", in.AvgViewSeconds)
	add("--avg-view-pct", in.AvgViewPct)
	if in.PublicAt != "" {
		args = append(args, "--public-at", in.PublicAt)
	}
	if in.Privacy != "" {
		args = append(args, "--privacy", in.Privacy)
	}
	return s.statsPython(args...)
}

func (s *server) statsImport(text string) (string, error) {
	if strings.TrimSpace(text) == "" {
		return "", fmt.Errorf("paste a CSV with item_id and platform columns")
	}
	tmp, err := os.CreateTemp("", "storydesk-stats-*.csv")
	if err != nil {
		return "", err
	}
	defer os.Remove(tmp.Name())
	if _, err := tmp.WriteString(text); err != nil {
		tmp.Close()
		return "", err
	}
	tmp.Close()
	return s.statsPython("stats", "import", tmp.Name())
}

func (s *server) statsPython(args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, filepath.Join(s.root, ".venv/bin/python"), append([]string{"-m", "storypipe"}, args...)...)
	cmd.Dir = s.root
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		if detail := strings.TrimSpace(stderr.String()); detail != "" {
			return "", fmt.Errorf("%s", detail[strings.LastIndex(detail, "\n")+1:])
		}
		if text := strings.TrimSpace(string(out)); text != "" {
			return "", fmt.Errorf("%s", text)
		}
		return "", err
	}
	return strings.TrimSpace(string(out)), nil
}

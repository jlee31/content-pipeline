package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// Leet is one narrated LeetCode animation in content/leetcode/<Slug>/ (made by `storypipe leet`).
type Leet struct {
	Slug     string
	Title    string  // first line of request.md
	Request  string  // all of request.md: question + notes
	Building bool    // content/leetcode/<slug>/.building exists: a leet job is running
	Video    string  // absolute path of the rendered mp4, "" if none
	Seconds  float64 // from result.json
	Error    string  // last run's failure, from result.json
	Staged   bool    // review/leet-<slug>.mp4 exists: ready for `upload`
	Posted   bool    // leet-<slug> is in posted.txt
}

// ID is the review/ + posted.txt name.
func (l Leet) ID() string { return "leet-" + l.Slug }

func (l Leet) Status() string {
	switch {
	case l.Building:
		return "building"
	case l.Posted:
		return "posted"
	case l.Staged:
		return "staged"
	case l.Error != "" && l.Video == "":
		return "failed"
	case l.Video != "":
		return "rendered"
	}
	return "new"
}

func scanLeet(root string) []Leet {
	dir := filepath.Join(root, leetDir)
	entries, _ := os.ReadDir(dir)
	posted := map[string]bool{}
	if b, err := os.ReadFile(filepath.Join(root, "posted.txt")); err == nil {
		for _, id := range strings.Fields(string(b)) {
			posted[id] = true
		}
	}
	var out []Leet
	for _, e := range entries {
		name := e.Name()
		if !e.IsDir() || name == "common" || strings.HasPrefix(name, ".") {
			continue
		}
		d := filepath.Join(dir, name)
		l := Leet{Slug: name, Title: name}
		if req, err := os.ReadFile(filepath.Join(d, "request.md")); err == nil {
			l.Request = string(req)
			first, _, _ := strings.Cut(l.Request, "\n")
			if t := strings.TrimSpace(strings.TrimPrefix(first, "#")); t != "" {
				l.Title = t
			}
		}
		_, err := os.Stat(filepath.Join(d, ".building"))
		l.Building = err == nil
		var res struct {
			Video   string  `json:"video"`
			Seconds float64 `json:"seconds"`
			Error   string  `json:"error"`
		}
		if b, err := os.ReadFile(filepath.Join(d, "result.json")); err == nil && json.Unmarshal(b, &res) == nil {
			l.Seconds, l.Error = res.Seconds, res.Error
			if res.Video != "" && mtime(filepath.Join(root, res.Video)) != 0 {
				l.Video = filepath.Join(root, res.Video)
			}
		}
		if l.Video == "" { // made by hand, no result.json
			if mp4s, _ := filepath.Glob(filepath.Join(d, "output", "*.mp4")); len(mp4s) > 0 {
				l.Video = mp4s[0]
			}
		}
		l.Posted = posted[l.ID()]
		l.Staged = mtime(filepath.Join(root, reviewDir, l.ID()+".mp4")) != 0
		out = append(out, l)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Slug < out[j].Slug })
	return out
}

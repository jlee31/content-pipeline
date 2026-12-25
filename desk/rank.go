package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// Ranker feedback. What the user does here that says "I want this moment" or "I don't" goes to
// work/rank/events.jsonl, one JSON object per line. The ranker notebooks (docs/research/feedback.py) turn the events
// into keep/skip labels next time they rank that recording. Memes and flags already on disk count as keeps
// without an event; only things that leave no trace (a deleted draft, K / X in the player) are logged.

const rankEventsFile = "work/rank/events.jsonl"

type RankEvent struct {
	Event string   `json:"event"` // "label" (K / X in the clips player) | "meme-delete" (a draft thrown away)
	Video string   `json:"video"` // recording, relative to the root
	T     float64  `json:"t"`
	End   *float64 `json:"end,omitempty"`
	Label int      `json:"label"` // 1 = keep, 0 = skip
	Note  string   `json:"note,omitempty"`
	At    string   `json:"at"`
}

func appendRankEvent(root string, ev RankEvent) error {
	if ev.At == "" {
		ev.At = time.Now().Format("2006-01-02T15:04:05")
	}
	b, err := json.Marshal(ev)
	if err != nil {
		return err
	}
	p := filepath.Join(root, rankEventsFile)
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return err
	}
	f, err := os.OpenFile(p, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = f.Write(append(b, '\n'))
	return err
}

// isRecording: a relative path inside the recordings folders (memes cut from compiled clips don't count).
func isRecording(rel string) bool {
	rel = filepath.ToSlash(filepath.Clean(rel))
	return strings.HasPrefix(rel, recordingsDir+"/") || strings.HasPrefix(rel, legacyVideos+"/")
}

// memeDeleteEvent: deleting an unposted draft cut from a recording means that moment wasn't wanted.
// Posted memes are excluded: deleting one after posting is cleanup, not a verdict on the moment.
func memeDeleteEvent(m Meme) (RankEvent, bool) {
	if m.Status == "posted" || !isRecording(m.Clip) || strings.TrimSpace(m.Start) == "" {
		return RankEvent{}, false
	}
	ev := RankEvent{Event: "meme-delete", Video: filepath.ToSlash(filepath.Clean(m.Clip)), T: clockSecs(m.Start), Note: m.Caption}
	if strings.TrimSpace(m.End) != "" {
		end := clockSecs(m.End)
		if end > ev.T {
			ev.End = &end
		}
	}
	return ev, true
}

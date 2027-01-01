package main

import (
	"os"
	"path/filepath"
	"testing"
)

// The board's clip length counts `ramp:` speed ranges the same way storypipe/ramp.py renders them.
func TestBoardSecondsCountSpeedRanges(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	draft := "clip: " + testVideo + "\nstart: 0\nend: 10\nspeed: 2\nramp: 2-4 0.5x, 0:06-0:08 2x  # slow-mo, then fast\n---\n"
	if err := os.WriteFile(filepath.Join(dir, "memes", "r.md"), []byte(draft), 0o644); err != nil {
		t.Fatal(err)
	}
	for _, m := range scanMemes(root) {
		if m.ID == "r" {
			// 10s of footage: +2s for the slow range, -1s for the fast one, then the 2x global speed.
			if m.Seconds != 5.5 {
				t.Fatalf("seconds = %v, want 5.5", m.Seconds)
			}
			return
		}
	}
	t.Fatal("meme missing")
}

func TestRampDeltaSkipsMalformedRanges(t *testing.T) {
	if d := rampDelta("2-4, x-y 2x, 1-2 0.5x"); d != 1 {
		t.Fatalf("delta = %v, want 1", d)
	}
}

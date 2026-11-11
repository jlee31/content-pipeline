package main

import (
	"fmt"
	"testing"
)

func TestScanProject(t *testing.T) {
	rows := scan("..")
	if len(rows) == 0 {
		t.Skip("no stories")
	}
	for _, r := range rows {
		fmt.Printf("%-24s %-9s %3dw ~%3ds %5.1fs %s | %v\n", r.Key(), r.Status, r.Words, r.Estimate, r.Rendered, r.ID, r.Problems())
	}
}

func TestCheckScript(t *testing.T) {
	text := "title: AITA for X?\nhook: I did a thing.\nvoice: male\npart: 1/2\nsource: stories/x.md\n---\n" +
		"one two three four five six seven eight nine ten.\n\nAnd then my mom showed up at work."
	var r Row
	checkScript(&r, text, "my wife said", false)
	if r.ID != "aita-for-x-p1" {
		t.Errorf("id = %q", r.ID)
	}
	if r.Words != 22 {
		t.Errorf("words = %d", r.Words)
	}
	for _, c := range r.Checks {
		if c.Label == "part 1 should end on a cliffhanger, not a question" {
			t.Error("cliffhanger check should pass")
		}
	}
}

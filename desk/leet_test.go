package main

import (
	"strings"
	"testing"

	"github.com/charmbracelet/bubbles/textinput"
	tea "github.com/charmbracelet/bubbletea"
)

func TestScanLeetFindsAnimations(t *testing.T) {
	for _, l := range scanLeet("..") {
		if l.Slug == "common" {
			t.Error("common/ is shared code, not an animation")
		}
		if l.Slug == "carfleet" && l.Status() != "rendered" && l.Video == "" {
			t.Logf("carfleet not rendered here (status %s)", l.Status())
		}
	}
}

func TestLeetViewFlow(t *testing.T) {
	m := model{root: "..", jobs: make(chan tea.Msg, 8), slots: make(chan struct{}, 3), busy: map[string]bool{}, input: textinput.New()}
	m.rescan()
	next, _ := m.Update(tea.WindowSizeMsg{Width: 120, Height: 40})
	m = next.(model)

	m, _ = press(m, "l")
	if !m.leetView || !strings.Contains(m.View(), "storydesk · leetcode") {
		t.Fatalf("l should switch to the leetcode view:\n%s", m.View())
	}
	m, _ = press(m, "n")
	if !m.input.Focused() || m.mode != "leet-q" {
		t.Fatal("n should ask for a question")
	}
	for _, r := range "Two Sum" {
		m, _ = press(m, string(r))
	}
	next, _ = m.Update(tea.KeyMsg{Type: tea.KeyEnter})
	m = next.(model)
	if m.question != "Two Sum" || m.mode != "leet-notes" || !m.input.Focused() {
		t.Fatalf("enter should keep the question and ask for notes (mode %q, q %q)", m.mode, m.question)
	}
	next, _ = m.Update(tea.KeyMsg{Type: tea.KeyEsc}) // esc: don't actually launch claude
	m = next.(model)
	if m.input.Focused() {
		t.Error("esc should close the input")
	}
	m, _ = press(m, "l")
	if m.leetView {
		t.Error("l should switch back to stories")
	}
}

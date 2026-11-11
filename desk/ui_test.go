package main

import (
	"strings"
	"testing"

	"github.com/charmbracelet/bubbles/textinput"
	tea "github.com/charmbracelet/bubbletea"
)

func press(m model, k string) (model, tea.Cmd) {
	next, cmd := m.Update(tea.KeyMsg{Type: tea.KeyRunes, Runes: []rune(k)})
	return next.(model), cmd
}

func TestUI(t *testing.T) {
	m := model{root: "..", jobs: make(chan tea.Msg, 8), slots: make(chan struct{}, 3), busy: map[string]bool{}, input: textinput.New()}
	m.rescan()
	if len(m.rows) == 0 {
		t.Skip("no stories")
	}
	next, _ := m.Update(tea.WindowSizeMsg{Width: 120, Height: 40})
	m = next.(model)
	v := m.View()
	for _, want := range []string{"storydesk", "stories", m.rows[0].Key(), "w write"} {
		if !strings.Contains(v, want) {
			t.Errorf("view lacks %q:\n%s", want, v)
		}
	}
	if m.rows[0].Script != "" && !strings.Contains(v, "scripts/"+m.rows[0].Script) {
		t.Errorf("detail pane should show the selected script")
	}

	m, _ = press(m, "j")
	if m.cur != 1 {
		t.Errorf("cur = %d after j", m.cur)
	}
	m, _ = press(m, "k")
	m, _ = press(m, "k")
	if m.cur != 0 {
		t.Errorf("cur = %d after k k", m.cur)
	}

	m, _ = press(m, "i")
	if m.rows[0].Script != "" && !m.input.Focused() {
		t.Error("i should focus the revise input")
	}
	next, _ = m.Update(tea.KeyMsg{Type: tea.KeyEsc})
	m = next.(model)
	if m.input.Focused() {
		t.Error("esc should blur the input")
	}

	_, cmd := press(m, "q")
	if cmd == nil {
		t.Fatal("q should quit")
	}
	if _, ok := cmd().(tea.QuitMsg); !ok {
		t.Error("q should return tea.Quit")
	}
}

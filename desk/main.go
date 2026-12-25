// storydesk: a terminal app for storypipe's stories -> scripts -> review flow.
package main

import (
	"bufio"
	"context"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/charmbracelet/bubbles/textinput"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
)

const logLines = 6

type (
	tickMsg    time.Time
	logMsg     string // from a background job
	doneMsg    string // background job for this row key finished
	batchDone  struct{}
	fetchDone  struct{}
	refreshMsg struct{} // not from the job channel
)

type model struct {
	root     string
	rows     []Row
	cur      int
	log      []string
	jobs     chan tea.Msg // every background job reports here; one listener drains it
	slots    chan struct{}
	busy     map[string]bool
	batching bool
	confirm  string // row key awaiting a second p
	input    textinput.Model
	mode     string // what the focused input is for: revise | leet-q | leet-notes | leet-more
	question string // leet question waiting for its notes
	leetView bool   // l toggles: stories list <-> leetcode animations
	leets    []Leet
	lcur     int
	w, h     int
}

func listen(ch chan tea.Msg) tea.Cmd { return func() tea.Msg { return <-ch } }
func tick() tea.Cmd                  { return tea.Tick(2*time.Second, func(t time.Time) tea.Msg { return tickMsg(t) }) }

func (m *model) rescan() {
	key := ""
	if m.cur < len(m.rows) {
		key = m.rows[m.cur].Key()
	}
	m.rows = scan(m.root)
	for i, r := range m.rows {
		if r.Key() == key {
			m.cur = i
		}
	}
	m.cur = min(m.cur, max(0, len(m.rows)-1))
	m.leets = scanLeet(m.root)
	m.lcur = min(m.lcur, max(0, len(m.leets)-1))
}

// ask focuses the bottom input for one of the modes handled in submit.
func (m *model) ask(mode, prompt, placeholder string) tea.Cmd {
	m.mode = mode
	m.input.Prompt = prompt
	m.input.Placeholder = placeholder
	m.input.SetValue("")
	m.input.Focus()
	return textinput.Blink
}

// submit handles enter in the input. It returns a follow-up input to open, if any.
func (m *model) submit(v string) tea.Cmd {
	switch m.mode {
	case "revise":
		if v != "" && m.cur < len(m.rows) {
			m.startDraft(m.rows[m.cur], revisePrompt(m.root, m.rows[m.cur], v))
		}
	case "leet-q":
		if v != "" {
			m.question = v
			return m.ask("leet-notes", "notes: ", "optional: tips, tricks, edge cases, features to cover (enter to skip)")
		}
	case "leet-notes":
		m.startLeet(m.question, v)
	case "leet-more":
		if v != "" && m.lcur < len(m.leets) {
			m.startLeet(m.leets[m.lcur].Slug, v)
		}
	}
	return nil
}

// startLeet runs `storypipe leet` (a headless agent builds the animation); it takes many minutes.
func (m *model) startLeet(question, notes string) {
	args := []string{"leet", question}
	if notes != "" {
		args = append(args, "--notes", notes)
	}
	m.say("leet: a headless agent is writing + rendering " + question + " (see work/agent/leet-*.log)")
	m.stream(doneMsg(""), args...)
}

func (m *model) say(s string) {
	m.log = append(m.log, s)
	if len(m.log) > 200 {
		m.log = m.log[len(m.log)-200:]
	}
}

func (m model) Init() tea.Cmd { return tea.Batch(listen(m.jobs), tick()) }

// startDraft runs an agent draft in the background, at most 3 at a time.
func (m *model) startDraft(r Row, prompt string) {
	key := r.Key()
	if m.busy[key] {
		return
	}
	m.busy[key] = true
	m.say(fmt.Sprintf("%s: writing...", key))
	go func() {
		m.slots <- struct{}{}
		defer func() { <-m.slots }()
		file, skip, err := draft(context.Background(), m.root, r.Stem, r.Script, prompt, func(s string) { m.jobs <- logMsg(s) })
		switch {
		case err != nil:
			m.jobs <- logMsg(fmt.Sprintf("%s: FAILED %v", key, err))
		case skip != "":
			m.jobs <- logMsg(fmt.Sprintf("%s: SKIPPED %s", key, skip))
		default:
			m.jobs <- logMsg(fmt.Sprintf("%s: wrote %s/%s", key, scriptsDir, file))
		}
		m.jobs <- doneMsg(key)
	}()
}

// stream runs a storypipe command, sending each output line to the log.
func (m *model) stream(done tea.Msg, args ...string) {
	cmd := exec.Command(filepath.Join(m.root, ".venv/bin/python"), append([]string{"-m", "storypipe"}, args...)...)
	cmd.Dir = m.root
	cmd.Env = append(os.Environ(), "PYTHONUNBUFFERED=1")
	pr, pw := io.Pipe()
	cmd.Stdout, cmd.Stderr = pw, pw
	go func() {
		if err := cmd.Start(); err != nil {
			m.jobs <- logMsg("storypipe: " + err.Error())
		} else {
			go func() { cmd.Wait(); pw.Close() }()
			sc := bufio.NewScanner(pr)
			for sc.Scan() {
				if line := strings.TrimSpace(sc.Text()); line != "" {
					m.jobs <- logMsg(line)
				}
			}
		}
		m.jobs <- done
	}()
}

func (m model) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.WindowSizeMsg:
		m.w, m.h = msg.Width, msg.Height
	case tickMsg:
		m.rescan()
		return m, tick()
	case refreshMsg:
		m.rescan()
	case logMsg:
		m.say(string(msg))
		return m, listen(m.jobs)
	case doneMsg:
		delete(m.busy, string(msg))
		m.rescan()
		return m, listen(m.jobs)
	case batchDone:
		m.batching = false
		m.rescan()
		return m, listen(m.jobs)
	case fetchDone:
		m.rescan()
		return m, listen(m.jobs)
	case tea.KeyMsg:
		if m.input.Focused() {
			switch msg.String() {
			case "enter":
				v := strings.TrimSpace(m.input.Value())
				m.input.Blur()
				m.input.SetValue("")
				return m, m.submit(v)
			case "esc":
				m.input.Blur()
				m.input.SetValue("")
				return m, nil
			}
			var cmd tea.Cmd
			m.input, cmd = m.input.Update(msg)
			return m, cmd
		}
		if m.leetView {
			return m.leetKey(msg.String())
		}
		return m.key(msg.String())
	}
	return m, nil
}

func (m model) leetKey(k string) (tea.Model, tea.Cmd) {
	var l Leet
	if m.lcur < len(m.leets) {
		l = m.leets[m.lcur]
	}
	switch k {
	case "q", "ctrl+c":
		return m, tea.Quit
	case "l":
		m.leetView = false
	case "up", "k":
		m.lcur = max(0, m.lcur-1)
	case "down", "j":
		m.lcur = min(len(m.leets)-1, m.lcur+1)
	case "r":
		m.rescan()
	case "n":
		return m, m.ask("leet-q", "question: ", "e.g. 853. Car Fleet  (or paste the whole problem)")
	case "i":
		if l.Slug != "" && !l.Building {
			return m, m.ask("leet-more", "more notes: ", "e.g. mention the O(1) space trick, slower walkthrough")
		}
	case "o":
		if l.Video != "" {
			exec.Command("open", l.Video).Start()
		}
	case "s":
		if l.Video != "" && !l.Building {
			m.say("staging " + l.ID() + " in " + reviewDir + "/ (video, thumbnail, caption)")
			m.stream(doneMsg(""), "leet", l.Slug, "--stage")
		}
	case "u":
		switch {
		case l.Posted:
			m.say(l.ID() + " is already posted")
		case !l.Staged:
			m.say(l.ID() + " isn't staged yet: s to stage it")
		default:
			m.say("uploading " + l.ID() + " to YouTube + TikTok (see README for one-time setup)")
			m.stream(doneMsg(""), "upload", l.ID())
		}
	}
	return m, nil
}

func (m model) key(k string) (tea.Model, tea.Cmd) {
	var r Row
	if m.cur < len(m.rows) {
		r = m.rows[m.cur]
	}
	if k != "p" {
		m.confirm = ""
	}
	switch k {
	case "q", "ctrl+c":
		return m, tea.Quit
	case "up", "k":
		m.cur = max(0, m.cur-1)
	case "down", "j":
		m.cur = min(len(m.rows)-1, m.cur+1)
	case "r":
		m.rescan()
	case "w":
		if r.Status == "new" {
			m.startDraft(r, newPrompt(m.root, r.Stem))
		} else if r.Script != "" {
			m.say("w writes new stories; use f to fix or i to revise this one")
		}
	case "W":
		for _, row := range m.rows {
			if row.Status == "new" {
				m.startDraft(row, newPrompt(m.root, row.Stem))
			}
		}
	case "f":
		if p := r.Problems(); r.Script != "" && len(p) > 0 {
			m.startDraft(r, revisePrompt(m.root, r, "Fix these problems: "+strings.Join(p, "; ")+"."))
		}
	case "i":
		if r.Script != "" {
			return m, m.ask("revise", "revise: ", "e.g. punchier hook, cut the gym backstory")
		}
	case "l":
		m.leetView = true
		m.rescan()
	case "e":
		path := filepath.Join(m.root, storiesDir, r.Stem+".md")
		if r.Script != "" {
			path = filepath.Join(m.root, scriptsDir, r.Script)
		}
		editor := os.Getenv("EDITOR")
		if editor == "" {
			editor = "nano"
		}
		return m, tea.ExecProcess(exec.Command(editor, path), func(error) tea.Msg { return refreshMsg{} })
	case "o":
		if v := filepath.Join(m.root, reviewDir, r.ID+".mp4"); r.ID != "" && mtime(v) != 0 {
			exec.Command("open", v).Start()
		}
	case "b":
		if m.batching {
			break
		}
		// A script edited after its render: drop the old render so batch re-renders it.
		for _, row := range m.rows {
			if row.Status == "stale" {
				for _, ext := range []string{".mp4", ".jpg", ".txt"} {
					os.Remove(filepath.Join(m.root, reviewDir, row.ID+ext))
				}
				m.say("re-rendering " + row.ID)
			}
		}
		m.batching = true
		m.stream(batchDone{}, "batch")
	case "F":
		m.say("fetching top Reddit posts...")
		m.stream(fetchDone{}, "fetch")
	case "a":
		if m.batching {
			break
		}
		m.batching = true
		m.say("auto: a headless agent writes + renders every new story (see work/agent/*.log)")
		m.stream(batchDone{}, "auto")
	case "u":
		if r.Status == "rendered" || r.Status == "stale" {
			m.say("uploading " + r.ID + " (see README for one-time YouTube/TikTok setup)")
			m.stream(doneMsg(""), "upload", r.ID)
		}
	case "p":
		if r.Status != "rendered" && r.Status != "stale" {
			break
		}
		if m.confirm != r.Key() {
			m.confirm = r.Key()
			m.say(fmt.Sprintf("press p again to flag %s as posted with details missing (review files stay)", r.ID))
			break
		}
		m.confirm = ""
		m.stream(doneMsg(""), "posted", r.ID)
	}
	return m, nil
}

var (
	levelColor = []lipgloss.Color{"2", "3", "1"}
	icons      = []string{"✓", "!", "✗"}
	dim        = lipgloss.NewStyle().Faint(true)
	bold       = lipgloss.NewStyle().Bold(true)
	statusCol  = map[string]lipgloss.Color{"new": "6", "scripted": "4", "rendered": "2", "stale": "3", "posted": "8"}
)

func (m model) View() string {
	if m.w == 0 {
		return ""
	}
	bodyH := max(5, m.h-logLines-4)
	listW := min(58, m.w/2)
	if m.leetView {
		return m.leetViewString(bodyH, listW)
	}

	nNew, nFix := 0, 0
	for _, r := range m.rows {
		if r.Status == "new" {
			nNew++
		} else if r.Worst() != ok && r.Status != "posted" {
			nFix++
		}
	}
	header := bold.Render("storydesk") + dim.Render(fmt.Sprintf("  %d stories · %d new · %d need fixes", len(m.rows), nNew, nFix))
	if m.batching {
		header += lipgloss.NewStyle().Foreground(lipgloss.Color("3")).Render("  · batch running")
	}

	var list []string
	top := min(max(0, m.cur-bodyH/2), max(0, len(m.rows)-bodyH))
	for i := top; i < min(len(m.rows), top+bodyH); i++ {
		r := m.rows[i]
		icon := dim.Render("·")
		stats := strings.Repeat(" ", 12)
		if r.Script != "" {
			icon = lipgloss.NewStyle().Foreground(levelColor[r.Worst()]).Render(icons[r.Worst()])
			secs := fmt.Sprintf("~%3ds", r.Estimate)
			if r.Rendered > 0 {
				secs = fmt.Sprintf("%5.1fs", r.Rendered)
			}
			stats = fmt.Sprintf("%4dw %6s", r.Words, secs)
		}
		status := lipgloss.NewStyle().Foreground(statusCol[r.Status]).Render(r.Status)
		if m.busy[r.Key()] {
			status = lipgloss.NewStyle().Foreground(lipgloss.Color("5")).Render("writing…")
		}
		name := fmt.Sprintf("%-*.*s", listW-26, listW-26, r.Key())
		line := fmt.Sprintf("%s %s %s %s", icon, name, dim.Render(stats), status)
		if i == m.cur {
			line = lipgloss.NewStyle().Reverse(true).Render(">") + line
		} else {
			line = " " + line
		}
		list = append(list, line)
	}
	if len(m.rows) == 0 {
		list = append(list, dim.Render(" no stories in "+storiesDir+"/"))
	}

	detailW := max(20, m.w-listW-3)
	detail := m.detail(detailW)
	if lines := strings.Split(detail, "\n"); len(lines) > bodyH {
		detail = strings.Join(lines[:bodyH], "\n")
	}
	body := lipgloss.JoinHorizontal(lipgloss.Top,
		lipgloss.NewStyle().Width(listW).Height(bodyH).Render(strings.Join(list, "\n")),
		dim.Render(" │ "),
		lipgloss.NewStyle().Width(detailW).Height(bodyH).Render(detail))

	footer := "↑↓ move · F fetch · a auto · w write · W write all · f fix · i revise · e edit · b batch · o open · u upload · p posted · l leetcode · q quit"
	return m.frame(header, body, footer)
}

// frame adds the log box and footer (or the focused input) under a view's header and body.
func (m model) frame(header, body, footer string) string {
	logs := m.log[max(0, len(m.log)-logLines):]
	out := make([]string, len(logs))
	for i, l := range logs {
		out[i] = dim.Render(fmt.Sprintf("%.*s", m.w, l))
	}
	logBox := lipgloss.NewStyle().Height(logLines).Render(strings.Join(out, "\n"))
	footer = dim.Render(footer)
	if m.input.Focused() {
		footer = m.input.View()
	}
	return strings.Join([]string{header, body, dim.Render(strings.Repeat("─", m.w)), logBox, footer}, "\n")
}

var leetCol = map[string]lipgloss.Color{"new": "6", "building": "5", "rendered": "4", "staged": "2", "posted": "8", "failed": "1"}

func (m model) leetViewString(bodyH, listW int) string {
	header := bold.Render("storydesk · leetcode") + dim.Render(fmt.Sprintf("  %d animations in "+leetDir+"/", len(m.leets)))
	var list []string
	top := min(max(0, m.lcur-bodyH/2), max(0, len(m.leets)-bodyH))
	for i := top; i < min(len(m.leets), top+bodyH); i++ {
		l := m.leets[i]
		secs := strings.Repeat(" ", 6)
		if l.Seconds > 0 {
			secs = fmt.Sprintf("%2d:%02d ", int(l.Seconds)/60, int(l.Seconds)%60)
		}
		name := fmt.Sprintf("%-*.*s", listW-18, listW-18, l.Title)
		status := lipgloss.NewStyle().Foreground(leetCol[l.Status()]).Render(l.Status())
		line := fmt.Sprintf("%s %s%s", name, dim.Render(secs), status)
		if i == m.lcur {
			line = lipgloss.NewStyle().Reverse(true).Render(">") + line
		} else {
			line = " " + line
		}
		list = append(list, line)
	}
	if len(m.leets) == 0 {
		list = append(list, dim.Render(" none yet: n to make one"))
	}
	detailW := max(20, m.w-listW-3)
	detail := ""
	if m.lcur < len(m.leets) {
		l := m.leets[m.lcur]
		wrap := lipgloss.NewStyle().Width(detailW)
		parts := []string{bold.Render(leetDir + "/" + l.Slug)}
		if l.Video != "" {
			parts = append(parts, dim.Render(strings.TrimPrefix(l.Video, m.root+"/")))
		}
		if l.Staged {
			cap, _ := os.ReadFile(filepath.Join(m.root, reviewDir, l.ID()+".txt"))
			parts = append(parts, dim.Render(reviewDir+"/"+l.ID()+".mp4 · caption:"), wrap.Render(strings.TrimSpace(string(cap))))
		}
		if l.Error != "" {
			parts = append(parts, lipgloss.NewStyle().Foreground(levelColor[bad]).Render("✗ last run: "+l.Error))
		}
		parts = append(parts, "", wrap.Render(l.Request))
		detail = strings.Join(parts, "\n")
		if lines := strings.Split(detail, "\n"); len(lines) > bodyH {
			detail = strings.Join(lines[:bodyH], "\n")
		}
	}
	body := lipgloss.JoinHorizontal(lipgloss.Top,
		lipgloss.NewStyle().Width(listW).Height(bodyH).Render(strings.Join(list, "\n")),
		dim.Render(" │ "),
		lipgloss.NewStyle().Width(detailW).Height(bodyH).Render(detail))
	return m.frame(header, body, "↑↓ move · n new question · i add notes · o open · s stage · u upload · r refresh · l stories · q quit")
}

func (m model) detail(w int) string {
	if m.cur >= len(m.rows) {
		return ""
	}
	r := m.rows[m.cur]
	wrap := lipgloss.NewStyle().Width(w)
	if r.Script == "" {
		story, _ := os.ReadFile(filepath.Join(m.root, storiesDir, r.Stem+".md"))
		return bold.Render(storiesDir+"/"+r.Stem+".md") + dim.Render("  no script yet: w to write") + "\n\n" + wrap.Render(string(story))
	}
	out := []string{bold.Render(scriptsDir + "/" + r.Script)}
	for _, c := range r.Checks {
		out = append(out, lipgloss.NewStyle().Foreground(levelColor[c.Level]).Render(icons[c.Level]+" "+c.Label))
	}
	out = append(out, "", wrap.Bold(true).Render(r.Hook))
	for _, p := range r.Body {
		out = append(out, "", wrap.Render(p))
	}
	return strings.Join(out, "\n")
}

// defaultRoot is baked in at install time: go install -ldflags "-X main.defaultRoot=/path/to/content-pipeline"
var defaultRoot string
var version = "dev"

func findRoot() string {
	dir, _ := os.Getwd()
	for d := dir; d != filepath.Dir(d); d = filepath.Dir(d) {
		if st, err := os.Stat(filepath.Join(d, "storypipe")); err == nil && st.IsDir() {
			return d
		}
	}
	if defaultRoot != "" {
		return defaultRoot
	}
	return dir
}

func main() {
	root := flag.String("root", findRoot(), "storypipe project folder")
	addr := flag.String("addr", "127.0.0.1:7790", "serve: listen address")
	showVersion := flag.Bool("version", false, "print the Storydesk build and exit")
	flag.Parse()
	if *showVersion {
		fmt.Println(version)
		return
	}
	if flag.Arg(0) == "serve" { // the Mac app's server (server.go); flags may also come after `serve`
		flag.CommandLine.Parse(flag.Args()[1:])
		if err := serve(*root, *addr); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		return
	}
	in := textinput.New()
	m := model{root: *root, jobs: make(chan tea.Msg, 64), slots: make(chan struct{}, 3), busy: map[string]bool{}, input: in}
	m.rescan()
	if _, err := tea.NewProgram(m, tea.WithAltScreen()).Run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

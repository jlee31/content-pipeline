package main

// `storydesk serve`: the same board as the TUI, as a local web app (desk/ui, embedded) that the macOS shell
// (desk/macos) shows in a window. Jobs (storypipe commands, agent drafts) run in this process, so they keep
// going when the window closes.

import (
	"bufio"
	"bytes"
	"context"
	"crypto/rand"
	"crypto/subtle"
	"embed"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

//go:embed ui
var uiFS embed.FS

type Job struct {
	ID      int       `json:"id"`
	Title   string    `json:"title"`
	Key     string    `json:"key"` // card this job belongs to ("" = global)
	Kind    string    `json:"kind"`
	Running bool      `json:"running"`
	OK      bool      `json:"ok"`
	Started time.Time `json:"started"`
	Ended   time.Time `json:"ended"`
	Lines   []string  `json:"lines"`
	// Canceled: the user stopped it. ctx ends when the job is canceled; its processes run under it.
	Canceled    bool               `json:"canceled"`
	ctx         context.Context    `json:"-"`
	cancel      context.CancelFunc `json:"-"`
	studioReply string             // private result, never streamed into the board or job log
}

type server struct {
	actions sync.RWMutex // keep the idle check and shutdown atomic with admitting /api/act
	stop    chan struct{}

	root   string
	mu     sync.Mutex
	jobs   []*Job
	next   int
	slots  chan struct{} // at most 3 agent drafts at once
	thumbs chan struct{} // at most 2 frame grabs at once (thumb.go)
	durs   map[string]float64
	token  string // only the Mac app has it (appOnly)

	projectMu    sync.Mutex // serialize project moves, metadata edits and draft ID allocation
	statsMu      sync.Mutex
	statsAttempt time.Time
	songsSeen    map[string]string
	songsTried   map[string]string
}

func (s *server) start(title, key, kind string) *Job {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.next++
	j := &Job{ID: s.next, Title: title, Key: key, Kind: kind, Running: true, Started: time.Now(), Lines: []string{}}
	j.ctx, j.cancel = context.WithCancel(context.Background())
	s.jobs = append(s.jobs, j)
	if len(s.jobs) > 40 { // keep the newest; never drop a running one
		var keep []*Job
		for i, old := range s.jobs {
			if old.Running || i >= len(s.jobs)-40 {
				keep = append(keep, old)
			}
		}
		s.jobs = keep
	}
	return j
}

func (s *server) log(j *Job, line string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	j.Lines = append(j.Lines, line)
	if len(j.Lines) > 400 {
		j.Lines = j.Lines[len(j.Lines)-400:]
	}
}

func (s *server) finish(j *Job, ok bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	j.Running, j.OK, j.Ended = false, ok && !j.Canceled, time.Now()
	if j.cancel != nil {
		j.cancel()
	}
}

// cancelJob stops a running job: its storypipe / agent processes (and their children) are killed.
func (s *server) cancelJob(id string) (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, j := range s.jobs {
		if strconv.Itoa(j.ID) == id {
			if !j.Running {
				return "", fmt.Errorf("%s already finished", j.Title)
			}
			j.Canceled = true
			j.Lines = append(j.Lines, "CANCELED by you")
			j.cancel()
			return "canceled " + j.Title, nil
		}
	}
	return "", fmt.Errorf("no job %q", id)
}

// busy checks all running jobs when no kinds are specified.
func (s *server) busy(kinds ...string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, j := range s.jobs {
		if j.Running && len(kinds) == 0 {
			return true
		}
		for _, k := range kinds {
			if j.Running && j.Kind == k {
				return true
			}
		}
	}
	return false
}

// maxJob: nothing should run for a day; a stuck upload or render is killed.
const maxJob = 24 * time.Hour

// storypipe runs `.venv/bin/python -m storypipe <args>` as a job, streaming its output.
func (s *server) storypipe(title, key, kind string, args ...string) *Job {
	j := s.start(title, key, kind)
	go func() { s.finish(j, s.runStorypipe(j, args...)) }()
	return j
}

// runStorypipe runs `.venv/bin/python -m storypipe <args>` inside job j, streaming its output, and reports
// whether it exited cleanly. It doesn't finish j, so one job can run several commands.
func (s *server) runStorypipe(j *Job, args ...string) bool {
	if j.ctx == nil { // jobs built without start() (tests)
		j.ctx = context.Background()
	}
	ctx, cancel := context.WithTimeout(j.ctx, maxJob)
	defer cancel()
	cmd := exec.CommandContext(ctx, filepath.Join(s.root, ".venv/bin/python"), append([]string{"-m", "storypipe"}, args...)...)
	cmd.Dir = s.root
	cmd.Env = append(os.Environ(), "PYTHONUNBUFFERED=1")
	// own process group, so the timeout kill also takes down ffmpeg / claude / codex children, which would
	// otherwise hold the output pipe open and keep Wait blocked; WaitDelay is the backstop.
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Cancel = func() error { return syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }
	cmd.WaitDelay = 10 * time.Second
	pr, pw := io.Pipe()
	cmd.Stdout, cmd.Stderr = pw, pw
	if err := cmd.Start(); err != nil {
		s.log(j, "storypipe: "+err.Error())
		return false
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait(); pw.Close() }()
	sc := bufio.NewScanner(pr)
	sc.Buffer(make([]byte, 64*1024), 1024*1024)
	for sc.Scan() {
		if line := strings.TrimSpace(sc.Text()); line != "" {
			s.log(j, line)
		}
	}
	if err := sc.Err(); err != nil { // e.g. a line over 1MB: keep draining or the child blocks on write forever
		s.log(j, "storypipe: output: "+err.Error())
		io.Copy(io.Discard, pr)
	}
	return <-done == nil
}

// draft runs a Claude script draft (claude.go) as a job.
func (s *server) draft(r Row, prompt string) *Job {
	j := s.start(r.Key()+": writing", r.Key(), "draft")
	go func() {
		s.slots <- struct{}{}
		defer func() { <-s.slots }()
		file, skip, err := draft(j.ctx, s.root, r.Stem, r.Script, prompt, func(l string) { s.log(j, l) })
		switch {
		case err != nil:
			s.log(j, "FAILED "+err.Error())
		case skip != "":
			s.log(j, "SKIPPED "+skip)
		default:
			s.log(j, "wrote "+scriptsDir+"/"+file)
		}
		s.finish(j, err == nil && skip == "")
	}()
	return j
}

// rerenderTries caps how many times a revision re-renders to land inside the length range.
const rerenderTries = 2

// reviseRender is REVISE on a story that's already in review: rewrite its script from the note, re-render it,
// check the real length (re-writing and re-rendering if it's outside the range), and leave the new video in
// review in place of the old one. text != "" is the instruction; "" just re-renders the script as it is.
func (s *server) reviseRender(r Row, instruction string) *Job {
	title := r.Key() + ": revising + re-rendering"
	if instruction == "" {
		title = r.Key() + ": re-rendering"
	}
	j := s.start(title, r.Key(), "draft")
	go func() {
		s.slots <- struct{}{}
		defer func() { <-s.slots }()
		s.finish(j, s.reviseRenderSteps(j, r, instruction))
	}()
	return j
}

func (s *server) reviseRenderSteps(j *Job, r Row, instruction string) bool {
	log := func(l string) { s.log(j, l) }
	file, prompt := r.Script, ""
	if instruction != "" {
		prompt = revisePrompt(s.root, r, instruction)
	}
	for try := 1; try <= rerenderTries+1; try++ {
		if prompt != "" {
			var skip string
			var err error
			if file, skip, err = draft(j.ctx, s.root, r.Stem, r.Script, prompt, log); err != nil || skip != "" || file == "" {
				log(fmt.Sprintf("FAILED rewriting the script: %v %s", err, skip))
				return false
			}
			log("wrote " + scriptsDir + "/" + file)
		}
		log("rendering " + file + " (about a minute)")
		if !s.runStorypipe(j, "make", "--text", filepath.Join(scriptsDir, file)) {
			log("FAILED rendering " + file + "; the previous video is still in review")
			return false
		}
		var now *Row
		for _, x := range scan(s.root) {
			if x.Script == file {
				now = &x
				break
			}
		}
		if now == nil {
			log("FAILED: can't find " + file + " after rendering")
			return false
		}
		if r.ID != "" && now.ID != r.ID { // the revision changed its id (title / id: header): drop the old video
			for _, ext := range []string{".mp4", ".jpg", ".txt"} {
				os.Remove(filepath.Join(s.root, reviewDir, r.ID+ext))
			}
		}
		if now.Rendered >= float64(now.Lo) && now.Rendered <= float64(now.Hi) {
			log(fmt.Sprintf("done: %s is %.1fs, back in review", now.ID, now.Rendered))
			return true
		}
		if instruction == "" { // a hand edit: report the length, never rewrite the user's own text
			log(fmt.Sprintf("%s is %.1fs, outside %d-%ds; it's in review, edit the script or REVISE it", now.ID, now.Rendered, now.Lo, now.Hi))
			return true
		}
		if try > rerenderTries {
			log(fmt.Sprintf("still %.1fs after %d renders (target %d-%ds); it's in review, revise again or edit by hand",
				now.Rendered, try, now.Lo, now.Hi))
			return false
		}
		text, _ := os.ReadFile(filepath.Join(s.root, scriptsDir, file))
		dir := "shorter: cut filler"
		if now.Rendered < float64(now.Lo) {
			dir = "longer: restore story detail you cut (never invent events)"
		}
		log(fmt.Sprintf("rendered %.1fs, outside %d-%ds: rewriting it %s", now.Rendered, now.Lo, now.Hi, dir))
		prompt = fmt.Sprintf("This storypipe script rendered at %.1fs; it must be %d-%ds. Rewrite it %s. Keep the user's requested change: %s\nKeep the rules in AGENTS.md.\n\n%s\n\nScript:\n%s",
			now.Rendered, now.Lo, now.Hi, dir, instruction, outputRules, text)
		r = *now
	}
	return false
}

type storyJSON struct {
	Key              string   `json:"key"`
	Stem             string   `json:"stem"`
	Script           string   `json:"script"`
	ID               string   `json:"id"`
	Status           string   `json:"status"`
	Words            int      `json:"words"`
	Estimate         int      `json:"estimate"`
	Rendered         float64  `json:"rendered"`
	Lo               int      `json:"lo"`
	Hi               int      `json:"hi"`
	Worst            int      `json:"worst"`
	Checks           []Check  `json:"checks"`
	Hook             string   `json:"hook"`
	Body             []string `json:"body"`
	Thumb            string   `json:"thumb,omitempty"`
	Video            string   `json:"video,omitempty"`
	Modified         int64    `json:"modified"`
	Recorded         []string `json:"recorded,omitempty"`
	MissingPlatforms []string `json:"missing_platforms,omitempty"`
	DetailsMissing   bool     `json:"details_missing,omitempty"`
}

type leetJSON struct {
	Slug     string  `json:"slug"`
	ID       string  `json:"id"`
	Title    string  `json:"title"`
	Request  string  `json:"request"`
	Status   string  `json:"status"`
	Seconds  float64 `json:"seconds"`
	Error    string  `json:"error,omitempty"`
	Video    string  `json:"video,omitempty"`
	Thumb    string  `json:"thumb,omitempty"`
	Caption  string  `json:"caption,omitempty"`
	Modified int64   `json:"modified"`
}

// duration ffprobes a video once per file version.
func (s *server) duration(path string) float64 {
	key := fmt.Sprintf("%s@%d", path, mtime(path))
	s.mu.Lock()
	d, ok := s.durs[key]
	s.mu.Unlock()
	if !ok {
		out, _ := exec.Command("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path).Output()
		fmt.Sscanf(strings.TrimSpace(string(out)), "%g", &d)
		s.mu.Lock()
		s.durs[key] = d
		s.mu.Unlock()
	}
	return d
}

func (s *server) rel(p string) string {
	r, err := filepath.Rel(s.root, p)
	if err != nil {
		return ""
	}
	return r
}

func (s *server) board() map[string]any {
	tracking := readPostTracking(s.root)
	stories := []storyJSON{}
	for _, r := range scan(s.root) {
		out := storyJSON{Key: r.Key(), Stem: r.Stem, Script: r.Script, ID: r.ID, Status: r.Status, Words: r.Words,
			Estimate: r.Estimate, Rendered: r.Rendered, Lo: r.Lo, Hi: r.Hi, Worst: r.Worst(), Checks: r.Checks,
			Hook: r.Hook, Body: r.Body}
		if r.Hook == "" { // a new story: its Reddit title, then the post itself to read before a script is written
			if b, err := os.ReadFile(filepath.Join(s.root, storiesDir, r.Stem+".md")); err == nil {
				title, post, _ := strings.Cut(string(b), "\n")
				out.Hook = strings.TrimSpace(title)
				if r.Script == "" {
					out.Words = words(post)
					for _, para := range strings.Split(strings.ReplaceAll(post, "\r\n", "\n"), "\n\n") {
						if para = strings.TrimSpace(para); para != "" {
							out.Body = append(out.Body, para)
						}
					}
				}
			}
		}
		if out.Checks == nil {
			out.Checks = []Check{}
		}
		if r.Script != "" {
			out.Modified = mtime(filepath.Join(s.root, scriptsDir, r.Script))
		} else {
			out.Modified = mtime(filepath.Join(s.root, storiesDir, r.Stem+".md"))
		}
		if r.ID != "" && mtime(filepath.Join(s.root, reviewDir, r.ID+".mp4")) != 0 {
			out.Video = reviewDir + "/" + r.ID + ".mp4"
			out.Modified = max(out.Modified, mtime(filepath.Join(s.root, reviewDir, r.ID+".mp4")))
			if mtime(filepath.Join(s.root, reviewDir, r.ID+".jpg")) != 0 {
				out.Thumb = reviewDir + "/" + r.ID + ".jpg"
			}
		}
		applyStoryTracking(&out, tracking)
		stories = append(stories, out)
	}
	leets := []leetJSON{}
	for _, l := range scanLeet(s.root) {
		out := leetJSON{Slug: l.Slug, ID: l.ID(), Title: l.Title, Request: l.Request, Status: l.Status(),
			Seconds: l.Seconds, Error: l.Error, Video: s.rel(l.Video),
			Modified: mtime(filepath.Join(s.root, leetDir, l.Slug, "request.md"))}
		if l.Video != "" {
			out.Modified = max(out.Modified, mtime(l.Video))
			if out.Seconds == 0 {
				out.Seconds = s.duration(l.Video)
			}
		}
		if l.Staged {
			out.Thumb = reviewDir + "/" + l.ID() + ".jpg"
		}
		if b, err := os.ReadFile(filepath.Join(s.root, leetDir, l.Slug, "caption.txt")); err == nil {
			out.Caption = strings.TrimSpace(string(b))
		}
		leets = append(leets, out)
	}
	s.mu.Lock()
	jobs := make([]Job, 0, len(s.jobs))
	for i := len(s.jobs) - 1; i >= 0; i-- { // newest first
		j := *s.jobs[i]
		j.Lines = append([]string{}, j.Lines...)
		jobs = append(jobs, j)
	}
	s.mu.Unlock()
	memes := scanMemes(s.root)
	if memes == nil {
		memes = []Meme{}
	}
	for i := range memes {
		applyMemeTracking(&memes[i], tracking)
	}
	footage := scanFootage(s.root, memes)
	for i, ft := range footage {
		if ft.Duration == 0 {
			footage[i].Duration = s.duration(filepath.Join(s.root, ft.File))
		}
	}
	return map[string]any{"root": s.root, "pid": os.Getpid(), "version": version, "stories": stories, "leets": leets, "jobs": jobs,
		"memes": memes, "footage": footage, "projects": scanProjects(s.root, memes, footage), "trending": scanTrending(s.root), "reactions": scanReactions(s.root), "music": scanMusic(s.root), "llm": s.llmSwitch(),
		"publish": publishModes(s.root), "tracking": tracking, "now": time.Now()}
}

type action struct {
	Reopen   bool   `json:"reopen"`
	File     string `json:"file"` // recording to move into a new project
	Platform string `json:"platform"`
	Do       string `json:"do"`
	Key      string `json:"key"`       // story key or leet slug
	Text     string `json:"text"`      // revise instruction / leet question
	Notes    string `json:"notes"`     // leet notes
	MinScore *int   `json:"min_score"` // automemes: draft saved moments at or above this score; nil uses config.yaml
	URL      string `json:"url"`
	RemoteID string `json:"remote_id"`
	At       string `json:"at"`
	By       string `json:"by"`
}

var leetNumRe = regexp.MustCompile(`(?i)^\s*(leetcode\s*)?#?\d+\s*[.:)-]?\s*`)

var errBusy = fmt.Errorf("a batch / auto run is already going")

// quietActs open or write something instead of starting a job, so they still work while the card's
// recording has a scan / automemes / cuts job running.
var quietActs = map[string]bool{"edit": true, "meme-edit": true, "leet-folder": true, "reveal": true, "flags": true, "llm": true,
	"meme-make": true, "meme-merge": true, "meme-save": true, "meme-preview": true, "meme-caption-preview": true, "meme-dialogue-preview": true, "cc-preview": true, "open-capcut": true,
	"rank-label": true, "youtube-status": true, "instagram-status": true, "stats-enter": true, "stats-import": true}

// dropFolders are the folders the empty screens ask people to put files in.
var dropFolders = map[string]bool{"content/gta/recordings": true, "content/reddit/stories": true, "assets/music": true, "assets/soundeffects": true}

// llmSwitch is the app-wide LLM choice (work/llm.txt, storypipe/llm.py); "" = config.yaml decides (Claude).
func (s *server) llmSwitch() string {
	b, _ := os.ReadFile(filepath.Join(s.root, "work", "llm.txt"))
	return strings.TrimSpace(string(b))
}

// setLLM flips every agent to claude, codex or openrouter, checking OpenRouter is usable (key in .env) first.
func (s *server) setLLM(v string) (string, error) {
	if v != "claude" && v != "codex" && v != "openrouter" {
		return "", fmt.Errorf("llm must be claude, codex or openrouter")
	}
	py := filepath.Join(s.root, ".venv/bin/python")
	if v == "openrouter" || v == "codex" {
		check := exec.Command(py, "-m", "storypipe", "llm-env", "auto", "--llm", v)
		check.Dir = s.root
		if out, err := check.CombinedOutput(); err != nil {
			return "", fmt.Errorf("%s", strings.TrimSpace(string(out)))
		}
	}
	cmd := exec.Command(py, "-m", "storypipe", "llm", v)
	cmd.Dir = s.root
	out, err := cmd.CombinedOutput()
	if err != nil {
		return "", fmt.Errorf("%s", strings.TrimSpace(string(out)))
	}
	return strings.TrimSpace(string(out)), nil
}

// youtubeAccounts mirrors storypipe.publish.ACCOUNTS.
var youtubeAccounts = map[string]bool{"stories": true, "gta": true, "lc": true}

// youtubeStatus runs `storypipe youtube-status [account]`, which checks each saved login (refreshing an expired
// access token) and prints only {account, status, message} per account, never token contents.
func (s *server) youtubeStatus(account string) (string, error) {
	args := []string{"-m", "storypipe", "youtube-status"}
	if account != "" {
		if !youtubeAccounts[account] {
			return "", fmt.Errorf("unknown YouTube account %q", account)
		}
		args = append(args, account)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, filepath.Join(s.root, ".venv/bin/python"), args...)
	cmd.Dir = s.root
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		msg := strings.TrimSpace(stderr.String())
		if i := strings.LastIndex(msg, "\n"); i >= 0 {
			msg = msg[i+1:] // last line only: a traceback could carry request details
		}
		return "", fmt.Errorf("youtube status check failed: %s", msg)
	}
	var rows []map[string]string
	if err := json.Unmarshal(bytes.TrimSpace(out), &rows); err != nil {
		return "", fmt.Errorf("youtube status check printed something unexpected")
	}
	return strings.TrimSpace(string(out)), nil
}

// instagramStatus runs `storypipe instagram-status`, which checks the saved login (refreshing an expired
// token) and prints only {status, message}, never the token itself.
func (s *server) instagramStatus() (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, filepath.Join(s.root, ".venv/bin/python"), "-m", "storypipe", "instagram-status")
	cmd.Dir = s.root
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		msg := strings.TrimSpace(stderr.String())
		if i := strings.LastIndex(msg, "\n"); i >= 0 {
			msg = msg[i+1:] // last line only: a traceback could carry request details
		}
		return "", fmt.Errorf("instagram status check failed: %s", msg)
	}
	return strings.TrimSpace(string(out)), nil
}

// ffmpegTo runs ffmpeg with args, writing to a temp file next to dest and renaming it into place, so a failed or
// concurrent encode never leaves a truncated mp4 at dest for the "already cut" cache check to serve forever.
func ffmpegTo(dest string, args ...string) error {
	tmp, err := os.CreateTemp(filepath.Dir(dest), ".cut-*"+filepath.Ext(dest))
	if err != nil {
		return err
	}
	tmp.Close()
	defer os.Remove(tmp.Name())
	if out, err := exec.Command("ffmpeg", append(args, tmp.Name())...).CombinedOutput(); err != nil {
		return fmt.Errorf("cut failed: %v: %s", err, out)
	}
	os.Chmod(tmp.Name(), 0o644)
	return os.Rename(tmp.Name(), dest)
}

// keyBusy reports whether a job for this card is still running.
func (s *server) keyBusy(key string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, j := range s.jobs {
		if j.Running && j.Key == key {
			return true
		}
	}
	return false
}

// projectBusy reports a running job on the project: its recording, a meme, or a project-wide render.
func (s *server) projectBusy(folder, slug string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, j := range s.jobs {
		if j.Running && (j.Key == slug || j.Key == folder || strings.HasPrefix(j.Key, folder+"/")) {
			return true
		}
	}
	return false
}

// boardProject looks up a project by slug for actions scoped to one project.
func (s *server) boardProject(slug string) (Project, error) {
	// A leading dash could be parsed as a CLI option, leaving "memes" without a project.
	if slug == "" || filepath.Base(slug) != slug || strings.HasPrefix(slug, ".") || strings.HasPrefix(slug, "-") {
		return Project{}, fmt.Errorf("invalid project %q", slug)
	}
	p, ok := readProject(s.root, filepath.Join(projectsDir, slug))
	if !ok {
		return Project{}, fmt.Errorf("no project %q", slug)
	}
	return p, nil
}

func (s *server) projectAction(a action) (string, error) {
	s.projectMu.Lock()
	defer s.projectMu.Unlock()
	args := []string{"-m", "storypipe", "project", strings.TrimPrefix(a.Do, "project-")}
	name := strings.TrimSpace(a.Text)
	if a.Do == "project-new" {
		if s.keyBusy(a.File) {
			return "", fmt.Errorf("%s already has a job running", a.File)
		}
		// Accept only a recording the board offers in New footage.
		found := false
		for _, ft := range scanFootage(s.root, nil) {
			if ft.File == a.File && ft.Project == "" && s.safe(a.File) != "" {
				found = true
				break
			}
		}
		if !found {
			return "", fmt.Errorf("no new recording %q", a.File)
		}
		args = append(args, a.File)
		if name != "" {
			if strings.HasPrefix(name, "-") {
				args = append(args, "--name="+name)
			} else {
				args = append(args, "--name", name)
			}
		}
	} else {
		folder := filepath.Join(projectsDir, a.Key)
		if filepath.Base(a.Key) != a.Key || s.safe(folder+"/project.yaml") == "" {
			return "", fmt.Errorf("invalid project %q", a.Key)
		}
		if _, ok := readProject(s.root, folder); !ok {
			return "", fmt.Errorf("no project %q", a.Key)
		}
		if a.Do == "project-delete" && s.projectBusy(folder, a.Key) {
			return "", fmt.Errorf("%s has a job running", a.Key)
		}
		args = append(args, a.Key)
		if a.Do == "project-rename" {
			if strings.HasPrefix(name, "-") {
				args = append(args, "--")
			}
			args = append(args, name)
		}
	}
	cmd := exec.Command(filepath.Join(s.root, ".venv/bin/python"), args...)
	cmd.Dir = s.root
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		if msg := strings.TrimSpace(stderr.String()); msg != "" {
			return "", fmt.Errorf("%s", msg[strings.LastIndexByte(msg, '\n')+1:])
		}
		return "", err
	}
	msg := strings.TrimSpace(string(out))
	return msg[strings.LastIndexByte(msg, '\n')+1:], nil
}

func (s *server) act(a action) (string, error) {
	switch a.Do {
	case "studio":
		return s.studioAction(a)
	case "studio-result":
		return s.studioResult(a)
	case "project-new", "project-rename", "project-archive", "project-unarchive", "project-delete":
		return s.projectAction(a)
	case "cancel":
		return s.cancelJob(a.Text)
	case "stats":
		return s.statsReport()
	case "stats-pull":
		if !s.startStatsPull(false) {
			return "", fmt.Errorf("already pulling stats")
		}
		return "pulling stats", nil
	case "stats-enter":
		return s.statsEnter(a.Text)
	case "stats-import":
		return s.statsImport(a.Text)
	}

	// one job per card: a double click (or a click before the next poll greys the button) must not
	// upload twice or start two drafts of the same script
	if a.Key != "" && !quietActs[a.Do] && s.keyBusy(a.Key) {
		return "", fmt.Errorf("%s already has a job running", a.Key)
	}
	if a.Do == "leet" && s.keyBusy(leetSlug(a.Text)) {
		return "", fmt.Errorf("%s is already being made", leetSlug(a.Text))
	}
	upload := func(id, key string) (string, error) {
		args := []string{"upload", id}
		switch a.Platform {
		case "youtube":
			args = append(args, "--yt", "--keep-review-until-both")
		case "tiktok":
			args = append(args, "--tt", "--keep-review-until-both")
		case "instagram":
			args = append(args, "--ig", "--keep-review-until-both")
		case "":
		default:
			return "", fmt.Errorf("unknown upload platform %q", a.Platform)
		}
		s.storypipe("upload "+id, key, "upload", args...)
		return "uploading " + id, nil
	}

	var row *Row
	if a.Key != "" {
		for _, r := range scan(s.root) {
			if r.Key() == a.Key {
				row = &r
				break
			}
		}
	}
	var leet *Leet
	for _, l := range scanLeet(s.root) {
		if l.Slug == a.Key {
			leet = &l
			break
		}
	}
	var meme *Meme
	for _, m := range scanMemes(s.root) {
		if m.ID == a.Key {
			meme = &m
			break
		}
	}
	footage := func() (string, error) {
		p := s.safe(a.Key)
		rel := s.rel(p)
		if p == "" || !videoExtRe.MatchString(p) || mtime(p) == 0 {
			return "", fmt.Errorf("no recording %q", a.Key)
		}
		if projectOf(s.root, p) == nil {
			// A project's cuts/ video is a valid clip source too: compilations use their joined parts from there.
			cut := projectMedia(rel) && strings.Contains(rel, "/cuts/")
			if !cut && !strings.HasPrefix(rel, recordingsDir+"/") && !strings.HasPrefix(rel, legacyVideos+"/") {
				return "", fmt.Errorf("no recording %q", a.Key)
			}
			switch a.Do {
			case "scan", "cuts", "automemes", "cuts-flags", "automemes-flags", "find-clips", "find", "flag-edit":
				//lint:ignore ST1005 shown to the user as-is
				return "", fmt.Errorf("Start a project for this recording first")
			}
		}
		return rel, nil
	}
	needMeme := func() error {
		if meme == nil {
			return fmt.Errorf("no meme %q", a.Key)
		}
		return nil
	}
	needRow := func() error {
		if row == nil {
			return fmt.Errorf("no story %q", a.Key)
		}
		return nil
	}
	needLeet := func() error {
		if leet == nil {
			return fmt.Errorf("no animation %q", a.Key)
		}
		return nil
	}

	switch a.Do {
	case "fetch":
		if s.busy("fetch") {
			return "", fmt.Errorf("already fetching")
		}
		s.storypipe("fetch reddit", "", "fetch", "fetch")
		return "fetching top Reddit posts", nil
	case "auto", "batch":
		if s.busy("batch", "auto") {
			return "", errBusy
		}
		if a.Do == "batch" {
			// a script edited after its render: drop the old render so batch re-renders it
			for _, r := range scan(s.root) {
				if r.Status == "stale" {
					for _, ext := range []string{".mp4", ".jpg", ".txt"} {
						os.Remove(filepath.Join(s.root, reviewDir, r.ID+ext))
					}
				}
			}
			s.storypipe("batch render", "", "batch", "batch")
			return "rendering every new script", nil
		}
		s.storypipe("auto: write + render new stories", "", "auto", "auto")
		return "a headless agent is writing + rendering every new story", nil
	case "write":
		if err := needRow(); err != nil {
			return "", err
		}
		if row.Status != "new" {
			return "", fmt.Errorf("%s already has a script; fix or revise it", a.Key)
		}
		s.draft(*row, newPrompt(s.root, row.Stem))
		return "writing " + a.Key, nil
	case "writeall":
		n := 0
		for _, r := range scan(s.root) {
			if r.Status == "new" && !s.keyBusy(r.Key()) {
				s.draft(r, newPrompt(s.root, r.Stem))
				n++
			}
		}
		return fmt.Sprintf("writing %d new stories", n), nil
	case "fix":
		if err := needRow(); err != nil {
			return "", err
		}
		p := row.Problems()
		if row.Script == "" || len(p) == 0 {
			return "", fmt.Errorf("nothing to fix")
		}
		s.draft(*row, revisePrompt(s.root, *row, "Fix these problems: "+strings.Join(p, "; ")+"."))
		return "fixing " + a.Key, nil
	case "revise":
		if err := needRow(); err != nil {
			return "", err
		}
		if row.Script == "" || strings.TrimSpace(a.Text) == "" {
			return "", fmt.Errorf("revise needs a script and an instruction")
		}
		if row.Status == "rendered" || row.Status == "stale" { // seen in review: change it and put it back
			s.reviseRender(*row, strings.TrimSpace(a.Text))
			return "revising " + a.Key + ", then re-rendering it back into review", nil
		}
		s.draft(*row, revisePrompt(s.root, *row, a.Text))
		return "revising " + a.Key, nil
	case "rerender": // the script was edited by hand: render it again, back into review
		if err := needRow(); err != nil {
			return "", err
		}
		if row.Script == "" || row.Status == "posted" {
			return "", fmt.Errorf("%s has nothing to re-render", a.Key)
		}
		s.reviseRender(*row, "")
		return "re-rendering " + a.Key, nil
	case "upload":
		if err := needRow(); err != nil {
			return "", err
		}
		if row.Status != "rendered" && row.Status != "stale" {
			return "", fmt.Errorf("%s isn't rendered", a.Key)
		}
		if err := plainID(row.ID); err != nil {
			return "", err
		}
		return upload(row.ID, a.Key)
	case "posted", "hand-post":
		if err := needRow(); err != nil {
			return "", err
		}
		if row.Status != "rendered" && row.Status != "stale" {
			return "", fmt.Errorf("%s isn't rendered", a.Key)
		}
		if err := plainID(row.ID); err != nil {
			return "", err
		}
		return s.logPosted(row.ID, a.Key, a)
	case "posted-all":
		if a.Key == "" {
			s.storypipe("posted all", "", "posted", "posted", "all")
			return "flagging every video in review as posted with details missing", nil
		}
		p, err := s.boardProject(a.Key)
		if err != nil {
			return "", err
		}
		ids := []string{}
		for _, m := range scanMemes(s.root) {
			if m.Project == p.Slug && m.Status == "rendered" {
				ids = append(ids, m.ID)
			}
		}
		if len(ids) == 0 {
			return "", fmt.Errorf("no videos in review for %s", p.Name)
		}
		s.storypipe("posted "+p.Name, "", "posted", append([]string{"posted"}, ids...)...)
		return fmt.Sprintf("flagging %d %s videos as posted with details missing", len(ids), p.Name), nil
	case "edit":
		if err := needRow(); err != nil {
			return "", err
		}
		path := filepath.Join(s.root, storiesDir, row.Stem+".md")
		if row.Script != "" {
			path = filepath.Join(s.root, scriptsDir, row.Script)
		}
		return "opened " + s.rel(path), openEditor(path)

	case "leet":
		if strings.TrimSpace(a.Text) == "" {
			return "", fmt.Errorf("type a LeetCode question")
		}
		args := []string{"leet"}
		if strings.TrimSpace(a.Notes) != "" {
			args = append(args, "--notes="+a.Notes)
		}
		args = append(args, "--", a.Text) // a question starting with "-" isn't a flag
		title := strings.SplitN(strings.TrimSpace(a.Text), "\n", 2)[0]
		s.storypipe("leet: "+title, leetSlug(a.Text), "leet", args...)
		return "a headless agent is making the video (10-30 min)", nil
	case "leet-notes":
		if err := needLeet(); err != nil {
			return "", err
		}
		if strings.TrimSpace(a.Notes) == "" {
			return "", fmt.Errorf("type the notes to add")
		}
		s.storypipe("leet: revise "+leet.Slug, leet.Slug, "leet", "leet", leet.Slug, "--notes="+a.Notes)
		return "a headless agent is revising " + leet.Slug, nil
	case "leet-stage":
		if err := needLeet(); err != nil {
			return "", err
		}
		s.storypipe("stage "+leet.ID(), leet.Slug, "stage", "leet", leet.Slug, "--stage")
		return "staging " + leet.ID(), nil
	case "leet-upload":
		if err := needLeet(); err != nil {
			return "", err
		}
		if leet.Posted || !leet.Staged {
			return "", fmt.Errorf("%s isn't staged (or is already posted)", leet.ID())
		}
		return upload(leet.ID(), leet.Slug)
	case "leet-folder":
		if err := needLeet(); err != nil {
			return "", err
		}
		return "", exec.Command("open", filepath.Join(s.root, leetDir, leet.Slug)).Run()
	case "llm": // the header's CLAUDE / CODEX / OPENROUTER button
		return s.setLLM(a.Text)
	case "youtube-status": // the header's YouTube panel: a.Text = one account, or "" for all; returns JSON
		return s.youtubeStatus(a.Text)
	case "instagram-status": // the header's Instagram panel: returns {status, message} JSON
		// No login job: Instagram creds are a non-expiring token + user id in .env (IG_ACCESS_TOKEN /
		// IG_USER_ID), generated once in the Meta app. Nothing to sign into from here.
		return s.instagramStatus()
	case "youtube-login": // browser sign-in for one account, as a job (Google's consent screen opens in the browser)
		if !youtubeAccounts[a.Text] {
			return "", fmt.Errorf("unknown YouTube account %q", a.Text)
		}
		key := "youtube-" + a.Text
		if s.keyBusy(key) {
			return "", fmt.Errorf("%s sign-in is already open in the browser", a.Text)
		}
		s.storypipe("youtube sign-in "+a.Text, key, "youtube-login", "youtube-auth", a.Text, "--force")
		return "finish the " + a.Text + " sign-in in your browser", nil
	case "flags": // the player saved its flags (a.Text = JSON list)
		f, err := footage()
		if err != nil {
			return "", err
		}
		var flags []Flag
		if err := json.Unmarshal([]byte(a.Text), &flags); err != nil {
			return "", fmt.Errorf("bad flags: %v", err)
		}
		return "", writeFlags(s.root, filepath.Join(s.root, f), flags)
	case "rank-label": // K / X in the clips player: tell the ranker this moment is (not) wanted
		f, err := footage()
		if err != nil {
			return "", err
		}
		var in struct {
			T     float64
			Label int
			Note  string
		}
		if err := json.Unmarshal([]byte(a.Text), &in); err != nil {
			return "", fmt.Errorf("bad rank-label: %v", err)
		}
		if in.T < 0 || in.T != in.T || (in.Label != 0 && in.Label != 1) {
			return "", fmt.Errorf("rank-label needs t >= 0 and label 0 or 1")
		}
		note := strings.TrimSpace(in.Note)
		if len(note) > 300 {
			note = note[:300]
		}
		ev := RankEvent{Event: "label", Video: filepath.ToSlash(f), T: in.T, Label: in.Label, Note: note}
		return map[int]string{1: "kept", 0: "skipped"}[in.Label] + " for the ranker", appendRankEvent(s.root, ev)
	case "meme-make": // save a recording range as a draft
		f, err := footage()
		if err != nil {
			return "", err
		}
		var in struct {
			T, End float64
			Note   string
			Preset string
			Size   int
		}
		if err := json.Unmarshal([]byte(a.Text), &in); err != nil {
			return "", fmt.Errorf("bad meme-make: %v", err)
		}
		stem := strings.TrimSuffix(filepath.Base(f), filepath.Ext(f))
		anchor := in.T
		if in.End <= in.T {
			cmd := exec.Command(filepath.Join(s.root, ".venv/bin/python"), "-m", "storypipe", "flag-window",
				f, strconv.FormatFloat(in.T, 'f', -1, 64), "--notes", in.Note)
			cmd.Dir = s.root
			out, err := cmd.CombinedOutput()
			if err != nil {
				return "", fmt.Errorf("locating flagged event: %w: %s", err, strings.TrimSpace(string(out)))
			}
			var window []float64
			if json.Unmarshal(out, &window) != nil || len(window) != 2 || window[0] < 0 || window[1] <= window[0] {
				return "", fmt.Errorf("invalid reviewed flag window")
			}
			in.T, in.End = window[0], window[1]
		}
		note := strings.TrimSpace(in.Note)
		caption, sfx, preset := "", []Flag{}, in.Preset
		if strings.HasPrefix(strings.ToLower(note), "sfx:") {
			sfx = append(sfx, Flag{T: anchor, Note: note})
		} else {
			caption = note
		}
		for _, other := range readFlags(s.root, filepath.Join(s.root, f)) { // pull in any other sfx/preset flags inside this clip's range
			if other.T == anchor && other.Note == in.Note {
				continue
			}
			if other.T < in.T || other.T >= in.End {
				continue
			}
			if strings.HasPrefix(strings.ToLower(strings.TrimSpace(other.Note)), "sfx:") {
				sfx = append(sfx, other)
			}
			if preset == "" {
				preset = other.Preset
			}
		}
		s.projectMu.Lock()
		defer s.projectMu.Unlock()
		id := uniqueMemeID(s.root, fmt.Sprintf("%s-%d", slugify(stem), int(anchor)))
		path := filepath.Join(memesDirFor(s.root, filepath.Join(s.root, f)), id+".md")
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			return "", err
		}
		if err := os.WriteFile(path, []byte(memeMarkdown(f, in.T, in.End, caption, preset, in.Size, sfx)), 0o644); err != nil {
			return "", err
		}
		// First-write provenance so publish snapshots know this draft was hand-made in Storydesk.
		// The draft is already on disk; a provenance failure must not report meme-make as failed.
		prov := exec.Command(filepath.Join(s.root, ".venv/bin/python"), "-m", "storypipe", "provenance", id, "hand")
		prov.Dir = s.root
		if out, err := prov.CombinedOutput(); err != nil {
			return "made " + id + " in Memes (provenance not recorded: " + strings.TrimSpace(string(out)) + ")", nil
		}
		return "made " + id + " in Memes", nil
	case "meme-caption-preview", "meme-dialogue-preview":
		args := []string{"-m", "storypipe", a.Do}
		timeout := 20 * time.Second
		if a.Do == "meme-dialogue-preview" {
			clip, err := footage()
			if err != nil {
				return "", err
			}
			args = append(args, clip)
			timeout = 2 * time.Minute
		} else if err := needMeme(); err != nil {
			return "", err
		}
		if len(a.Text) > 32000 {
			return "", fmt.Errorf("draft is too large to preview")
		}
		ctx, cancel := context.WithTimeout(context.Background(), timeout)
		defer cancel()
		cmd := exec.CommandContext(ctx, filepath.Join(s.root, ".venv/bin/python"), args...)
		cmd.Dir = s.root
		cmd.Stdin = strings.NewReader(a.Text)
		var stderr strings.Builder
		cmd.Stderr = &stderr
		out, err := cmd.Output()
		if ctx.Err() != nil {
			return "", fmt.Errorf("%s timed out", a.Do)
		}
		if err != nil {
			if message := strings.TrimSpace(stderr.String()); message != "" {
				return "", fmt.Errorf("%s", message)
			}
			return "", err
		}
		return strings.TrimSpace(string(out)), nil
	case "meme-preview":
		f, err := footage()
		if err != nil {
			return "", err
		}
		var in struct{ T, End float64 }
		if err := json.Unmarshal([]byte(a.Text), &in); err != nil || in.T < 0 || in.End <= in.T {
			return "", fmt.Errorf("set a valid preview range")
		}
		source := filepath.Join(s.root, f)
		dir := filepath.Join(s.root, "work", "meme-preview")
		if err := os.MkdirAll(dir, 0o755); err != nil {
			return "", err
		}
		base := fmt.Sprintf("%s-%d-%.2f-%.2f.mp4", slugify(f), mtime(source), in.T, in.End)
		dest := filepath.Join(dir, base)
		if mtime(dest) == 0 {
			if err := ffmpegTo(dest, "-v", "error", "-y", "-ss", fmt.Sprintf("%.2f", in.T), "-i", source,
				"-t", fmt.Sprintf("%.2f", in.End-in.T), "-vf", "scale=960:-2",
				"-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
				"-c:a", "aac", "-movflags", "+faststart"); err != nil {
				return "", err
			}
		}
		return s.rel(dest), nil
	case "cc-preview": // instant color-correction preview: cut [t,end) plain and with the chosen preset
		f, err := footage()
		if err != nil {
			return "", err
		}
		var in struct {
			T, End float64
			Preset string
		}
		if err := json.Unmarshal([]byte(a.Text), &in); err != nil {
			return "", fmt.Errorf("bad cc-preview: %v", err)
		}
		filter, ok := CCPresets[in.Preset]
		if !ok {
			return "", fmt.Errorf("unknown preset %q", in.Preset)
		}
		if in.End <= in.T {
			in.T, in.End = initialClipRange(in.T-20, s.duration(filepath.Join(s.root, f)))
		}
		stem := strings.TrimSuffix(filepath.Base(f), filepath.Ext(f))
		dir := filepath.Join(s.root, "work", "cc-preview")
		if err := os.MkdirAll(dir, 0o755); err != nil {
			return "", err
		}
		// both endpoints in the cache key: re-picking a preset after the range changed (e.g. after
		// zooming/re-flagging) must not serve a stale preview cut from the old range.
		base := fmt.Sprintf("%s_%d-%d", slugify(stem), int(in.T*100), int(in.End*100))
		orig := filepath.Join(dir, base+"_orig.mp4")
		corrected := filepath.Join(dir, base+"_"+in.Preset+".mp4")
		cut := func(dest string, vf string) error {
			if mtime(dest) != 0 {
				return nil
			}
			args := []string{"-v", "error", "-y", "-ss", fmt.Sprintf("%.2f", in.T), "-i", filepath.Join(s.root, f),
				"-t", fmt.Sprintf("%.2f", in.End-in.T)}
			if vf != "" {
				args = append(args, "-vf", vf)
			}
			args = append(args, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
				"-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart")
			return ffmpegTo(dest, args...)
		}
		if err := cut(orig, ""); err != nil {
			return "", err
		}
		if err := cut(corrected, filter); err != nil {
			return "", err
		}
		b, _ := json.Marshal(map[string]string{"original": s.rel(orig), "corrected": s.rel(corrected)})
		return string(b), nil
	case "palmier": // grade [t, end) in Palmier Pro (must be open) and export it to cuts/palmier/; the timeline stays editable there
		f, err := footage()
		if err != nil {
			return "", err
		}
		var in struct {
			T, End float64
			Preset string
		}
		if err := json.Unmarshal([]byte(a.Text), &in); err != nil {
			return "", fmt.Errorf("bad palmier: %v", err)
		}
		if in.End <= in.T {
			in.T, in.End = initialClipRange(in.T-20, s.duration(filepath.Join(s.root, f)))
		}
		look := in.Preset
		if look == "" {
			look = "none"
		}
		stem := strings.TrimSuffix(filepath.Base(f), filepath.Ext(f))
		name := fmt.Sprintf("%s-%d", slugify(stem), int(in.T))
		s.storypipe("palmier: "+name+" ("+look+")", a.Key, "palmier", "palmier", f,
			fmt.Sprintf("%.2f", in.T), fmt.Sprintf("%.2f", in.End), "--look", look, "--name", name)
		return "sending " + name + " to Palmier Pro (" + look + "); the export lands in " + cutsDir + "/palmier/", nil
	case "open-capcut": // cut [t, end) out for the user to grade in CapCut by hand (optional, manual touch-up)
		f, err := footage()
		if err != nil {
			return "", err
		}
		var in struct{ T, End float64 }
		if err := json.Unmarshal([]byte(a.Text), &in); err != nil {
			return "", fmt.Errorf("bad open-capcut: %v", err)
		}
		if in.End <= in.T {
			in.T, in.End = initialClipRange(in.T-20, s.duration(filepath.Join(s.root, f)))
		}
		dest := filepath.Join(cutsDirFor(s.root, filepath.Join(s.root, f)), fmt.Sprintf("cc_%d-%d.mp4", int(in.T*100), int(in.End*100)))
		if mtime(dest) == 0 {
			if err := os.MkdirAll(filepath.Dir(dest), 0o755); err != nil {
				return "", err
			}
			if err := ffmpegTo(dest, "-v", "error", "-y", "-ss", fmt.Sprintf("%.2f", in.T), "-i", filepath.Join(s.root, f),
				"-t", fmt.Sprintf("%.2f", in.End-in.T), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
				"-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"); err != nil {
				return "", err
			}
		}
		if err := exec.Command("open", "-a", "CapCut", dest).Start(); err != nil {
			exec.Command("open", "-R", dest).Run()
			return "CapCut isn't installed as \"CapCut\"; revealed the cut clip in Finder instead", nil
		}
		return "opened in CapCut: " + filepath.Base(dest), nil
	case "find-clips", "find":
		f, err := footage()
		if err != nil {
			return "", err
		}
		query := strings.Join(strings.Fields(a.Text), " ")
		if query == "" {
			return "", fmt.Errorf("describe the clip you want")
		}
		if len(query) > 400 {
			return "", fmt.Errorf("keep the description under 400 characters")
		}
		title := query
		if len(title) > 80 {
			title = title[:80]
		}
		// One argv. A separate --notes value that starts with "-" is parsed as a flag, so
		// "- timelapse ..." never reaches the search.
		s.storypipe("find: "+title, a.Key, "find", "find", f, "--notes="+query)
		return "searching " + filepath.Base(f) + " for that clip", nil
	case "flag-edit":
		f, err := footage()
		if err != nil {
			return "", err
		}
		notes := strings.TrimSpace(a.Notes)
		if len([]rune(notes)) > 4000 || strings.ContainsRune(notes, 0) {
			return "", fmt.Errorf("keep the edit brief under 4001 characters")
		}
		s.projectMu.Lock()
		defer s.projectMu.Unlock()
		if s.keyBusy(a.Key) {
			return "", fmt.Errorf("this recording already has a job running")
		}
		count := len(readFlags(s.root, filepath.Join(s.root, f)))
		if count < 1 || count > 24 {
			return "", fmt.Errorf("set between 1 and 24 flags on the recording")
		}
		s.storypipe("edit flags: "+filepath.Base(f), f, "flag-edit", "flag-edit", f, "--notes="+notes)
		return "editing your flags into one Short for Review", nil
	case "scan", "cuts", "automemes", "cuts-flags", "automemes-flags":
		f, err := footage()
		if err != nil {
			return "", err
		}
		kind := strings.TrimSuffix(a.Do, "-flags")
		if s.busy("scan", "automemes") && kind != "cuts" {
			return "", fmt.Errorf("a scan / meme run is already going")
		}
		args := []string{kind, f}
		if kind != a.Do {
			args = append(args, "--flags")
		}
		if kind == "automemes" {
			args = append(args, "--drafts-only")
			if a.Do == "automemes" && a.MinScore != nil {
				if *a.MinScore < 0 || *a.MinScore > 100 {
					return "", fmt.Errorf("score must be a whole number from 0 to 100")
				}
				args = append(args, "--min-score", strconv.Itoa(*a.MinScore))
			}
		}
		title := map[string]string{"scan": "scan ", "cuts": "cuts ", "automemes": "agent memes: ",
			"cuts-flags": "cut flags: ", "automemes-flags": "agent memes from flags: "}[a.Do] + filepath.Base(f)
		s.storypipe(title, a.Key, kind, args...)
		floor := ""
		if a.Do == "automemes" && a.MinScore != nil {
			floor = fmt.Sprintf(" at score %d or higher", *a.MinScore)
		}
		cuts := s.rel(cutsDirFor(s.root, filepath.Join(s.root, f)))
		return map[string]string{"scan": "scanning " + filepath.Base(f) + " for moments (~3 min per hour)",
			"cuts": "cutting raw clips into " + cuts + "/", "automemes": "the agent is drafting moments" + floor,
			"cuts-flags": "cutting your flagged moments into " + cuts + "/", "automemes-flags": "the agent is clipping your flags"}[a.Do], nil
	case "memes":
		if s.busy("memes") {
			return "", fmt.Errorf("already rendering memes")
		}
		p, err := s.boardProject(a.Key)
		if err != nil {
			return "", err
		}
		if err := p.needsRecording(); err != nil {
			return "", err
		}
		s.storypipe("render memes: "+p.Name, p.Slug, "memes", "memes", p.Slug)
		return "rendering new memes in " + p.Name, nil
	case "meme-open-capcut", "meme-open-palmier":
		if err := needMeme(); err != nil {
			return "", err
		}
		return s.openEdited(meme, a.Do, a.Text)
	case "meme-render":
		if err := needMeme(); err != nil {
			return "", err
		}
		if meme.MissingRecording {
			if p, err := s.boardProject(meme.Project); err == nil && (meme.Parts != nil || meme.Clip == p.Video) {
				return "", p.needsRecording()
			}
			return "", fmt.Errorf("recording missing: put %s in %s", filepath.Base(meme.Clip), filepath.Dir(meme.Clip))
		}
		s.storypipe("render "+meme.ID, meme.ID, "memes", "meme", meme.File)
		return "rendering " + meme.ID, nil
	case "meme-revise":
		if err := needMeme(); err != nil {
			return "", err
		}
		if meme.Status == "posted" || s.safe(meme.File) == "" {
			return "", fmt.Errorf("this draft cannot be revised")
		}
		notes := strings.TrimSpace(a.Notes)
		if notes == "" {
			return "", fmt.Errorf("type revision notes for the agent")
		}
		if len(notes) > 16000 || len(a.Text) > 32000 || strings.ContainsRune(notes+a.Text, 0) {
			return "", fmt.Errorf("revision notes or draft are too large or contain invalid text")
		}
		// Source before flags so argparse always binds the draft path (and so a
		// draft body that starts with "-" cannot be mistaken for an option).
		args := []string{"meme-revise", meme.File, "--notes=" + notes, "--draft=" + a.Text}
		if a.Reopen {
			return s.reviseAndOpen(meme, args)
		}
		s.storypipe("revise "+meme.ID, meme.ID, "meme-revise", args...)
		return "sent revision notes to the agent", nil
	case "meme-upload":
		if err := needMeme(); err != nil {
			return "", err
		}
		if meme.Status != "rendered" {
			return "", fmt.Errorf("%s isn't rendered", meme.ID)
		}
		if err := plainID(meme.ID); err != nil {
			return "", err
		}
		return upload(meme.ID, meme.ID)
	case "meme-posted", "meme-hand-post":
		if err := needMeme(); err != nil {
			return "", err
		}
		if meme.Status != "rendered" {
			return "", fmt.Errorf("%s isn't rendered", meme.ID)
		}
		if err := plainID(meme.ID); err != nil {
			return "", err
		}
		return s.logPosted(meme.ID, meme.ID, a)
	case "unpost", "meme-unpost":
		id := ""
		if a.Do == "meme-unpost" {
			if err := needMeme(); err != nil {
				return "", err
			}
			id = meme.ID
		} else {
			if err := needRow(); err != nil {
				return "", err
			}
			id = row.ID
		}
		if err := plainID(id); err != nil {
			return "", err
		}
		switch a.Platform {
		case "youtube", "tiktok", "instagram":
		default:
			return "", fmt.Errorf("pick the platform the post was deleted from")
		}
		// The post was deleted on the platform: forget it so Post uploads the video again.
		s.storypipe("unpost "+id+" "+a.Platform, a.Key, "posted", "unpost", id, "--platform", a.Platform)
		return "forgetting " + id + " on " + a.Platform, nil
	case "meme-posted-all":
		var ids []string
		for _, m := range scanMemes(s.root) {
			if m.Status == "rendered" {
				if err := plainID(m.ID); err != nil {
					return "", err
				}
				ids = append(ids, m.ID)
			}
		}
		if len(ids) == 0 {
			return "", fmt.Errorf("no rendered memes in review")
		}
		args := append([]string{"posted"}, ids...)
		s.storypipe("posted all clips", strings.Join(ids, ","), "posted", args...)
		return fmt.Sprintf("flagging %d memes as posted with details missing; review files stay until platforms are logged", len(ids)), nil
	case "meme-save":
		if err := needMeme(); err != nil {
			return "", err
		}
		if meme.Status == "posted" {
			return "", fmt.Errorf("%s is already posted", meme.ID)
		}
		p := s.safe(meme.File)
		if p == "" {
			return "", fmt.Errorf("invalid draft path")
		}
		tmp, err := os.CreateTemp(filepath.Dir(p), ".draft-*")
		if err != nil {
			return "", err
		}
		defer os.Remove(tmp.Name())
		_, err = tmp.WriteString(a.Text)
		if err == nil {
			err = tmp.Chmod(0o644) // CreateTemp makes it 0600; keep the meme file's usual mode
		}
		closeErr := tmp.Close()
		if err != nil {
			return "", err
		}
		if closeErr != nil {
			return "", closeErr
		}
		return "saved " + meme.ID, os.Rename(tmp.Name(), p)
	case "meme-merge": // join memes end to end, in the order picked, as a compilation draft
		var ids []string
		if err := json.Unmarshal([]byte(a.Text), &ids); err != nil {
			return "", fmt.Errorf("bad meme-merge: %v", err)
		}
		s.projectMu.Lock()
		defer s.projectMu.Unlock()
		id, err := mergeMemes(s.root, ids)
		if err != nil {
			return "", err
		}
		return "made " + id + " in Memes: render it to join the clips", nil
	case "meme-edit":
		if err := needMeme(); err != nil {
			return "", err
		}
		return "opened " + meme.File, openEditor(filepath.Join(s.root, meme.File))
	case "meme-delete": // didn't like the result: remove the source .md and any rendered review files
		if err := needMeme(); err != nil {
			return "", err
		}
		if err := plainID(meme.ID); err != nil {
			return "", err
		}
		if s.keyBusy(meme.ID) {
			return "", fmt.Errorf("%s is still running", meme.ID)
		}
		if ev, ok := memeDeleteEvent(*meme); ok && a.Text != "undo" { // undoing "Add to Edit" says nothing about the moment
			appendRankEvent(s.root, ev) // best effort: a failed log line must not block the delete
		}
		for _, p := range []string{
			filepath.Join(s.root, meme.File),
			filepath.Join(s.root, reviewDir, meme.ID+".mp4"),
			filepath.Join(s.root, reviewDir, meme.ID+".jpg"),
			filepath.Join(s.root, reviewDir, meme.ID+".txt"),
		} {
			if err := os.Remove(p); err != nil && !os.IsNotExist(err) {
				return "", err
			}
		}
		if b, err := os.ReadFile(filepath.Join(s.root, "posted.txt")); err == nil {
			var kept []string
			for _, id := range strings.Fields(string(b)) {
				if id != meme.ID {
					kept = append(kept, id)
				}
			}
			os.WriteFile(filepath.Join(s.root, "posted.txt"), []byte(strings.Join(kept, "\n")+"\n"), 0o644)
		}
		return "deleted " + meme.ID, nil
	case "reveal":
		if p := s.safe(a.Key); p != "" {
			if dropFolders[a.Key] { // "Show the folder" on an empty screen: git doesn't keep empty folders
				if err := os.MkdirAll(p, 0o755); err != nil {
					return "", err
				}
			}
			return "", exec.Command("open", "-R", p).Run()
		}
		return "", fmt.Errorf("bad path")
	}
	return "", fmt.Errorf("unknown action %q", a.Do)
}

func (s *server) logPosted(id, key string, a action) (string, error) {
	if a.Platform != "" || a.URL != "" || a.RemoteID != "" {
		if a.Platform == "" {
			return "", fmt.Errorf("hand-post needs a platform")
		}
		if strings.TrimSpace(a.URL) == "" && strings.TrimSpace(a.RemoteID) == "" {
			return "", fmt.Errorf("hand-post needs a URL or remote id")
		}
		args := []string{"posted", id, "--platform", a.Platform}
		if strings.TrimSpace(a.URL) != "" {
			args = append(args, "--url", strings.TrimSpace(a.URL))
		}
		if strings.TrimSpace(a.RemoteID) != "" {
			args = append(args, "--remote-id", strings.TrimSpace(a.RemoteID))
		}
		if strings.TrimSpace(a.At) != "" {
			args = append(args, "--at", strings.TrimSpace(a.At))
		}
		if strings.TrimSpace(a.By) != "" {
			args = append(args, "--by", strings.TrimSpace(a.By))
		}
		s.storypipe("hand-post "+id+" "+a.Platform, key, "posted", args...)
		return "logging hand post for " + id + " on " + a.Platform, nil
	}
	s.storypipe("posted "+id, key, "posted", "posted", id)
	return "flagged " + id + " as posted with details missing", nil
}

// leetSlug mirrors storypipe.leet.slugify closely enough to tie a running job to its card.
func leetSlug(q string) string {
	first := strings.SplitN(strings.TrimSpace(q), "\n", 2)[0]
	first = leetNumRe.ReplaceAllString(first, "")
	return slugify(first)
}

func openEditor(path string) error {
	if code, err := exec.LookPath("code"); err == nil {
		return exec.Command(code, path).Start()
	}
	return exec.Command("open", "-t", path).Start()
}

// safe resolves a root-relative path, refusing anything outside the project.
func (s *server) safe(rel string) string {
	root := filepath.Clean(s.root)
	p := filepath.Clean(filepath.Join(root, rel))
	if !strings.HasPrefix(p, root+string(os.PathSeparator)) {
		return ""
	}
	// a symlink inside the project mustn't lead out of it
	if real, err := filepath.EvalSymlinks(p); err == nil {
		realRoot, _ := filepath.EvalSymlinks(root)
		if !strings.HasPrefix(real, realRoot+string(os.PathSeparator)) {
			return ""
		}
	}
	return p
}

// plainID refuses ids that storypipe would read as something else: "", "all" (= every video) or a flag.
func plainID(id string) error {
	if id == "" || id == "all" || strings.HasPrefix(id, "-") {
		return fmt.Errorf("refusing id %q", id)
	}
	return nil
}

// localOnly refuses requests that didn't come from the board itself: a DNS-rebound hostname (Host isn't
// loopback), and cross-site POSTs (a page elsewhere can send text/plain or form posts without a CORS
// preflight, so /api/act needs application/json and, when the browser sends one, a loopback Origin).
func localOnly(next http.Handler) http.Handler {
	loopback := func(hostport string) bool {
		h := hostport
		if host, _, err := net.SplitHostPort(hostport); err == nil {
			h = host
		}
		return h == "127.0.0.1" || h == "localhost" || h == "::1"
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !loopback(r.Host) {
			http.Error(w, "forbidden host", http.StatusForbidden)
			return
		}
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			ct, _, _ := strings.Cut(r.Header.Get("Content-Type"), ";")
			o := r.Header.Get("Origin")
			u, err := url.Parse(o)
			if strings.TrimSpace(ct) != "application/json" || (o != "" && (err != nil || !loopback(u.Host))) {
				http.Error(w, "forbidden", http.StatusForbidden)
				return
			}
		}
		next.ServeHTTP(w, r)
	})
}

// appOnly: Storydesk is a Mac app, not a website. The server makes a secret token (tokenPath, 0600) that only the
// app reads; the app hands it over as a cookie, a header, or ?t= on media URLs. A browser gets a refusal page.
func (s *server) appOnly(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got := r.Header.Get("X-Storydesk-Token")
		if c, err := r.Cookie("storydesk"); err == nil && got == "" {
			got = c.Value
		}
		if got == "" {
			got = r.URL.Query().Get("t")
		}
		if s.token == "" || subtle.ConstantTimeCompare([]byte(got), []byte(s.token)) != 1 {
			http.Error(w, "Storydesk only runs as the Mac app: open ~/Applications/Storydesk.app", http.StatusForbidden)
			return
		}
		next.ServeHTTP(w, r)
	})
}

// tokenPath is where the server keeps the app's secret: ~/Library/Application Support/Storydesk/token.
func tokenPath() string {
	dir, _ := os.UserConfigDir()
	return filepath.Join(dir, "Storydesk", "token")
}

// loadToken reads the app token, making one the first time.
func loadToken() (string, error) {
	p := tokenPath()
	if b, err := os.ReadFile(p); err == nil && len(strings.TrimSpace(string(b))) >= 32 {
		return strings.TrimSpace(string(b)), nil
	}
	buf := make([]byte, 32)
	if _, err := rand.Read(buf); err != nil {
		return "", err
	}
	tok := hex.EncodeToString(buf)
	if err := os.MkdirAll(filepath.Dir(p), 0o700); err != nil {
		return "", err
	}
	return tok, os.WriteFile(p, []byte(tok+"\n"), 0o600)
}

func (s *server) handler() http.Handler {
	mux := http.NewServeMux()
	ui, _ := fs.Sub(uiFS, "ui")
	files := http.FileServer(http.FS(ui))
	// embedded files carry no modtime, so WebKit would heuristically keep serving the old UI after a rebuild
	mux.Handle("/", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-cache")
		files.ServeHTTP(w, r)
	}))
	mux.HandleFunc("/api/board", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(s.board())
	})
	mux.HandleFunc("/api/stop-if-idle", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST only", http.StatusMethodNotAllowed)
			return
		}
		if !s.actions.TryLock() {
			http.Error(w, "action in progress", http.StatusConflict)
			return
		}
		defer s.actions.Unlock()
		if s.busy() {
			http.Error(w, "job running", http.StatusConflict)
			return
		}
		select {
		case <-s.stop:
		default:
			close(s.stop)
		}
		w.WriteHeader(http.StatusNoContent)
	})
	mux.HandleFunc("/api/act", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST only", http.StatusMethodNotAllowed)
			return
		}
		s.actions.RLock()
		defer s.actions.RUnlock()
		select {
		case <-s.stop:
			http.Error(w, "server restarting", http.StatusServiceUnavailable)
			return
		default:
		}
		var a action
		if err := json.NewDecoder(r.Body).Decode(&a); err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)
			return
		}
		msg, err := s.act(a)
		w.Header().Set("Content-Type", "application/json")
		if err != nil {
			w.WriteHeader(http.StatusConflict)
			json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
			return
		}
		json.NewEncoder(w).Encode(map[string]string{"message": msg})
	})
	// project files the board shows: thumbnails, videos (range requests work, so <video> can seek)
	mux.HandleFunc("/file/", func(w http.ResponseWriter, r *http.Request) {
		rel := strings.TrimPrefix(r.URL.Path, "/file/")
		p := s.safe(rel)
		if !boardFile(rel) || p == "" {
			http.NotFound(w, r)
			return
		}
		http.ServeFile(w, r, p)
	})
	mux.HandleFunc("/thumb/", s.serveThumb)
	return localOnly(s.appOnly(mux))
}

// boardFile is the allowlist of project files the board may show.
func boardFile(rel string) bool {
	return projectMedia(rel) || strings.HasPrefix(rel, reviewDir+"/") || strings.HasPrefix(rel, "work/scan/") || strings.HasPrefix(rel, cutsDir+"/") ||
		strings.HasPrefix(rel, "work/editor-export/") || strings.HasPrefix(rel, "work/cc-preview/") || strings.HasPrefix(rel, "work/meme-preview/") ||
		((strings.HasPrefix(rel, recordingsDir+"/") || strings.HasPrefix(rel, legacyVideos+"/")) && videoExtRe.MatchString(rel)) || // the clips player
		((strings.HasPrefix(rel, soundsDir+"/") || strings.HasPrefix(rel, trendingDir+"/") || strings.HasPrefix(rel, musicDir+"/")) && soundExtRe.MatchString(rel)) ||
		(strings.HasPrefix(rel, reactionDir+"/") && reactionExtRe.MatchString(rel)) ||
		(strings.HasPrefix(rel, leetDir+"/") && strings.Contains(rel, "/output/"))
}

func serve(root, addr string) error {
	root, _ = filepath.Abs(root)
	tok, err := loadToken()
	if err != nil {
		return fmt.Errorf("app token: %w", err)
	}
	s := &server{root: root, slots: make(chan struct{}, 3), thumbs: make(chan struct{}, 2), durs: map[string]float64{}, token: tok, stop: make(chan struct{})}
	fmt.Printf("storydesk server for %s on %s (Storydesk.app only)\n", root, addr)
	srv := &http.Server{Addr: addr, Handler: s.handler()}
	done := make(chan error, 1)
	go func() { done <- srv.ListenAndServe() }()
	ticker := time.NewTicker(4 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ticker.C:
			s.importSongs()
		case err := <-done:
			return err
		case <-s.stop:
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			return srv.Shutdown(ctx)
		}
	}
}

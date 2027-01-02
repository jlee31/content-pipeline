package main

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

// Script rules from AGENTS.md, checked without rendering.
const wordsPerSec = 4.6 // at 1.5x, measured (AGENTS.md)

// rate is words/sec at 1.5x for the female voice; scan() recalibrates it from this project's own renders.
var rate = wordsPerSec

const (
	ok = iota
	warn
	bad
)

type Check struct {
	Label string `json:"label"`
	Level int    `json:"level"`
}

type Row struct {
	Stem       string // story file stem
	Script     string // script file name, "" for a new story
	ID         string // review/<ID>.mp4
	Status     string // new | scripted | rendered | stale | posted
	Words      int
	Estimate   int     // seconds, from word count
	Rendered   float64 // seconds, from work/<id>/words.json; 0 if not rendered
	RenderedAt int64   // mtime of that words.json
	TTS        string  // tts: header; "" = kokoro
	Speed      float64 // narration speed-up (default 1.5)
	Slow       float64 // 1.08 for the male voice, else 1
	Lo, Hi     int     // target seconds
	Checks     []Check
	Hook       string
	Body       []string
}

func (r Row) Key() string {
	if r.Script != "" {
		return strings.TrimSuffix(r.Script, ".md")
	}
	return r.Stem
}

func (r Row) Worst() int {
	w := ok
	for _, c := range r.Checks {
		w = max(w, c.Level)
	}
	return w
}

func (r Row) Problems() []string {
	var out []string
	for _, c := range r.Checks {
		if c.Level != ok {
			out = append(out, c.Label)
		}
	}
	return out
}

var (
	fieldRe   = regexp.MustCompile(`^(\w+):\s*(.*?)\s*$`)
	commentRe = regexp.MustCompile(`\s+#.*$`)
	sepRe     = regexp.MustCompile(`(?m)^---\s*$`)
	paraRe    = regexp.MustCompile(`\n\s*\n`)
	slugRe    = regexp.MustCompile(`[^a-z0-9]+`)
	emojiRe   = regexp.MustCompile(`[\x{1F300}-\x{1FAFF}\x{2600}-\x{27BF}]`)
	// The poster's own age tag (first 300 chars) or a female partner; a "(26M)" later is usually someone else.
	maleRe     = regexp.MustCompile(`(?i)\bmy (wife|girlfriend|gf)\b|\bmy buddies\b`)
	posterMale = regexp.MustCompile(`\bI\s*\(?\d{2}\s*M\)?`)
	videoExtRe = regexp.MustCompile(`(?i)\.(mkv|mp4|mov)$`)
)

func slugify(s string) string {
	s = strings.Trim(slugRe.ReplaceAllString(strings.ToLower(s), "-"), "-")
	if len(s) > 40 {
		s = s[:40]
	}
	return strings.TrimRight(s, "-")
}

func words(s string) int { return len(strings.Fields(s)) }

func parseScript(text string) (map[string]string, []string) {
	parts := sepRe.Split(text, 2)
	fields := map[string]string{}
	for _, line := range strings.Split(parts[0], "\n") {
		if m := fieldRe.FindStringSubmatch(line); m != nil {
			v := m[2]
			if m[1] != "title" && m[1] != "hook" && m[1] != "id" { // free text keeps its '#', like Python's parse_header
				v = commentRe.ReplaceAllString(v, "")
			}
			fields[m[1]] = v
		}
	}
	var paras []string
	if len(parts) == 2 {
		for _, p := range paraRe.Split(parts[1], -1) {
			if p = strings.TrimSpace(p); p != "" {
				paras = append(paras, p)
			}
		}
	}
	return fields, paras
}

// checkScript fills a Row's numbers and checks from a script's text.
func checkScript(r *Row, text, story string, hasGTA bool) {
	f, paras := parseScript(text)
	r.Hook, r.Body = f["hook"], paras
	male := f["voice"] == "male" || strings.HasPrefix(f["voice"], "am_")
	speed, _ := strconv.ParseFloat(f["speed"], 64)
	if speed == 0 {
		speed = 1.5
	}
	r.Words = words(r.Hook)
	for _, p := range paras {
		r.Words += words(p)
	}
	r.Slow = 1.0
	if male {
		r.Slow = 1.08
	}
	r.Speed = speed
	r.Estimate = int(math.Round(float64(r.Words) / rate * r.Slow * 1.5 / speed))

	long := f["length"] != ""
	var partN, partOf int
	fmt.Sscanf(f["part"], "%d/%d", &partN, &partOf)
	cliff := partOf > 0 && partN < partOf
	r.Lo, r.Hi = 45, 70
	wlo, whi := 210, 320
	if male {
		whi = 300
	}
	if long {
		r.Lo, r.Hi, wlo, whi = 60, 180, 500, 550
		fmt.Sscanf(f["length"], "%d-%d", &r.Lo, &r.Hi)
	}

	add := func(pass bool, good, fail string, level int) {
		if pass {
			r.Checks = append(r.Checks, Check{good, ok})
		} else {
			r.Checks = append(r.Checks, Check{fail, level})
		}
	}
	add(r.Estimate >= r.Lo && r.Estimate <= r.Hi,
		fmt.Sprintf("~%ds estimated (target %d-%d)", r.Estimate, r.Lo, r.Hi),
		fmt.Sprintf("~%ds estimated, outside %d-%ds", r.Estimate, r.Lo, r.Hi), bad)
	add(r.Words >= wlo && r.Words <= whi, fmt.Sprintf("%d words", r.Words),
		fmt.Sprintf("%d words (aim %d-%d)", r.Words, wlo, whi), warn)
	hw := words(r.Hook)
	if r.Hook == "" {
		add(false, "", "no hook", bad)
	} else {
		add(hw <= 20, fmt.Sprintf("hook %d words", hw), fmt.Sprintf("hook is %d words (max ~20)", hw), warn)
	}
	body := len(paras) - 1
	if cliff {
		body = len(paras)
	}
	add(long || (body >= 6 && body <= 9), fmt.Sprintf("%d body paragraphs", body),
		fmt.Sprintf("%d body paragraphs (aim 6-9)", body), warn)
	last := ""
	if len(paras) > 0 {
		last = paras[len(paras)-1]
	}
	if cliff {
		add(!strings.HasSuffix(last, "?"), "part ends on a cliffhanger", "part 1 should end on a cliffhanger, not a question", warn)
	} else {
		add(strings.HasSuffix(last, "?"), "ends with a question", "no ending question", warn)
	}
	all := r.Hook + " " + strings.Join(paras, " ")
	add(!strings.ContainsAny(all, "()"), "no parentheses", "has parentheses", warn)
	add(!strings.ContainsAny(all, "*#_`"), "no markdown", "has markdown characters", warn)
	add(!emojiRe.MatchString(all), "no emojis", "has emojis", warn)
	add(!strings.ContainsAny(all, "\u2014\u2013"), "no em dashes", "has em/en dashes (reads as AI; use a period or comma)", warn)
	add(f["title"] != "", "title set", "missing title:", bad)
	add(f["source"] != "", "source set", "missing source:", warn)
	head := story
	if len(head) > 300 {
		head = head[:300]
	}
	if maleRe.MatchString(story) || posterMale.MatchString(head) {
		add(male, "male voice", "poster reads male, no voice: male", warn)
	}
	if hasGTA {
		add(f["bg"] == "gta6", "bg gta6", "GTA gameplay isn't the background yet (bg: gta6)", warn)
	}

	r.TTS = f["tts"]
	r.ID = f["id"]
	if r.ID == "" {
		r.ID = slugify(f["title"])
		if partOf > 0 {
			r.ID += fmt.Sprintf("-p%d", partN)
		}
	}
}

func names(dir string) []string {
	entries, _ := os.ReadDir(dir)
	var out []string
	for _, e := range entries {
		out = append(out, e.Name())
	}
	sort.Strings(out)
	return out
}

func mtime(path string) int64 {
	st, err := os.Stat(path)
	if err != nil {
		return 0
	}
	return st.ModTime().UnixNano()
}

func scan(root string) []Row {
	j := func(p ...string) string { return filepath.Join(append([]string{root}, p...)...) }
	scripts := names(j(scriptsDir))
	posted := map[string]bool{}
	if b, err := os.ReadFile(j("posted.txt")); err == nil {
		for _, id := range strings.Fields(string(b)) {
			posted[id] = true
		}
	}
	hasGTA := false
	for _, p := range loadProjects(root) {
		hasGTA = hasGTA || !p.Missing
	}
	for _, n := range names(j(recordingsDir)) {
		hasGTA = hasGTA || videoExtRe.MatchString(n)
	}

	// owner: each script belongs to exactly one story: the one its `source:` header names, else the longest
	// story stem it is named after (so story `foo` doesn't also claim `foo-bar`'s scripts)
	stems := map[string]bool{}
	for _, s := range names(j(storiesDir)) {
		if strings.HasSuffix(s, ".md") {
			stems[strings.TrimSuffix(s, ".md")] = true
		}
	}
	owner := map[string]string{}
	for _, f := range scripts {
		if !strings.HasSuffix(f, ".md") {
			continue
		}
		text, _ := os.ReadFile(j(scriptsDir, f))
		fields, _ := parseScript(string(text))
		if src := strings.TrimSuffix(filepath.Base(fields["source"]), ".md"); stems[src] {
			owner[f] = src
			continue
		}
		for stem := range stems {
			if (f == stem+".md" || strings.HasPrefix(f, stem+"-")) && len(stem) > len(owner[f]) {
				owner[f] = stem
			}
		}
	}

	build := func() []Row {
		var rows []Row
		for _, s := range names(j(storiesDir)) {
			if !strings.HasSuffix(s, ".md") {
				continue
			}
			stem := strings.TrimSuffix(s, ".md")
			story, _ := os.ReadFile(j(storiesDir, s))
			found := false
			for _, f := range scripts {
				if owner[f] != stem {
					continue
				}
				found = true
				r := Row{Stem: stem, Script: f}
				text, _ := os.ReadFile(j(scriptsDir, f))
				checkScript(&r, string(text), string(story), hasGTA)
				video := j(reviewDir, r.ID+".mp4")
				switch {
				case posted[r.ID]:
					r.Status = "posted"
				case mtime(video) == 0:
					r.Status = "scripted"
				case mtime(j(scriptsDir, f)) > mtime(video):
					r.Status = "stale"
				default:
					r.Status = "rendered"
				}
				var w struct{ Duration float64 }
				if b, err := os.ReadFile(j("work", r.ID, "words.json")); err == nil && json.Unmarshal(b, &w) == nil && r.Status != "scripted" {
					r.Rendered = w.Duration
					r.RenderedAt = mtime(j("work", r.ID, "words.json"))
					if w.Duration < float64(r.Lo) || w.Duration > float64(r.Hi) {
						r.Checks = append([]Check{{fmt.Sprintf("rendered %.1fs, outside %d-%ds", w.Duration, r.Lo, r.Hi), bad}}, r.Checks...)
					}
				}
				rows = append(rows, r)
			}
			if !found {
				rows = append(rows, Row{Stem: stem, Status: "new"})
			}
		}
		return rows
	}

	// Calibrate words/sec on the 5 most recent Kokoro renders (normalised to 1.5x, female voice): old
	// renders may predate config changes. Then re-check with the calibrated rate.
	rows := build()
	var done []Row
	for _, r := range rows {
		if r.Rendered > 0 && r.Words > 0 && r.TTS == "" {
			done = append(done, r)
		}
	}
	sort.Slice(done, func(a, b int) bool { return done[a].RenderedAt > done[b].RenderedAt })
	if len(done) >= 3 {
		var rates []float64
		for _, r := range done[:min(5, len(done))] {
			rates = append(rates, float64(r.Words)*r.Slow*1.5/r.Speed/r.Rendered)
		}
		sort.Float64s(rates)
		if med := rates[len(rates)/2]; math.Abs(med-rate) > 0.05 {
			rate = med
			rows = build()
		}
	}
	return rows
}

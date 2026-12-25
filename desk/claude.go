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
)

// Scripts are written by a headless agent (`claude -p` or `codex exec`, per storypipe/llm.py) run in the project, so it reads
// AGENTS.md's script rules and uses the person's existing login. It returns text only; this program writes the file.

const outputRules = `Output ONLY the finished script file, starting with "title:". No code fences, no commentary.
If AGENTS.md says this story must be skipped, output exactly "SKIP: <reason>" instead.
If it truly needs multiple parts, output exactly "SKIP: needs multi-part".`

// llmLaunch asks storypipe which LLM drafts run on (config.yaml agents.draft: claude, codex or openrouter) and
// returns the CLI to run, its extra args and the environment for it.
func llmLaunch(root string) (string, []string, []string, error) {
	out, err := exec.Command(filepath.Join(root, ".venv/bin/python"), "-m", "storypipe", "llm-env", "draft").Output()
	if err != nil {
		msg := err.Error()
		if ee, ok := err.(*exec.ExitError); ok && len(ee.Stderr) > 0 {
			msg = strings.TrimSpace(string(ee.Stderr))
		}
		return "", nil, nil, fmt.Errorf("llm-env: %s", msg)
	}
	var l struct {
		CLI   string            `json:"cli"`
		Args  []string          `json:"args"`
		Set   map[string]string `json:"set"`
		Unset []string          `json:"unset"`
	}
	if err := json.Unmarshal(out, &l); err != nil {
		return "", nil, nil, fmt.Errorf("llm-env: %v", err)
	}
	drop := map[string]bool{}
	for _, k := range l.Unset {
		drop[k] = true
	}
	for k := range l.Set {
		drop[k] = true
	}
	var env []string
	for _, kv := range os.Environ() {
		if k, _, _ := strings.Cut(kv, "="); !drop[k] {
			env = append(env, kv)
		}
	}
	for k, v := range l.Set {
		env = append(env, k+"="+v)
	}
	if l.CLI == "" {
		l.CLI = "claude"
	}
	return l.CLI, l.Args, env, nil
}

// runClaude runs one text-only agent call (no tools, no edits); the name is historical, it may be Codex.
func runClaude(ctx context.Context, root, prompt string) (string, error) {
	cli, extra, env, err := llmLaunch(root)
	if err != nil {
		return "", err
	}
	if m := os.Getenv("STORYDESK_MODEL"); m != "" && len(extra) == 0 {
		extra = []string{"--model", m}
	}
	var args []string
	if cli == "codex" { // the prompt is codex's positional arg, so it goes last
		args = append(append([]string{"exec", "--color", "never", "--sandbox", "read-only", "--ephemeral", "-C", root}, extra...), prompt)
	} else {
		args = append([]string{"-p", prompt, "--output-format", "text", "--tools", ""}, extra...)
	}
	cmd := exec.CommandContext(ctx, cli, args...)
	cmd.Dir = root
	cmd.Env = env
	var out, errb bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errb
	if err := cmd.Run(); err != nil {
		return "", fmt.Errorf("%s: %v %s", cli, err, strings.TrimSpace(errb.String()))
	}
	text := strings.TrimSpace(out.String())
	text = strings.TrimPrefix(strings.TrimPrefix(text, "```markdown"), "```")
	return strings.TrimSpace(strings.TrimSuffix(text, "```")), nil
}

// draft asks for a script, then re-asks up to twice while the word-count estimate is out of range.
// It returns the file it wrote, or a skip reason.
func draft(ctx context.Context, root, stem, script, prompt string, log func(string)) (file, skip string, err error) {
	story, err := os.ReadFile(filepath.Join(root, storiesDir, stem+".md"))
	if err != nil {
		return "", "", err
	}
	if script == "" {
		script = stem + ".md"
	}
	for attempt := 1; attempt <= 3; attempt++ {
		text, err := runClaude(ctx, root, prompt)
		if err != nil {
			return "", "", err
		}
		if strings.HasPrefix(text, "SKIP:") {
			return "", strings.TrimSpace(strings.TrimPrefix(text, "SKIP:")), nil
		}
		if !strings.HasPrefix(text, "title:") {
			return "", "", fmt.Errorf("the agent didn't return a script: %.80q", text)
		}
		r := Row{Stem: stem}
		checkScript(&r, text, string(story), false)
		log(fmt.Sprintf("%s: draft %d, %d words, ~%ds", stem, attempt, r.Words, r.Estimate))
		if (r.Estimate >= r.Lo && r.Estimate <= r.Hi) || attempt == 3 {
			return script, "", os.WriteFile(filepath.Join(root, scriptsDir, script), []byte(text+"\n"), 0o644)
		}
		dir := "shorter: cut filler"
		if r.Estimate < r.Lo {
			dir = "longer: restore story detail you cut (never invent events)"
		}
		prompt = fmt.Sprintf("This storypipe script is %d words, about %ds; it must be %d-%ds. Rewrite it %s. Keep the rules in AGENTS.md.\n\n%s\n\nScript:\n%s",
			r.Words, r.Estimate, r.Lo, r.Hi, dir, outputRules, text)
	}
	return "", "", nil
}

func newPrompt(root, stem string) string {
	story, _ := os.ReadFile(filepath.Join(root, storiesDir, stem+".md"))
	return fmt.Sprintf("Write the storypipe script for "+storiesDir+"/%s.md, following AGENTS.md's \"Writing the script\" and \"Script file format\" rules exactly (source: "+storiesDir+"/%s.md).\n\n%s\n\nStory:\n%s",
		stem, stem, outputRules, story)
}

func revisePrompt(root string, r Row, instruction string) string {
	script, _ := os.ReadFile(filepath.Join(root, scriptsDir, r.Script))
	story, _ := os.ReadFile(filepath.Join(root, storiesDir, r.Stem+".md"))
	return fmt.Sprintf("Revise this storypipe script per AGENTS.md's rules. %s\nKeep every header field unless the change needs it.\n\n%s\n\nOriginal story:\n%s\n\nCurrent script:\n%s",
		instruction, outputRules, story, script)
}

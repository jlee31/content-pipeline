package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// Exercise the real embedded board and authenticated routes without connecting to the user's server.
func TestStudioBoardToEdit(t *testing.T) {
	if err := exec.Command("node", "-e", "require.resolve('jsdom')").Run(); err != nil {
		t.Skip("requires jsdom for the embedded board")
	}
	s := studioFixture(t)
	h := asApp(s.handler())
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "node", "testdata/studio-flow.js")
	var errs bytes.Buffer
	cmd.Stderr = &errs
	in, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	defer in.Close()
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	scan := bufio.NewScanner(out)
	write := json.NewEncoder(in)
	var video string
	for scan.Scan() {
		var call struct{ Path, Body string }
		if err := json.Unmarshal(scan.Bytes(), &call); err != nil {
			t.Fatal(err)
		}
		method := "GET"
		if call.Body != "" {
			method = "POST"
		}
		req := httptest.NewRequest(method, "http://127.0.0.1:7790"+call.Path, strings.NewReader(call.Body))
		req.Header.Set("Content-Type", "application/json")
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, req)
		body := rec.Body.String()
		if strings.HasPrefix(call.Path, "/file/work/meme-preview/studio-") {
			video = filepath.Join(s.root, strings.TrimPrefix(call.Path, "/file/"))
			if rec.Body.Len() < 500 || !strings.HasPrefix(rec.Header().Get("Content-Type"), "video/mp4") {
				t.Errorf("missing preview: %s", call.Path)
			}
			body = ""
		}
		if err := write.Encode(map[string]any{"code": rec.Code, "body": body}); err != nil {
			t.Fatal(err)
		}
	}
	if err := scan.Err(); err != nil {
		t.Fatal(err)
	}
	if err := cmd.Wait(); err != nil {
		t.Fatalf("%s: %v", errs.String(), err)
	}
	if video == "" || s.duration(video) < 1.9 || s.duration(video) > 2.1 {
		t.Fatalf("short or missing preview %q", video)
	}
	ms := scanMemes(s.root)
	if len(ms) != 1 || ms[0].ID != "studio-x-board-flow" || ms[0].Seconds != 2 {
		t.Fatalf("unexpected saved edits: %+v", ms)
	}
}

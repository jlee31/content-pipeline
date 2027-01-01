package main

import (
	"os"
	"strings"
	"testing"
)

// WKWebView silently cancels window.confirm without a UI delegate callback.
func TestMacAppSupportsPostConfirmation(t *testing.T) {
	for file, required := range map[string][]string{
		"ui/app.js":                {"if (!window.confirm(`Forget the", "meme-unpost"},
		"macos/StorydeskApp.swift": {"web.uiDelegate = self", "runJavaScriptConfirmPanelWithMessage", "completionHandler(response == .alertSecondButtonReturn)"},
	} {
		data, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		for _, part := range required {
			if !strings.Contains(string(data), part) {
				t.Errorf("%s missing %q", file, part)
			}
		}
	}
}

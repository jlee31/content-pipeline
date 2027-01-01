package main

import (
	"os"
	"strings"
	"testing"
)

// WKWebView silently cancels window.confirm without a UI delegate callback.
func TestMacAppSupportsPostConfirmation(t *testing.T) {
	data, err := os.ReadFile("macos/StorydeskApp.swift")
	if err != nil {
		t.Fatal(err)
	}
	for _, part := range []string{"web.uiDelegate = self", "runJavaScriptConfirmPanelWithMessage", "completionHandler(response == .alertSecondButtonReturn)"} {
		if !strings.Contains(string(data), part) {
			t.Errorf("StorydeskApp.swift missing %q", part)
		}
	}
}

import AppKit
import WebKit

// Storydesk.app: a frameless window around `storydesk serve` (desk/server.go), the way Driver.app wraps its
// board. The web page draws the whole top bar; this shell only
//   1. starts the bundled `storydesk serve` if nothing answers on the port (it keeps running after the app
//      quits, so long jobs like a LeetCode render survive closing the window),
//   2. drags/zooms the window from the page's chrome bar, except over the buttons the page reports,
//   3. gives the page an Edit menu (copy/paste in text boxes), reload and page zoom,
//   4. holds the server's secret token (~/Library/Application Support/Storydesk/token), so only this app can
//      use the board: a browser pointed at the port is refused.

let port = 7790
let base = URL(string: "http://127.0.0.1:\(port)/")!
let tokenURL = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    .appendingPathComponent("Storydesk/token")

/// The server's app token, written by `storydesk serve` on first start.
func appToken() -> String {
    (try? String(contentsOf: tokenURL, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
}

/// A request to the server carrying the app token.
func appRequest(_ path: String, timeout: TimeInterval) -> URLRequest {
    var req = URLRequest(url: base.appendingPathComponent(path))
    req.cachePolicy = .reloadIgnoringLocalCacheData
    req.timeoutInterval = timeout
    req.setValue(appToken(), forHTTPHeaderField: "X-Storydesk-Token")
    return req
}

// A previous build can outlive its window. Only the server can atomically
// decide whether it is safe to restart, even after a board poll reports idle.
enum ServerUpdate {
    private struct Board: Decodable {
        struct Job: Decodable { let running: Bool }
        let root: String
        let version: String
        let jobs: [Job]?
    }

    static func shouldRequestRestart(data: Data?, installed: String?, root: String?) -> Bool {
        guard let data, let installed, !installed.isEmpty, let root, !root.isEmpty,
              let board = try? JSONDecoder().decode(Board.self, from: data),
              !board.version.isEmpty, board.version != "dev", board.version != installed,
              board.root == root else { return false }
        return !(board.jobs ?? []).contains { $0.running }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKUIDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var barHeight: CGFloat = 40
    var holes: [(CGFloat, CGFloat)] = []
    var server: Process?

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "shell")
        cfg.preferences.isElementFullscreenEnabled = true
        cfg.mediaTypesRequiringUserActionForPlayback = []
        web = WKWebView(frame: .zero, configuration: cfg)
        web.uiDelegate = self
        web.navigationDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        web.pageZoom = UserDefaults.standard.object(forKey: "pageZoom") as? Double ?? 1.0

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1440, height: 900),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.title = "Storydesk"
        window.backgroundColor = NSColor(red: 0.04, green: 0.04, blue: 0.06, alpha: 1)
        window.minSize = NSSize(width: 760, height: 480)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("StorydeskMain")
        window.makeKeyAndOrderFront(nil)

        NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown) { [weak self] e in
            guard let self, e.window === self.window, let view = self.window.contentView else { return e }
            let p = e.locationInWindow
            let fromTop = view.bounds.height - p.y
            let x = p.x / self.web.pageZoom
            guard fromTop >= 0, fromTop < self.barHeight * self.web.pageZoom, p.x > 84,
                  !self.holes.contains(where: { x >= $0.0 - 2 && x <= $0.1 + 2 }) else { return e }
            if e.clickCount == 2 { self.window.zoom(nil) } else { self.window.performDrag(with: e) }
            return nil
        }
        connect(started: false, tries: 0)
        // An install can stop the idle server while the window stays open.
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in self?.keepServerUp() }
    }

    var checking = false
    var connecting = false
    func keepServerUp() {
        guard !checking, !connecting else { return }
        checking = true
        let req = appRequest("api/board", timeout: 2)
        URLSession.shared.dataTask(with: req) { _, resp, err in
            DispatchQueue.main.async {
                self.checking = false
                // only a refused connection means "no server"; a slow board scan isn't a dead server
                if resp == nil, (err as? URLError)?.code == .cannotConnectToHost, self.server?.isRunning != true {
                    self.startServer()
                }
            }
        }.resume()
    }

    // Load the board, starting the bundled server first if it isn't answering.
    func connect(started: Bool, tries: Int, checkBuild: Bool = true) {
        connecting = true
        let req = appRequest("api/board", timeout: 2)
        URLSession.shared.dataTask(with: req) { data, resp, error in
            DispatchQueue.main.async {
                if (resp as? HTTPURLResponse)?.statusCode == 200 {
                    let installed = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
                    let root = Bundle.main.object(forInfoDictionaryKey: "StorydeskProjectRoot") as? String
                    if checkBuild && ServerUpdate.shouldRequestRestart(data: data, installed: installed, root: root) {
                        self.requestUpdate()
                    } else {
                        self.openBoard()
                    }
                } else if tries > 40 {
                    self.connecting = false
                    self.web.loadHTMLString("""
                        <body style="background:#0a0a0f;color:#e6e6ee;font:13px Menlo;padding:80px">
                        storydesk server didn't start on :\(port).<br>See ~/Library/Logs/storydesk.log</body>
                        """, baseURL: nil)
                } else {
                    let start = !started && (error as? URLError)?.code == .cannotConnectToHost
                    if start { self.startServer() }
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                        self.connect(started: started || start, tries: tries + 1, checkBuild: checkBuild)
                    }
                }
            }
        }.resume()
    }

    func requestUpdate() {
        var req = appRequest("api/stop-if-idle", timeout: 2)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = Data("{}".utf8)
        URLSession.shared.dataTask(with: req) { _, response, _ in
            DispatchQueue.main.async {
                if (response as? HTTPURLResponse)?.statusCode == 204 {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                        self.connect(started: false, tries: 0, checkBuild: false)
                    }
                } else {
                    // A job may have started, or the older server may not support idle shutdown.
                    self.openBoard()
                }
            }
        }.resume()
    }

    // Hand the page the token (cookie for page + API, a global for media URLs), then load it.
    func openBoard() {
        connecting = false
        let token = appToken()
        let ucc = web.configuration.userContentController
        ucc.removeAllUserScripts()
        ucc.addUserScript(WKUserScript(source: "window.STORYDESK_TOKEN = \"\(token)\";",
                                       injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let cookie = HTTPCookie(properties: [.domain: "127.0.0.1", .path: "/", .name: "storydesk", .value: token])!
        web.configuration.websiteDataStore.httpCookieStore.setCookie(cookie) {
            self.web.load(URLRequest(url: base, cachePolicy: .reloadIgnoringLocalCacheData))
        }
    }

    func startServer() {
        guard let bin = Bundle.main.url(forResource: "storydesk", withExtension: nil) else { return }
        let logURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/storydesk.log")
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        let log = try? FileHandle(forWritingTo: logURL)
        log?.seekToEndOfFile()
        let p = Process()
        p.executableURL = bin
        p.arguments = ["-addr", "127.0.0.1:\(port)", "serve"]
        var env = ProcessInfo.processInfo.environment
        // apps don't get the login shell's PATH; storypipe needs ffmpeg, claude, codex, uv…
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        env["PATH"] = ["\(home)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "\(home)/go/bin",
                       "/usr/bin", "/bin", "/usr/sbin", "/sbin", env["PATH"] ?? ""].joined(separator: ":")
        p.environment = env
        p.standardOutput = log
        p.standardError = log
        try? p.run()
        server = p
    }

    func userContentController(_ c: WKUserContentController, didReceive msg: WKScriptMessage) {
        guard let s = msg.body as? String, let d = s.data(using: .utf8),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return }
        if let h = j["h"] as? Double { barHeight = h }
        if let hs = j["holes"] as? [[Double]] { holes = hs.compactMap { $0.count == 2 ? (CGFloat($0[0]), CGFloat($0[1])) : nil } }
    }

    // Without this callback WKWebView silently answers false to window.confirm.
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Confirm action"
        alert.informativeText = message
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Continue")
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertSecondButtonReturn)
        }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.urls : nil)
        }
    }

    // window.open / target=_blank → default browser
    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures f: WKWindowFeatures) -> WKWebView? {
        if let u = a.request.url { NSWorkspace.shared.open(u) }
        return nil
    }

    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = a.request.url, a.targetFrame?.isMainFrame == true, u.host != nil, u.host != "127.0.0.1" {
            NSWorkspace.shared.open(u)
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }

    @objc func reload(_ s: Any?) {
        if !connecting { connect(started: false, tries: 0) }
    }
    @objc func zoomIn(_ s: Any?) { setZoom(min(web.pageZoom + 0.1, 2.0)) }
    @objc func zoomOut(_ s: Any?) { setZoom(max(web.pageZoom - 0.1, 0.7)) }
    @objc func zoomReset(_ s: Any?) { setZoom(1.0) }
    func setZoom(_ z: Double) {
        web.pageZoom = z
        UserDefaults.standard.set(z, forKey: "pageZoom")
    }

    func buildMenu() {
        let main = NSMenu()
        func menu(_ title: String, _ items: [NSMenuItem]) {
            let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            let m = NSMenu(title: title)
            items.forEach(m.addItem)
            item.submenu = m
            main.addItem(item)
        }
        func it(_ t: String, _ a: Selector?, _ k: String, _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = NSMenuItem(title: t, action: a, keyEquivalent: k)
            i.keyEquivalentModifierMask = mods
            return i
        }
        menu("Storydesk", [it("Hide Storydesk", #selector(NSApplication.hide(_:)), "h"), .separator(),
                           it("Quit Storydesk", #selector(NSApplication.terminate(_:)), "q")])
        menu("Edit", [it("Undo", Selector(("undo:")), "z"), it("Redo", Selector(("redo:")), "z", [.command, .shift]), .separator(),
                      it("Cut", #selector(NSText.cut(_:)), "x"), it("Copy", #selector(NSText.copy(_:)), "c"),
                      it("Paste", #selector(NSText.paste(_:)), "v"), it("Select All", #selector(NSText.selectAll(_:)), "a")])
        menu("View", [it("Reload", #selector(reload(_:)), "r"), .separator(),
                      it("Zoom In", #selector(zoomIn(_:)), "="), it("Zoom Out", #selector(zoomOut(_:)), "-"),
                      it("Actual Size", #selector(zoomReset(_:)), "0"), .separator(),
                      it("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control])])
        menu("Window", [it("Minimize", #selector(NSWindow.miniaturize(_:)), "m"), it("Close", #selector(NSWindow.performClose(_:)), "w")])
        NSApp.mainMenu = main
    }
}

#if !STORYDESK_TESTING
@main
struct Main {
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        app.activate(ignoringOtherApps: true)
        app.run()
    }
}
#endif

import AppKit
import Foundation
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var statusOverlay: NSTextField!
    private var serverProcess: Process?
    private var startedServerOurselves = false
    private let port = 8000

    private lazy var projectRoot: URL = {
        if let configured = Bundle.main.infoDictionary?["ProjectRoot"] as? String,
           !configured.isEmpty,
           FileManager.default.fileExists(atPath: configured) {
            return URL(fileURLWithPath: configured)
        }
        return Bundle.main.bundleURL.deletingLastPathComponent()
    }()

    private var serverBaseURL: URL {
        URL(string: "http://127.0.0.1:\(port)")!
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.appearance = NSAppearance(named: .darkAqua)
        setupMainMenu()
        setupWindow()
        startOrAttachServer()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopServerIfOwned()
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        // App Menu
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About TeleFlix", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit TeleFlix", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenuItem.submenu = appMenu

        // Edit Menu (enables Cmd+C / Cmd+V / Cmd+A inside web inputs)
        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu

        // View Menu
        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "View")
        viewMenu.addItem(withTitle: "Reload", action: #selector(reloadPage), keyEquivalent: "r")
        viewMenu.addItem(withTitle: "Open in Default Browser", action: #selector(openInBrowser), keyEquivalent: "b")
        viewMenu.addItem(withTitle: "Show Mobile LAN URL", action: #selector(showLanURL), keyEquivalent: "l")
        viewMenuItem.submenu = viewMenu

        // Window Menu
        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowMenuItem.submenu = windowMenu
        NSApp.windowsMenu = windowMenu

        NSApp.mainMenu = mainMenu
    }

    private func setupWindow() {
        let contentRect = NSRect(x: 0, y: 0, width: 1280, height: 820)
        window = NSWindow(
            contentRect: contentRect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "TeleFlix"
        window.backgroundColor = NSColor(red: 0.043, green: 0.043, blue: 0.059, alpha: 1.0)
        window.titlebarAppearsTransparent = true
        window.minSize = NSSize(width: 460, height: 560)
        window.collectionBehavior = [.fullScreenPrimary]
        window.delegate = self
        window.center()
        window.setFrameAutosaveName("TeleFlixMainWindow")

        let config = WKWebViewConfiguration()
        config.allowsAirPlayForMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        config.preferences.isElementFullscreenEnabled = true
        config.userContentController.add(self, name: "teleFlix")

        webView = WKWebView(frame: contentRect, configuration: config)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.autoresizingMask = [.width, .height]
        webView.setValue(false, forKey: "drawsBackground")

        let container = NSView(frame: contentRect)
        container.autoresizingMask = [.width, .height]
        container.addSubview(webView)

        statusOverlay = NSTextField(labelWithString: "Starting TeleFlix server…")
        statusOverlay.textColor = .secondaryLabelColor
        statusOverlay.font = .systemFont(ofSize: 15, weight: .medium)
        statusOverlay.alignment = .center
        statusOverlay.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(statusOverlay)
        NSLayoutConstraint.activate([
            statusOverlay.centerXAnchor.constraint(equalTo: container.centerXAnchor),
            statusOverlay.centerYAnchor.constraint(equalTo: container.centerYAnchor),
        ])

        window.contentView = container
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func startOrAttachServer() {
        checkHealth { [weak self] healthy in
            guard let self else { return }
            if healthy {
                DispatchQueue.main.async {
                    self.loadApp()
                }
                return
            }
            self.launchUvicorn()
        }
    }

    private func launchUvicorn() {
        let uvicornURL = projectRoot.appendingPathComponent(".venv/bin/uvicorn")
        guard FileManager.default.isExecutableFile(atPath: uvicornURL.path) else {
            showFatalError(
                title: "Virtual Environment Not Found",
                message: "Could not find \(uvicornURL.path). Make sure the project .venv is installed."
            )
            return
        }

        let dataDir = projectRoot.appendingPathComponent("data")
        try? FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true)
        let logURL = dataDir.appendingPathComponent("server.log")
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        let logHandle = try? FileHandle(forWritingTo: logURL)
        logHandle?.truncateFile(atOffset: 0)

        let proc = Process()
        proc.executableURL = uvicornURL
        proc.currentDirectoryURL = projectRoot
        proc.arguments = ["app.main:app", "--host", "0.0.0.0", "--port", "\(port)"]
        proc.standardOutput = logHandle
        proc.standardError = logHandle

        proc.terminationHandler = { [weak self] terminated in
            DispatchQueue.main.async {
                guard let self else { return }
                if self.startedServerOurselves && terminated.terminationReason == .uncaughtSignal {
                    return
                }
            }
        }

        do {
            try proc.run()
            self.serverProcess = proc
            self.startedServerOurselves = true
            self.pollUntilReady(attemptsRemaining: 100)
        } catch {
            showFatalError(
                title: "Failed to Start Server",
                message: error.localizedDescription
            )
        }
    }

    private func pollUntilReady(attemptsRemaining: Int) {
        if let proc = serverProcess, !proc.isRunning {
            let logPath = projectRoot.appendingPathComponent("data/server.log").path
            let logText = (try? String(contentsOfFile: logPath, encoding: .utf8)) ?? ""
            let tail = logText.split(separator: "\n").suffix(12).joined(separator: "\n")
            showFatalError(
                title: "Server Exited Unexpectedly",
                message: tail.isEmpty ? "Check \(logPath) for details." : tail
            )
            return
        }

        checkHealth { [weak self] healthy in
            guard let self else { return }
            if healthy {
                DispatchQueue.main.async {
                    self.loadApp()
                }
                return
            }
            if attemptsRemaining <= 0 {
                DispatchQueue.main.async {
                    self.showFatalError(
                        title: "Server Startup Timed Out",
                        message: "Uvicorn did not respond on port \(self.port)."
                    )
                }
                return
            }
            DispatchQueue.global().asyncAfter(deadline: .now() + 0.15) {
                self.pollUntilReady(attemptsRemaining: attemptsRemaining - 1)
            }
        }
    }

    private func checkHealth(completion: @escaping (Bool) -> Void) {
        let url = serverBaseURL.appendingPathComponent("api/health")
        var req = URLRequest(url: url)
        req.timeoutInterval = 1.0
        URLSession.shared.dataTask(with: req) { _, response, error in
            if error != nil {
                completion(false)
                return
            }
            if let http = response as? HTTPURLResponse, http.statusCode == 200 {
                completion(true)
            } else {
                completion(false)
            }
        }.resume()
    }

    private func loadApp() {
        statusOverlay.isHidden = true
        webView.load(URLRequest(url: serverBaseURL))
    }

    private func stopServerIfOwned() {
        guard startedServerOurselves, let proc = serverProcess, proc.isRunning else {
            return
        }
        proc.terminate()
        let deadline = Date().addingTimeInterval(2.0)
        while proc.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.05)
        }
        if proc.isRunning {
            kill(proc.processIdentifier, SIGKILL)
        }
        serverProcess = nil
        startedServerOurselves = false
    }

    private func showFatalError(title: String, message: String) {
        DispatchQueue.main.async {
            self.statusOverlay.stringValue = title
            let alert = NSAlert()
            alert.alertStyle = .critical
            alert.messageText = title
            alert.informativeText = message
            alert.addButton(withTitle: "Quit")
            alert.runModal()
            NSApp.terminate(nil)
        }
    }

    @objc private func reloadPage() {
        webView.reload()
    }

    @objc private func openInBrowser() {
        NSWorkspace.shared.open(serverBaseURL)
    }

    @objc private func showLanURL() {
        let ip = localIPAddress() ?? "localhost"
        let mobileURL = "http://\(ip):\(port)"
        let alert = NSAlert()
        alert.messageText = "Mobile / LAN Access URL"
        alert.informativeText = "Open this URL on your iPhone/Android (on the same Wi-Fi):\n\n\(mobileURL)"
        alert.addButton(withTitle: "Copy URL")
        alert.addButton(withTitle: "OK")
        if alert.runModal() == .alertFirstButtonReturn {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(mobileURL, forType: .string)
        }
    }

    private func localIPAddress() -> String? {
        var address: String?
        var ifaddr: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&ifaddr) == 0, let firstAddr = ifaddr else { return nil }
        defer { freeifaddrs(ifaddr) }

        for ptr in sequence(first: firstAddr, next: { $0.pointee.ifa_next }) {
            let interface = ptr.pointee
            let addrFamily = interface.ifa_addr.pointee.sa_family
            if addrFamily == UInt8(AF_INET) {
                let name = String(cString: interface.ifa_name)
                if name == "en0" || name == "en1" {
                    var hostname = [CChar](repeating: 0, count: Int(NI_MAXHOST))
                    getnameinfo(
                        interface.ifa_addr,
                        socklen_t(interface.ifa_addr.pointee.sa_len),
                        &hostname,
                        socklen_t(hostname.count),
                        nil,
                        socklen_t(0),
                        NI_NUMERICHOST
                    )
                    address = String(cString: hostname)
                    break
                }
            }
        }
        return address
    }

    // MARK: - Fullscreen Bridge

    func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage
    ) {
        guard let body = message.body as? [String: Any],
              let action = body["action"] as? String else { return }
        if action == "toggleFullscreen" {
            window.toggleFullScreen(nil)
        } else if action == "exitFullscreen", window.styleMask.contains(.fullScreen) {
            window.toggleFullScreen(nil)
        }
    }

    func windowDidEnterFullScreen(_ notification: Notification) {
        webView.evaluateJavaScript("window.__onNativeFullscreenChange?.(true)", completionHandler: nil)
    }

    func windowDidExitFullScreen(_ notification: Notification) {
        webView.evaluateJavaScript("window.__onNativeFullscreenChange?.(false)", completionHandler: nil)
    }

    // MARK: - WKNavigationDelegate & WKUIDelegate

    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = navigationAction.request.url {
            NSWorkspace.shared.open(url)
        }
        return nil
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "about" {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "data" {
            // Handle .m3u download links gracefully
            let savePanel = NSSavePanel()
            savePanel.nameFieldStringValue = "stream.m3u"
            if savePanel.runModal() == .OK, let dest = savePanel.url,
               let raw = url.absoluteString.components(separatedBy: ",").last?.removingPercentEncoding {
                try? raw.write(to: dest, atomically: true, encoding: .utf8)
            }
            decisionHandler(.cancel)
            return
        }
        if let host = url.host, host == "127.0.0.1" || host == "localhost" {
            decisionHandler(.allow)
            return
        }
        NSWorkspace.shared.open(url)
        decisionHandler(.cancel)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.runModal()
        completionHandler()
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()

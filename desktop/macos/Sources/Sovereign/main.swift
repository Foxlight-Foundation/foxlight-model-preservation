import AppKit
import ServiceManagement
import SwiftUI
import WebKit

/// Native lifecycle and file dialogs around the shared, independent Library.
@main
struct SovereignApplication: App {
    @NSApplicationDelegateAdaptor(ApplicationDelegate.self) var application
    var body: some Scene {
        WindowGroup("Sovereign") {
            LibraryWindow(owner: application.owner, onWindow: application.registerMainWindow)
                .frame(minWidth: 720, minHeight: 520)
        }
        .defaultSize(width: 1180, height: 820)
    }
}

@MainActor
final class ApplicationDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let owner = LocalProcess()
    private var statusItem: NSStatusItem?
    private weak var mainWindow: NSWindow?
    private var startHidden = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        startHidden = launchedInBackground()
        owner.onUnexpectedStop = { [weak self] in
            self?.showMainWindow()
        }
        owner.start()
        installMenuBarItem()
    }

    private func launchedInBackground() -> Bool {
        if CommandLine.arguments.contains("--background") {
            return true
        }
        guard let event = NSAppleEventManager.shared().currentAppleEvent,
              event.eventID == AEEventID(kAEOpenApplication),
              let prop = event.paramDescriptor(forKeyword: AEKeyword(keyAEPropData)) else {
            return false
        }
        return prop.enumCodeValue == DescType(keyAELaunchedAsLogInItem)
    }

    func registerMainWindow(_ window: NSWindow) {
        guard mainWindow !== window else { return }
        mainWindow = window
        window.isReleasedWhenClosed = false
        window.delegate = self
        if startHidden {
            startHidden = false
            // Launched quietly at sign-in: stay in the menu bar until opened.
            window.orderOut(nil)
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if owner.quitting || owner.error != nil {
            return true
        }
        // Hide rather than destroy the SwiftUI window so Open Sovereign and
        // the Dock icon always restore the live Library without reloading.
        sender.orderOut(nil)
        return false
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // Closing the window keeps sharing and active jobs running quietly from the menu bar.
        false
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { showMainWindow() }
        return true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard owner.process?.isRunning == true else { return .terminateNow }
        owner.quitting = true
        owner.process?.terminate()
        return .terminateLater
    }

    private func installMenuBarItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = item.button {
            if let icon = NSImage(systemSymbolName: "shippingbox.fill", accessibilityDescription: "Sovereign") {
                icon.isTemplate = true
                button.image = icon
            } else {
                button.title = "Sovereign"
            }
            button.toolTip = "Sovereign · Model Library"
        }
        let menu = NSMenu()
        let openItem = NSMenuItem(title: "Open Sovereign", action: #selector(showMainWindow), keyEquivalent: "o")
        openItem.target = self
        menu.addItem(openItem)
        let note = NSMenuItem(title: "Closing the window keeps sharing running", action: nil, keyEquivalent: "")
        note.isEnabled = false
        menu.addItem(note)
        menu.addItem(.separator())
        let quitItem = NSMenuItem(title: "Quit Sovereign", action: #selector(quitSovereign), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)
        item.menu = menu
        statusItem = item
    }

    @objc private func showMainWindow() {
        NSApp.activate(ignoringOtherApps: true)
        if let window = mainWindow ?? NSApp.windows.first(where: { $0.canBecomeMain }) {
            window.deminiaturize(nil)
            window.makeKeyAndOrderFront(nil)
        }
    }

    @objc private func quitSovereign() {
        NSApp.terminate(nil)
    }
}

@MainActor
final class LocalProcess: ObservableObject {
    @Published var url: URL?
    @Published var error: String?
    var process: Process?
    var quitting = false
    var onUnexpectedStop: (() -> Void)?

    func start() {
        guard process == nil, let resources = Bundle.main.resourceURL else { return }
        let python = resources.appendingPathComponent("python/bin/python3")
        let site = resources.appendingPathComponent("site-packages")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            error = "The bundled runtime is missing. Reinstall Sovereign."
            return
        }
        let child = Process()
        child.executableURL = python
        // Isolated Python ignores PYTHONPATH, user packages and the working folder.
        // A sealed app must never receive runtime bytecode cache writes.
        child.arguments = ["-I", "-B", "-c", "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('foxlight_preservation_library.desktop',run_name='__main__')", site.path, "--no-browser"]
        if let index = CommandLine.arguments.firstIndex(of: "--data-directory"), index + 1 < CommandLine.arguments.count {
            let path = CommandLine.arguments[index + 1]
            if path.hasPrefix("/") { child.arguments?.append(contentsOf: ["--home", path]) }
        }
        child.environment = ["HOME": NSHomeDirectory(), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"]
        child.currentDirectoryURL = resources
        let output = Pipe()
        child.standardOutput = output
        child.standardError = FileHandle.nullDevice
        child.standardInput = FileHandle.nullDevice
        // Only a bounded startup line is read; the private ticket is never logged.
        let startup = StartupLine()
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            guard let line = startup.append(handle.availableData), line.hasPrefix("Sovereign: ") else { return }
            let address = line.dropFirst("Sovereign: ".count).trimmingCharacters(in: .whitespacesAndNewlines)
            guard let url = URL(string: address), url.scheme == "http", url.host == "127.0.0.1", url.port != nil, url.absoluteString.range(of: #"^http://127\.0\.0\.1:[0-9]+/s/[0-9a-f]{64}/$"#, options: .regularExpression) != nil else { return }
            handle.readabilityHandler = nil
            DispatchQueue.main.async { self?.url = url }
        }
        child.terminationHandler = { [weak self] _ in
            output.fileHandleForReading.readabilityHandler = nil
            DispatchQueue.main.async {
                if self?.quitting == true { NSApp.reply(toApplicationShouldTerminate: true) }
                else {
                    self?.error = "Sovereign stopped. Your saved copies are kept. Reopen the application to continue. Another running copy may already own this storage."
                    self?.onUnexpectedStop?()
                }
            }
        }
        process = child
        do { try child.run() }
        catch { self.error = "Sovereign could not start its bundled runtime. Reinstall the application." }
    }
}

struct LibraryWindow: View {
    @ObservedObject var owner: LocalProcess
    let onWindow: (NSWindow) -> Void
    var body: some View {
        Group {
            if let error = owner.error {
                VStack(spacing: 16) { Image(systemName: "externaldrive.badge.exclamationmark").font(.largeTitle); Text(error).multilineTextAlignment(.center).frame(maxWidth: 460) }.padding(40)
            } else if let url = owner.url { LibraryWebView(url: url) }
            else { VStack(spacing: 16) { ProgressView(); Text("Opening your Library…") }.padding(40) }
        }
        .background(WindowAccessor(onWindow: onWindow))
    }
}

private struct WindowAccessor: NSViewRepresentable {
    let onWindow: (NSWindow) -> Void
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async { [weak view] in
            if let window = view?.window { onWindow(window) }
        }
        return view
    }
    func updateNSView(_ view: NSView, context: Context) {
        DispatchQueue.main.async { [weak view] in
            if let window = view?.window { onWindow(window) }
        }
    }
}

struct LibraryWebView: NSViewRepresentable {
    let url: URL
    func makeCoordinator() -> Navigation { Navigation(base: url) }
    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "chooseBackupFolder")
        configuration.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "chooseLibraryFolder")
        configuration.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "startAtSignIn")
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.load(URLRequest(url: url))
        return view
    }
    func updateNSView(_ view: WKWebView, context: Context) {}

    final class Navigation: NSObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandlerWithReply {
        let base: URL
        init(base: URL) { self.base = base }
        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage, replyHandler: @escaping (Any?, String?) -> Void) {
            guard message.frameInfo.isMainFrame,
                  let url = message.frameInfo.request.url, permitted(url),
                  let body = message.body as? [String: Any] else {
                replyHandler(nil, "Native actions are available only from Sovereign."); return
            }
            if message.name == "startAtSignIn" {
                handleStartAtSignIn(body: body, replyHandler: replyHandler)
                return
            }
            let library = message.name == "chooseLibraryFolder"
            guard (message.name == "chooseBackupFolder" || library), body.isEmpty else {
                replyHandler(nil, "Folder selection is available only from Sovereign."); return
            }
            let panel = NSOpenPanel()
            panel.canChooseFiles = false; panel.canChooseDirectories = true
            panel.allowsMultipleSelection = false; panel.canCreateDirectories = false
            panel.message = library
                ? "Choose a connected drive, network share or folder. Sovereign will review a dedicated folder for model copies before creating it."
                : "Choose a connected drive or folder. Sovereign will review a dedicated backup folder before creating it."
            panel.begin { result in
                replyHandler(result == .OK ? panel.url?.appendingPathComponent(library ? "Sovereign Library" : "Sovereign Backups").path : nil, nil)
            }
        }
        private func hasDataDirectoryFlag() -> Bool {
            if let index = CommandLine.arguments.firstIndex(of: "--data-directory"), index + 1 < CommandLine.arguments.count {
                return CommandLine.arguments[index + 1].hasPrefix("/")
            }
            return false
        }
        private func startAtSignInState() -> [String: Any] {
            if hasDataDirectoryFlag() {
                return ["supported": false, "enabled": false, "requiresApproval": false]
            }
            switch SMAppService.mainApp.status {
            case .enabled:
                return ["supported": true, "enabled": true, "requiresApproval": false]
            case .requiresApproval:
                return ["supported": true, "enabled": false, "requiresApproval": true]
            default:
                return ["supported": true, "enabled": false, "requiresApproval": false]
            }
        }
        private func handleStartAtSignIn(body: [String: Any], replyHandler: @escaping (Any?, String?) -> Void) {
            if body.isEmpty {
                replyHandler(startAtSignInState(), nil)
                return
            }
            if hasDataDirectoryFlag() {
                replyHandler(nil, "Start at sign-in is only available for your default Library."); return
            }
            guard body.count == 1, let enabled = body["enabled"] as? Bool else {
                replyHandler(nil, "Invalid start-at-sign-in request."); return
            }
            do {
                if enabled {
                    if SMAppService.mainApp.status != .enabled {
                        try SMAppService.mainApp.register()
                    }
                } else if SMAppService.mainApp.status != .notRegistered {
                    try SMAppService.mainApp.unregister()
                }
                replyHandler(startAtSignInState(), nil)
            } catch {
                replyHandler(nil, "macOS could not update the Login Items setting.")
            }
        }
        func permitted(_ url: URL) -> Bool {
            url.scheme == base.scheme && url.host == base.host && url.port == base.port && (url.path == base.path || url.path.hasPrefix(base.path + "/"))
        }
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url else { decisionHandler(.cancel); return }
            if permitted(url) { decisionHandler(.allow) }
            else {
                if action.navigationType == .linkActivated && url.scheme == "https" { NSWorkspace.shared.open(url) }
                decisionHandler(.cancel)
            }
        }
        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            guard let url = response.response.url, permitted(url) else { decisionHandler(.cancel); return }
            decisionHandler(response.canShowMIMEType ? .allow : .download)
        }
        func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
        func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
        func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
            let panel = NSOpenPanel()
            panel.canChooseFiles = true; panel.canChooseDirectories = false; panel.allowsMultipleSelection = false
            panel.begin { result in completionHandler(result == .OK ? panel.urls : nil) }
        }
        func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
            let panel = NSSavePanel()
            panel.nameFieldStringValue = suggestedFilename.hasSuffix(".foxhandoff") ? "Sovereign-sharing.foxhandoff" : "Sovereign-recovery.foxkit"
            panel.begin { result in completionHandler(result == .OK ? panel.url : nil) }
        }
    }
}

/// A pipe may split one print across reads. Keep its private startup line bounded.
private final class StartupLine: @unchecked Sendable {
    private let lock = NSLock()
    private var buffer = Data()
    func append(_ data: Data) -> String? {
        lock.lock(); defer { lock.unlock() }
        guard buffer.count + data.count <= 4096 else { return nil }
        buffer.append(data)
        guard let end = buffer.firstIndex(of: 10) else { return nil }
        return String(data: buffer[..<end], encoding: .utf8)
    }
}

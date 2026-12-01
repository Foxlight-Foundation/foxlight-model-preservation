import AppKit
import Darwin
import ServiceManagement
import SwiftUI
import WebKit

/// Native lifecycle and file dialogs around the shared, independent Library.
@main
struct SovereignApplication: App {
    @NSApplicationDelegateAdaptor(ApplicationDelegate.self) var application
    var body: some Scene {
        Window("Sovereign", id: "main") {
            LibraryWindow(
                owner: application.owner,
                downloads: application.downloads,
                onWindow: application.registerMainWindow
            )
            .frame(minWidth: 720, minHeight: 520)
        }
        .defaultSize(width: 1180, height: 820)
    }
}

@MainActor
final class DownloadTracker {
    struct Active {
        let download: WKDownload
        let label: String
    }

    private var active: [ObjectIdentifier: Active] = [:]
    var quitAfterSaves = false
    weak var window: NSWindow?
    var onAllFinishedWhileQuitting: (() -> Void)?

    var isEmpty: Bool { active.isEmpty }

    func track(_ download: WKDownload, label: String) {
        active[ObjectIdentifier(download)] = Active(download: download, label: label)
        updateTitle()
    }

    func finish(_ download: WKDownload) {
        active.removeValue(forKey: ObjectIdentifier(download))
        updateTitle()
        if quitAfterSaves && active.isEmpty {
            quitAfterSaves = false
            onAllFinishedWhileQuitting?()
        }
    }

    func cancelAll() {
        let downloads = active.values.map(\.download)
        active.removeAll()
        quitAfterSaves = false
        updateTitle()
        for item in downloads {
            item.cancel { _ in }
        }
    }

    func updateTitle() {
        guard let window else { return }
        if active.isEmpty {
            window.title = "Sovereign"
        } else if active.count == 1, let first = active.values.first {
            window.title = "Sovereign — Saving \(first.label)…"
        } else {
            window.title = "Sovereign — Saving \(active.count) files…"
        }
    }
}

@MainActor
final class ApplicationDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let owner = LocalProcess()
    let downloads = DownloadTracker()
    private var statusItem: NSStatusItem?
    private weak var mainWindow: NSWindow?
    private var startHidden = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        startHidden = launchedInBackground()
        owner.onUnexpectedStop = { [weak self] in
            self?.showMainWindow()
        }
        downloads.onAllFinishedWhileQuitting = {
            NSApp.terminate(nil)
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
        downloads.window = window
        window.isReleasedWhenClosed = false
        window.delegate = self
        downloads.updateTitle()
        if startHidden {
            startHidden = false
            // Launched quietly at sign-in: stay in the menu bar until opened.
            window.orderOut(nil)
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if owner.quitting || owner.error != nil || owner.startupTimedOut {
            return true
        }
        // Hide rather than destroy the SwiftUI window so Open Sovereign and
        // the Dock icon always restore the live Library without reloading.
        sender.orderOut(nil)
        return false
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // Closing the window keeps sharing and active jobs running quietly from
        // the menu bar, unless the app already stopped in an error state or
        // startup timed out.
        owner.error != nil || owner.startupTimedOut
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { showMainWindow() }
        return mainWindow == nil
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if !downloads.isEmpty && !owner.quitting {
            showMainWindow()
            let alert = NSAlert()
            alert.alertStyle = .warning
            alert.messageText = "A save is still finishing"
            alert.informativeText = "Sovereign is still writing a recovery kit or sharing file. Quitting now will cancel it."
            alert.addButton(withTitle: "Wait for it")
            alert.addButton(withTitle: "Quit now")
            alert.addButton(withTitle: "Cancel")
            let response = alert.runModal()
            if response == .alertFirstButtonReturn {
                if !downloads.isEmpty {
                    downloads.quitAfterSaves = true
                    return .terminateCancel
                }
            } else if response == .alertThirdButtonReturn {
                downloads.quitAfterSaves = false
                return .terminateCancel
            } else {
                downloads.cancelAll()
            }
        }
        guard owner.process?.isRunning == true else { return .terminateNow }
        owner.beginShutdown()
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
        startHidden = false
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
    @Published var openingMessage = "Opening your Library…"
    var process: Process?
    private var stdinPipe: Pipe?
    private var startupTimer: Timer?
    private var quitTimer: Timer?
    var quitting = false
    var startupTimedOut = false
    var onUnexpectedStop: (() -> Void)?

    func start() {
        guard process == nil, let resources = Bundle.main.resourceURL else { return }
        let python = resources.appendingPathComponent("python/bin/python3")
        let site = resources.appendingPathComponent("site-packages")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            error = "The bundled runtime is missing. Reinstall Sovereign."
            onUnexpectedStop?()
            return
        }
        let child = Process()
        child.executableURL = python
        // Isolated Python ignores PYTHONPATH, user packages and the working folder.
        // A sealed app must never receive runtime bytecode cache writes.
        child.arguments = [
            "-I", "-B", "-c",
            "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('foxlight_preservation_library.desktop',run_name='__main__')",
            site.path,
            "--no-browser",
            "--stop-on-input-close",
        ]
        if let index = CommandLine.arguments.firstIndex(of: "--data-directory"), index + 1 < CommandLine.arguments.count {
            let path = CommandLine.arguments[index + 1]
            if path.hasPrefix("/") { child.arguments?.append(contentsOf: ["--home", path]) }
        }
        child.environment = ["HOME": NSHomeDirectory(), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"]
        child.currentDirectoryURL = resources
        let output = Pipe()
        let input = Pipe()
        child.standardOutput = output
        child.standardError = FileHandle.nullDevice
        child.standardInput = input
        stdinPipe = input
        // Read only bounded startup lines and keep draining stdout to EOF so
        // child prints never block on a full pipe buffer.
        let startup = StartupLine()
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let chunk = handle.availableData
            if chunk.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            for line in startup.append(chunk) {
                guard line.hasPrefix("Sovereign: ") else { continue }
                let address = line.dropFirst("Sovereign: ".count).trimmingCharacters(in: .whitespacesAndNewlines)
                guard let url = URL(string: address),
                      url.scheme == "http",
                      url.host == "127.0.0.1",
                      url.port != nil,
                      url.absoluteString.range(of: #"^http://127\.0\.0\.1:[0-9]+/s/[0-9a-f]{64}/$"#, options: .regularExpression) != nil else {
                    continue
                }
                startup.markResolved()
                DispatchQueue.main.async {
                    self?.startupTimer?.invalidate()
                    self?.startupTimer = nil
                    self?.startupTimedOut = false
                    self?.url = url
                }
                break
            }
        }
        child.terminationHandler = { [weak self] _ in
            output.fileHandleForReading.readabilityHandler = nil
            DispatchQueue.main.async {
                self?.startupTimer?.invalidate()
                self?.startupTimer = nil
                self?.quitTimer?.invalidate()
                self?.quitTimer = nil
                try? self?.stdinPipe?.fileHandleForWriting.close()
                self?.stdinPipe = nil
                if self?.quitting == true {
                    NSApp.reply(toApplicationShouldTerminate: true)
                } else {
                    self?.error = "Sovereign stopped. Your saved copies are kept. Reopen the application to continue. Another running copy may already own this storage."
                    self?.onUnexpectedStop?()
                }
            }
        }
        process = child
        startupTimer = Timer.scheduledTimer(withTimeInterval: 30, repeats: false) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.url == nil, self.error == nil, !self.quitting else { return }
                self.startupTimedOut = true
                self.openingMessage = "Opening is taking longer than expected. You can close this window safely; your saved copies are kept."
                self.onUnexpectedStop?()
            }
        }
        do { try child.run() }
        catch {
            startupTimer?.invalidate()
            startupTimer = nil
            try? stdinPipe?.fileHandleForWriting.close()
            stdinPipe = nil
            self.error = "Sovereign could not start its bundled runtime. Reinstall the application."
            onUnexpectedStop?()
        }
    }

    func beginShutdown() {
        quitting = true
        startupTimer?.invalidate()
        startupTimer = nil
        try? stdinPipe?.fileHandleForWriting.close()
        stdinPipe = nil
        process?.terminate()
        quitTimer?.invalidate()
        quitTimer = Timer.scheduledTimer(withTimeInterval: 30, repeats: false) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                if let child = self.process, child.isRunning {
                    kill(child.processIdentifier, SIGKILL)
                }
                NSApp.reply(toApplicationShouldTerminate: true)
            }
        }
    }
}

struct LibraryWindow: View {
    @ObservedObject var owner: LocalProcess
    let downloads: DownloadTracker
    let onWindow: (NSWindow) -> Void
    var body: some View {
        Group {
            if let error = owner.error {
                VStack(spacing: 16) {
                    Image(systemName: "externaldrive.badge.exclamationmark").font(.largeTitle)
                    Text(error).multilineTextAlignment(.center).frame(maxWidth: 460)
                }.padding(40)
            } else if let url = owner.url {
                LibraryWebView(url: url, downloads: downloads)
            } else {
                VStack(spacing: 16) {
                    ProgressView()
                    Text(owner.openingMessage).multilineTextAlignment(.center).frame(maxWidth: 460)
                }.padding(40)
            }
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
    let downloads: DownloadTracker
    func makeCoordinator() -> Navigation { Navigation(base: url, downloads: downloads) }
    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "chooseBackupFolder")
        configuration.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "chooseLibraryFolder")
        configuration.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "chooseAdoptFolder")
        configuration.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "startAtSignIn")
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.load(URLRequest(url: url))
        return view
    }
    func updateNSView(_ view: WKWebView, context: Context) {}

    @MainActor
    final class Navigation: NSObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandlerWithReply {
        let base: URL
        let downloads: DownloadTracker
        init(base: URL, downloads: DownloadTracker) {
            self.base = base
            self.downloads = downloads
        }

        private func presentOpenPanel(_ panel: NSOpenPanel, completion: @escaping (NSApplication.ModalResponse) -> Void) {
            if let window = downloads.window {
                panel.beginSheetModal(for: window, completionHandler: completion)
            } else {
                panel.begin(completionHandler: completion)
            }
        }

        private func presentSavePanel(_ panel: NSSavePanel, completion: @escaping (NSApplication.ModalResponse) -> Void) {
            if let window = downloads.window {
                panel.beginSheetModal(for: window, completionHandler: completion)
            } else {
                panel.begin(completionHandler: completion)
            }
        }

        private func resolvedFolderPath(_ chosen: URL, subfolder: String?, marker: String?) -> String {
            guard let subfolder else { return chosen.path }
            if chosen.lastPathComponent == subfolder {
                return chosen.path
            }
            if let marker, FileManager.default.fileExists(atPath: chosen.appendingPathComponent(marker).path) {
                return chosen.path
            }
            return chosen.appendingPathComponent(subfolder).path
        }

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
            let backup = message.name == "chooseBackupFolder"
            let adopt = message.name == "chooseAdoptFolder"
            guard (library || backup || adopt), body.isEmpty else {
                replyHandler(nil, "Folder selection is available only from Sovereign."); return
            }
            let panel = NSOpenPanel()
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.allowsMultipleSelection = false
            panel.canCreateDirectories = false
            if library {
                panel.message = "Choose a connected drive, network share or folder. Sovereign will review a dedicated folder for model copies before creating it."
            } else if backup {
                panel.message = "Choose a connected drive or folder. Sovereign will review a dedicated backup folder before creating it."
            } else {
                panel.message = "Choose a local model folder to review and add to your Library."
            }
            presentOpenPanel(panel) { [weak self] result in
                guard result == .OK, let chosen = panel.url, let self else {
                    replyHandler(nil, nil)
                    return
                }
                let path = if adopt {
                    self.resolvedFolderPath(chosen, subfolder: nil, marker: nil)
                } else if library {
                    self.resolvedFolderPath(chosen, subfolder: "Sovereign Library", marker: ".sovereign-library.json")
                } else {
                    self.resolvedFolderPath(chosen, subfolder: "Sovereign Backups", marker: ".sovereign-backup.json")
                }
                replyHandler(path, nil)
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
            guard url.scheme == base.scheme,
                  url.host == base.host,
                  url.port == base.port,
                  url.user == nil,
                  url.password == nil else {
                return false
            }
            let raw = url.absoluteString.split(separator: "?", maxSplits: 1)[0].split(separator: "#", maxSplits: 1)[0]
            let lower = raw.lowercased()
            if lower.contains("\\") || lower.contains("%2e") || lower.contains("/../") || lower.hasSuffix("/..") {
                return false
            }
            return url.path == base.path || url.path.hasPrefix(base.path + "/")
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url else { decisionHandler(.cancel); return }
            if permitted(url) {
                decisionHandler(.allow)
            } else {
                if action.navigationType == .linkActivated && url.scheme?.lowercased() == "https" {
                    NSWorkspace.shared.open(url)
                }
                decisionHandler(.cancel)
            }
        }

        func webView(
            _ webView: WKWebView,
            createWebViewWith configuration: WKWebViewConfiguration,
            for navigationAction: WKNavigationAction,
            windowFeatures: WKWindowFeatures
        ) -> WKWebView? {
            if let url = navigationAction.request.url {
                if permitted(url) {
                    webView.load(navigationAction.request)
                } else if navigationAction.navigationType == .linkActivated && url.scheme?.lowercased() == "https" {
                    NSWorkspace.shared.open(url)
                }
            }
            return nil
        }

        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            guard let url = response.response.url, permitted(url) else { decisionHandler(.cancel); return }
            decisionHandler(response.canShowMIMEType ? .allow : .download)
        }

        func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
        func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }

        func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
            let panel = NSOpenPanel()
            panel.canChooseFiles = true
            panel.canChooseDirectories = false
            panel.allowsMultipleSelection = false
            presentOpenPanel(panel) { result in
                completionHandler(result == .OK ? panel.urls : nil)
            }
        }

        func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
            guard let responseURL = response.url, permitted(responseURL) else {
                completionHandler(nil)
                return
            }
            let isHandoff = suggestedFilename.hasSuffix(".foxhandoff")
            let label = isHandoff ? "sharing file" : "recovery kit"
            let panel = NSSavePanel()
            panel.title = isHandoff ? "Save sharing file" : "Save recovery kit"
            panel.nameFieldStringValue = isHandoff ? "Sovereign-sharing.foxhandoff" : "Sovereign-recovery.foxkit"
            presentSavePanel(panel) { [weak self] result in
                guard result == .OK, let destination = panel.url, let self else {
                    completionHandler(nil)
                    return
                }
                // WKDownload requires the destination path not to exist yet,
                // even after the user confirmed Replace in NSSavePanel.
                if FileManager.default.fileExists(atPath: destination.path) {
                    do {
                        try FileManager.default.removeItem(at: destination)
                    } catch {
                        let alert = NSAlert()
                        alert.alertStyle = .warning
                        alert.messageText = "Could not replace existing file"
                        alert.informativeText = "Choose another location or remove the existing file first, then try again."
                        alert.runModal()
                        completionHandler(nil)
                        return
                    }
                }
                self.downloads.track(download, label: label)
                completionHandler(destination)
            }
        }

        func downloadDidFinish(_ download: WKDownload) {
            downloads.finish(download)
        }

        func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
            let wasTracked = !downloads.isEmpty
            downloads.finish(download)
            let nsError = error as NSError
            if wasTracked && !(nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled) {
                let alert = NSAlert()
                alert.alertStyle = .warning
                alert.messageText = "Could not finish saving the file"
                alert.informativeText = "Check free disk space and folder permissions, then try saving again."
                alert.runModal()
            }
        }
    }
}

/// A pipe may split one print across reads. Keep startup line capture bounded
/// and ignore everything once the local URL is resolved.
private final class StartupLine: @unchecked Sendable {
    private let lock = NSLock()
    private var buffer = Data()
    private var resolved = false

    func markResolved() {
        lock.lock(); defer { lock.unlock() }
        resolved = true
        buffer.removeAll(keepingCapacity: false)
    }

    func append(_ data: Data) -> [String] {
        lock.lock(); defer { lock.unlock() }
        if resolved { return [] }
        buffer.append(data)
        var lines: [String] = []
        while let end = buffer.firstIndex(of: 10) {
            let lineData = buffer[..<end]
            buffer.removeSubrange(...end)
            if lineData.count <= 4096, let text = String(data: lineData, encoding: .utf8) {
                lines.append(text)
            }
        }
        if buffer.count > 4096 {
            buffer.removeAll(keepingCapacity: false)
        }
        return lines
    }
}

// The board in a window of its own. It only shows the page that the background
// service (python3 -m radar install) already serves on this Mac: it reads no
// WhatsApp data itself and needs no permission of its own.

import Cocoa
import WebKit

let port = 8377

/// The board's address: the service's port plus the secret path kept in settings.json.
func boardURL() -> URL? {
    let folder = ProcessInfo.processInfo.environment["WA_RADAR_DATA"]
        ?? NSHomeDirectory() + "/Library/Application Support/whatsapp-radar"
    guard let data = FileManager.default.contents(atPath: folder + "/settings.json"),
          let settings = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let token = settings["server_token"] as? String,
          token.range(of: "^[A-Za-z0-9_-]{8,}$", options: .regularExpression) != nil else { return nil }
    return URL(string: "http://127.0.0.1:\(port)/\(token)/")
}

func notice(_ title: String, _ text: String) -> String {
    let safe = { (s: String) in s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;") }
    return """
    <meta charset="utf-8"><meta name="color-scheme" content="light dark">
    <style>body{font:14px/1.6 -apple-system;display:grid;place-content:center;height:90vh;text-align:center;
    max-width:520px;margin:auto}h1{font-size:19px;font-weight:600}p{opacity:.65;white-space:pre-wrap}
    code{font:13px ui-monospace,Menlo,monospace;opacity:.9}</style>
    <h1>\(safe(title))</h1><p>\(safe(text))</p>
    """
}

/// A link that wants a new window (the Google permission page) opens in the default browser instead.
final class Outside: NSObject, WKNavigationDelegate {
    var views: [WKWebView] = []

    func open(with configuration: WKWebViewConfiguration) -> WKWebView {
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = self
        views.append(view)
        return view
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, url.scheme == "https" else {
            return decisionHandler(action.request.url?.scheme == "about" ? .allow : .cancel)
        }
        NSWorkspace.shared.open(url)
        decisionHandler(.cancel)
        views.removeAll { $0 === view }
    }
}

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let outside = Outside()
    var tries = 0

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        web = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        web.navigationDelegate = self
        web.uiDelegate = self
        let room = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1440, height: 900)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: min(1440, room.width - 40), height: min(900, room.height - 60)),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "WhatsApp Radar"
        window.minSize = NSSize(width: 980, height: 620)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("board-2")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        load()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    // MARK: page

    @objc func load() {
        guard let url = boardURL() else {
            return show("The radar is not set up yet",
                        "Follow the setup steps in the README, then run:\n\npython3 -m radar install")
        }
        web.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 120))
    }

    func show(_ title: String, _ text: String) { web.loadHTMLString(notice(title, text), baseURL: nil) }

    /// The service may still be starting right after login: a few quiet tries, then say so.
    func failed(_ error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return }
        tries += 1
        if tries <= 5 { return DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { self.load() } }
        tries = 0
        show("The radar's service is not answering",
             "Start it with:\n\npython3 -m radar install\n\nThen press ⌘R here.")
    }

    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) { if view.url?.host != nil { tries = 0 } }
    func webView(_ view: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { failed(error) }
    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { failed(error) }

    /// Only the board itself is shown in this window.
    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        let local = url?.host == "127.0.0.1" && url?.port == port
        decisionHandler(local || url?.scheme == "about" ? .allow : .cancel)
    }

    func webView(_ view: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        outside.open(with: configuration)
    }

    // The page's own alert() and confirm().
    func webView(_ view: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ view: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    // MARK: menu

    func buildMenu() {
        let bar = NSMenu()
        func menu(_ title: String, _ items: [NSMenuItem]) {
            let holder = NSMenuItem(), m = NSMenu(title: title)
            items.forEach(m.addItem)
            holder.submenu = m
            bar.addItem(holder)
        }
        func item(_ title: String, _ action: Selector, _ key: String = "") -> NSMenuItem {
            NSMenuItem(title: title, action: action, keyEquivalent: key)
        }
        menu("WhatsApp Radar", [
            item("Hide WhatsApp Radar", #selector(NSApplication.hide(_:)), "h"),
            item("Quit WhatsApp Radar", #selector(NSApplication.terminate(_:)), "q")])
        menu("Edit", [
            item("Undo", Selector(("undo:")), "z"), item("Redo", Selector(("redo:")), "Z"), .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"), item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"), item("Select All", #selector(NSText.selectAll(_:)), "a")])
        menu("View", [item("Reload", #selector(load), "r")])
        menu("Window", [item("Close", #selector(NSWindow.performClose(_:)), "w"),
                        item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m")])
        NSApp.mainMenu = bar
    }
}

let delegate = App()
NSApplication.shared.delegate = delegate
NSApp.setActivationPolicy(.regular)
NSApp.run()

import AppKit
import WebKit

@MainActor final class Application: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let bridge = Bridge()
    var window: NSWindow!
    var page: WKWebView!

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let item = menu.addItem(withTitle: "截图分拣", action: nil, keyEquivalent: "")
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "隐藏截图分拣", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "退出截图分拣", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.submenu = appMenu
        let edit = menu.addItem(withTitle: "编辑", action: nil, keyEquivalent: "")
        let edits = NSMenu(title: "编辑")
        for (title, selector, shortcut) in [("拷贝", "copy:", "c"), ("粘贴", "paste:", "v"),
                                             ("剪切", "cut:", "x"), ("全选", "selectAll:", "a")] {
            edits.addItem(withTitle: title, action: Selector(selector), keyEquivalent: shortcut)
        }
        edit.submenu = edits
        NSApp.mainMenu = menu
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.setURLSchemeHandler(bridge, forURLScheme: "shots")
        config.userContentController.addScriptMessageHandler(bridge, contentWorld: .page, name: "desk")
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        page = WKWebView(frame: .zero, configuration: config)
        page.navigationDelegate = bridge
        let frame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let size = NSSize(width: min(frame.width - 36, 1430), height: min(frame.height - 58, 920))
        window = NSWindow(contentRect: .init(origin: .zero, size: size),
                          styleMask: [.titled, .closable, .resizable, .miniaturizable],
                          backing: .buffered, defer: false)
        window.contentMinSize = NSSize(width: 910, height: 585)
        window.title = "截图分拣"
        window.isReleasedWhenClosed = false
        window.contentView = page
        window.delegate = self
        window.center()
        #if SCREEN_FIXTURE
        window.setContentSize(NSSize(width: 1320, height: 816))
        window.setFrameOrigin(NSPoint(x: -5000, y: -5000))
        window.orderBack(nil)
        runFixture(page)
        #else
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        #endif
        page.load(URLRequest(url: URL(string: "shots://local/index.html")!))
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if bridge.working {
            let warning = NSAlert()
            warning.messageText = "文件操作还在进行中"
            warning.informativeText = bridge.exporting ? "可在输出窗口停止导出，已经生成的文件会保留。" : "请先完成或取消待删除清单的核对。"
            warning.runModal()
            return false
        }
        return true
    }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        windowShouldClose(window) ? .terminateNow : .terminateCancel
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

umask(0o077)
MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = Application()
    app.delegate = delegate
    #if SCREEN_FIXTURE
    app.setActivationPolicy(.accessory)
    #else
    app.setActivationPolicy(.regular)
    #endif
    withExtendedLifetime(delegate) { app.run() }
}

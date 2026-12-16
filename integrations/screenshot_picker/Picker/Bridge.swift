import AppKit
import WebKit
import UniformTypeIdentifiers

private final class CancelFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var stop = false
    func cancel() { lock.withLock { stop = true } }
    var isCancelled: Bool { lock.withLock { stop } }
}

private func object<T: Encodable>(_ value: T) throws -> Any {
    try JSONSerialization.jsonObject(with: JSONEncoder().encode(value))
}

struct Command: Decodable {
    let op: String
    var id: String?
    var ids: [String]?
    var action: Action?
    var crop: Cut?
    var reset: Bool?
    var forText: Bool?
    var cleanup: Bool?
    var listOnly: Bool?
    var text: String?
}

@MainActor
final class Bridge: NSObject, WKScriptMessageHandlerWithReply, WKURLSchemeHandler, WKNavigationDelegate {
    private var index: LibraryIndex?
    private var choices: Choices?
    private var products = Products()
    private var recentOutput: URL?
    private var exportFlag: CancelFlag?
    private var removing = false
    private var active = Set<ObjectIdentifier>()
    private let images = NSCache<NSString, NSData>()
    private let workers = OperationQueue()
    var exporting: Bool { exportFlag != nil }
    var working: Bool { exporting || removing }

    override init() {
        super.init()
        workers.qualityOfService = .userInitiated
        workers.maxConcurrentOperationCount = 4
        images.totalCostLimit = 48 * 1024 * 1024
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        let home = url?.scheme == "shots" && url?.host == "local" && url?.path == "/index.html"
        decisionHandler(home && action.targetFrame?.isMainFrame == true ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, url.host == "local" else {
            task.didFailWithError(URLError(.badURL))
            return
        }
        let key = ObjectIdentifier(task)
        active.insert(key)
        let reply: (Data?, String) -> Void = { [weak self] bytes, mime in
            guard self?.active.remove(key) != nil else { return }
            guard let bytes else { task.didFailWithError(URLError(.fileDoesNotExist)); return }
            let response = URLResponse(url: url, mimeType: mime, expectedContentLength: bytes.count,
                                       textEncodingName: mime.hasPrefix("text") ? "utf-8" : nil)
            task.didReceive(response)
            task.didReceive(bytes)
            task.didFinish()
        }
        let mime = ["/index.html": "text/html", "/desk.css": "text/css", "/desk.js": "text/javascript"]
        if let type = mime[url.path], let base = Bundle.main.resourceURL {
            reply(try? Data(contentsOf: base.appendingPathComponent(url.lastPathComponent)), type)
            return
        }
        let parts = url.path.split(separator: "/")
        guard parts.count == 2, ["thumb", "preview", "full"].contains(parts[0]),
              let library = index, let rec = library.records[String(parts[1])] else {
            reply(nil, ""); return
        }
        let style = String(parts[0])
        let showResult = url.query == "finished"
        let product = showResult ? products.valid(rec.key, index: library, image: true) : nil
        if showResult && product == nil { reply(nil, ""); return }
        let cacheKey = style + (product?.sha ?? rec.sha)
        if let cached = images.object(forKey: cacheKey as NSString) {
            reply(cached as Data, "image/jpeg")
            return
        }
        workers.addOperation { [weak self] in
            let result = autoreleasepool { () -> (Data?, String) in
                do {
                    let data = try product?.verified() ?? library.data(rec.key)
                    if style == "full", let kind = UTType(filenameExtension: ((product?.name ?? rec.file) as NSString).pathExtension),
                       let mime = kind.preferredMIMEType, kind == .png || kind == .jpeg {
                        return (data, mime)
                    }
                    let image = try Imaging.decode(data, longest: style == "thumb" ? 440 : (style == "preview" ? 2048 : nil))
                    return (try Imaging.encoded(image, png: style == "full"), style == "full" ? "image/png" : "image/jpeg")
                } catch { return (nil, "") }
            }
            DispatchQueue.main.async { [weak self] in
                if let bytes = result.0, style != "full" {
                    self?.images.setObject(bytes as NSData, forKey: cacheKey as NSString, cost: bytes.count)
                }
                reply(result.0, result.1)
            }
        }
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {
        active.remove(ObjectIdentifier(task))
    }

    private func loadSnapshot() async throws -> Any {
        let lib = try await Task.detached(priority: .userInitiated) { try LibraryIndex() }.value
        if choices == nil { choices = try Choices() }
        guard let choices else { throw ScreenError("本机标记没有载入。") }
        products = try Products.read()
        index = lib
        return try object(SnapshotDTO(cards: lib.cards, since: lib.since, today: lib.today,
                                      total: lib.total, state: choices.validated(lib), canUndo: choices.canUndo,
                                      products: products, savedCount: choices.state.count))
    }

    private func updates(_ ids: [String]) throws -> [String: Any] {
        guard let choices else { throw ScreenError("请重新读取。") }
        var delta = [String: Any]()
        for id in ids {
            if let mark = choices.state[id] { delta[id] = try object(mark) }
            else { delta[id] = NSNull() }
        }
        return ["delta": delta, "ids": ids, "canUndo": choices.canUndo, "savedCount": choices.state.count]
    }

    private func removeCopies(_ ids: [String], view: WKWebView?) async throws -> [String: Any] {
        guard let index, let snapshot = choices, let window = view?.window else {
            throw ScreenError("请在分拣窗口中核对待删除的截图。")
        }
        let plan = try RemovalPlan(ids: ids, index: index, marks: snapshot.state)
        removing = true
        defer { removing = false }
        #if SCREEN_FIXTURE
        // The UI fixture never opens a system sheet or moves a file.
        return ["cancelled": true, "count": plan.records.count]
        #else
        let size = ByteCountFormatter.string(fromByteCount: Int64(plan.records.reduce(0) { $0 + $1.bytes }),
                                             countStyle: .file)
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "将这 \(plan.records.count) 张本机截图副本移到废纸篓？"
        alert.informativeText = "仅处理「图片 / 截图整理 / 全部截图」内刚核对的副本，共 \(size)。不会改动「照片」、iCloud 原件、收藏或已导出的文件。"
        alert.addButton(withTitle: "取消")
        let confirm = alert.addButton(withTitle: "移到废纸篓")
        confirm.hasDestructiveAction = true
        confirm.keyEquivalent = ""
        guard await alert.beginSheetModal(for: window) == .alertSecondButtonReturn else {
            return ["cancelled": true]
        }
        let result = try await Task.detached(priority: .userInitiated) {
            try plan.move(choices: snapshot)
        }.value
        var saved = true
        do { try choices?.finishRemoval(result.moved) }
        catch { saved = false; choices = nil }
        return ["cancelled": false, "moved": result.moved.count, "failed": result.failed.count, "saved": saved]
        #endif
    }

    private func handle(_ cmd: Command, view: WKWebView?) async throws -> Any {
        if cmd.op == "stop" { exportFlag?.cancel(); return true }
        guard !working else { throw ScreenError("正在处理文件，请稍候。") }
        if cmd.op == "load" { return try await loadSnapshot() }
        guard let index, choices != nil else { throw ScreenError("请先载入清单。") }
        let id = cmd.id ?? ""
        switch cmd.op {
        case "trash":
            return try await removeCopies(cmd.ids ?? [], view: view)
        case "mark":
            let ids = cmd.ids ?? []
            try choices?.mark(ids, action: cmd.action, crop: cmd.crop, reset: cmd.reset ?? false,
                              index: index, forText: cmd.forText == true)
            return try updates(ids)
        case "undo":
            let ids = try choices?.undo() ?? []
            return try updates(ids)
        case "ocr":
            let clean = index.cards.first { $0.key == id }?.douyin == true
            return try await Task.detached(priority: .userInitiated) {
                try OCR.text(index.data(id), cut: cmd.crop, cleanUI: clean)
            }.value
        case "product":
            guard let product = cmd.forText == true ? products.texts[id] : products.images[id] else {
                throw ScreenError("成品不存在。")
            }
            _ = try product.verified()
            #if !SCREEN_FIXTURE
            NSWorkspace.shared.activateFileViewerSelecting([try product.url()])
            #endif
            return true
        case "copy":
            let text = cmd.text ?? ""
            guard !text.isEmpty else { return false }
            #if SCREEN_FIXTURE
            return true
            #else
            NSPasteboard.general.clearContents()
            return NSPasteboard.general.setString(text, forType: .string)
            #endif
        case "copyRequest":
            guard let folder = recentOutput else { throw ScreenError("请先导出这一批。") }
            let file = folder.appendingPathComponent("待修复图片.txt")
            guard Paths.fm.fileExists(atPath: file.path) else { throw ScreenError("这批没有待修复项。") }
            #if SCREEN_FIXTURE
            return true
            #else
            let text = "请按「\(file.path)」处理仍标为留图或图文都留的截图。以当前标记和该清单的交集为准。仅局部修复界面和水印，主体不重画，补齐「截图分拣」的成品记录，保留原件和红心。"
            NSPasteboard.general.clearContents()
            return NSPasteboard.general.setString(text, forType: .string)
            #endif
        case "show", "output", "reveal", "results":
            #if !SCREEN_FIXTURE
            if cmd.op == "reveal" {
                let file = Paths.shots.appendingPathComponent(try index.record(id).file)
                NSWorkspace.shared.activateFileViewerSelecting([file])
            } else {
                let url = cmd.op == "show" ? Paths.shots : (cmd.op == "results" ? Paths.results : (recentOutput ?? Paths.results))
                guard Paths.fm.fileExists(atPath: url.path), NSWorkspace.shared.open(url) else {
                    throw ScreenError("尚未生成可打开的文件夹。")
                }
            }
            #endif
            return true
        case "export":
            let flag = CancelFlag()
            exportFlag = flag
            defer { exportFlag = nil }
            guard let snapshot = choices else { throw ScreenError("请重新读取标记。") }
            let decisions = snapshot.validated(index)
            let listOnly = cmd.listOnly == true
            let cleanupIDs = (cmd.ids ?? []).filter { decisions[$0]?.action == .text && !index.favorites.contains($0) }
            var shouldClean = cmd.cleanup == true && !listOnly && !cleanupIDs.isEmpty
            #if !SCREEN_FIXTURE
            if shouldClean {
                guard let window = view?.window else { throw ScreenError("无法核对清理范围。") }
                let notice = NSAlert()
                notice.messageText = "提取成功后清理最多 \(cleanupIDs.count) 张本机截图？"
                notice.informativeText = "仅清理标为「提取文案」且文字已保存并回读通过的副本。红心、图文都留、待删除及未识别的截图都保留。不会改动 iCloud。"
                notice.addButton(withTitle: "取消")
                notice.addButton(withTitle: "提取并清理").hasDestructiveAction = true
                notice.addButton(withTitle: "提取并保留截图")
                let choice = await notice.beginSheetModal(for: window)
                guard choice == .alertSecondButtonReturn || choice == .alertThirdButtonReturn else {
                    return ["declined": true]
                }
                shouldClean = choice == .alertSecondButtonReturn
            }
            #endif
            let approved = shouldClean ? snapshot : nil
            let result = try await Task.detached(priority: .userInitiated) {
                try Export.run(index, state: decisions, keys: cmd.ids ?? [],
                               listOnly: listOnly, cleanup: approved,
                               cancelled: { flag.isCancelled }) { done, total in
                    if done == 1 || done == total || done % 5 == 0 {
                        DispatchQueue.main.async {
                            view?.evaluateJavaScript("window.onProgress(\(done),\(total))")
                        }
                    }
                }
            }.value
            recentOutput = Paths.results.appendingPathComponent(result.directory)
            if !result.movedKeys.isEmpty {
                // Keep text-only labels after moving their copies, but drop
                // the old undo stack so it cannot target missing inputs.
                choices = nil
            }
            return try object(result)
        default: throw ScreenError("不支持的操作。")
        }
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame,
              message.frameInfo.request.url?.absoluteString == "shots://local/index.html" else {
            replyHandler(nil, "仅允许本机页面。")
            return
        }
        Task { @MainActor in
            do {
                let data = try JSONSerialization.data(withJSONObject: message.body)
                let cmd = try JSONDecoder().decode(Command.self, from: data)
                let result = try await handle(cmd, view: message.webView)
                replyHandler(result, nil)
            } catch {
                replyHandler(nil, error.localizedDescription)
            }
        }
    }
}

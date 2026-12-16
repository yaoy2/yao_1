import Foundation

enum Action: String, Codable {
    case text, image, later, trash
    var title: String {
        switch self {
        case .text: "提取文案"
        case .image: "提取图片"
        case .later: "暂不处理"
        case .trash: "待删除"
        }
    }
}

struct Mark: Codable, Equatable {
    let action: Action
    let sha: String
    let crop: Cut?
    // Cancelling a deletion should not discard an earlier crop or classification.
    var previousAction: Action?
    var previousCrop: Cut?

    var restored: Mark? {
        guard action == .trash, let prior = previousAction, prior != .trash else { return nil }
        return Mark(action: prior, sha: sha, crop: previousCrop)
    }
}

struct Card: Codable {
    let key: String
    let date: String
    let file: String
    let favorite: Bool
    let edited: Bool
    let source: String
    let width: Int
    let height: Int
    let kind: String
    let douyin: Bool
}

struct LibraryIndex {
    let cards: [Card]
    let records: [String: Record]
    let favorites: Set<String>
    let total: Int
    let since: String
    let today: String

    init(now: Date = Date()) throws {
        let manifest: [Shot] = try loadJSON(Paths.manifest)
        let saved = try Record.read()
        let hints = try Hint.read()
        let bars: [String: String] = Paths.fm.fileExists(atPath: Hint.layoutURL.path) ? try loadJSON(Hint.layoutURL) : [:]
        let folder = Paths.shots
        let files = Set(try Paths.fm.contentsOfDirectory(atPath: folder.path))
        var available = [String: Record]()
        var visible = [Card]()
        for shot in manifest {
            guard let rec = saved[shot.key], rec.belongs(to: shot), files.contains(rec.file) else { continue }
            guard available[shot.key] == nil else { throw ScreenError("截图索引有重复标识。") }
            available[shot.key] = rec
            let hint = hints[shot.key].flatMap { $0.sha == rec.sha ? $0 : nil }
            visible.append(Card(key: shot.key, date: shot.date, file: rec.file, favorite: shot.favorite,
                                edited: shot.edited, source: shot.source, width: rec.width, height: rec.height,
                                kind: hint?.kind ?? "unknown", douyin: hint?.douyin == true || bars[shot.key] == rec.sha))
        }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Asia/Shanghai")!
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.timeZone = calendar.timeZone
        format.dateFormat = "yyyy-MM-dd"
        since = format.string(from: calendar.date(byAdding: .year, value: -2, to: now)!)
        today = format.string(from: now)
        cards = visible
        records = available
        favorites = Set(visible.filter(\.favorite).map(\.key))
        total = manifest.count
    }

    func record(_ key: String) throws -> Record {
        guard let found = records[key] else { throw ScreenError("副本不可用，请重新读取清单。") }
        return found
    }

    func data(_ key: String) throws -> Data {
        let rec = try record(key)
        let url = Paths.shots.appendingPathComponent(rec.file)
        let data = try regularData(url)
        guard data.count == rec.bytes, digest(data) == rec.sha else {
            throw ScreenError("本机副本已改变，请在访达中核对。")
        }
        return data
    }
}

struct ChangeSet {
    let ids: [String]
    let before: [String: Mark]
}

struct Choices {
    private(set) var state: [String: Mark]
    private var undoStack = [ChangeSet]()
    private let url: URL
    var canUndo: Bool { !undoStack.isEmpty }

    init(url: URL = Paths.support.appendingPathComponent("choices.json")) throws {
        self.url = url
        state = Paths.fm.fileExists(atPath: url.path) ? try loadJSON(url) : [:]
    }

    func validated(_ index: LibraryIndex) -> [String: Mark] {
        state.filter { index.records[$0.key]?.sha == $0.value.sha &&
            ($0.value.action != .trash || !index.favorites.contains($0.key)) }
    }

    func checkDisk() throws {
        let disk: [String: Mark] = Paths.fm.fileExists(atPath: url.path) ? try loadJSON(url) : [:]
        guard disk == state else { throw ScreenError("标记已被其他窗口更改，请重开应用。") }
    }

    private mutating func save(_ changes: [String: Mark]) throws {
        try checkDisk()
        try saveJSON(changes, to: url)
        state = changes
    }

    mutating func finishRemoval(_ ids: [String]) throws {
        guard !ids.isEmpty else { return }
        var updated = state
        for id in ids where updated[id]?.action == .trash { updated[id] = updated[id]?.restored }
        try save(updated)
        // Undo applies to labels only. Restoring a file is a Finder operation.
        let removed = Set(ids)
        undoStack.removeAll { !removed.isDisjoint(with: $0.ids) }
    }

    mutating func mark(_ ids: [String], action: Action?, crop: Cut?, reset: Bool, index: LibraryIndex) throws {
        guard !ids.isEmpty, ids.count == Set(ids).count else { throw ScreenError("请选择有效截图。") }
        if crop != nil {
            guard action == .text || action == .image else { throw ScreenError("请指定提取方式。") }
            let first = try index.record(ids[0])
            for key in ids.dropFirst() {
                let other = try index.record(key)
                guard first.width == other.width, first.height == other.height else {
                    throw ScreenError("只有像素尺寸相同的截图才能一起框选。")
                }
            }
        }
        var updated = state
        for id in ids {
            let record = try index.record(id)
            if action == .trash && index.favorites.contains(id) { continue }
            guard state[id] == nil || state[id]?.sha == record.sha else {
                throw ScreenError("原标记关联的副本发生变化，请先核对。")
            }
            if let crop { _ = try crop.pixels(record.width, record.height) }
            if action == .trash {
                guard state[id]?.action != .trash else { continue }
                updated[id] = Mark(action: .trash, sha: record.sha, crop: nil,
                                   previousAction: state[id]?.action, previousCrop: state[id]?.crop)
            } else if let action {
                let old = state[id]
                let prior = old?.action == .trash ? old?.restored : old
                let keep = !reset && prior?.action == action
                updated[id] = Mark(action: action, sha: record.sha, crop: crop ?? (keep ? prior?.crop : nil))
            } else { updated[id] = state[id]?.restored }
        }
        let changed = ids.filter { updated[$0] != state[$0] }
        guard !changed.isEmpty else { return }
        let undo = ChangeSet(ids: changed, before: Dictionary(uniqueKeysWithValues:
            changed.compactMap { id in state[id].map { (id, $0) } }))
        try save(updated)
        undoStack.append(undo)
        if undoStack.count > 80 { undoStack.removeFirst() }
    }

    mutating func undo() throws -> [String] {
        guard let batch = undoStack.last else { return [] }
        var updated = state
        for id in batch.ids { updated[id] = batch.before[id] }
        try save(updated)
        undoStack.removeLast()
        return batch.ids
    }
}

struct SnapshotDTO: Encodable {
    let cards: [Card]
    let since: String
    let today: String
    let total: Int
    let state: [String: Mark]
    let canUndo: Bool
}

struct ExportReport: Encodable {
    var directory = ""
    var texts = 0, images = 0, unframed = 0, blank = 0, failed = 0
    var cancelled = false
}

func csvCell(_ string: String) -> String {
    let trimmed = string.trimmingCharacters(in: .whitespacesAndNewlines)
    let safe = trimmed.first.map { "=+-@".contains($0) } == true ? "'" + string : string
    return "\"" + safe.replacingOccurrences(of: "\"", with: "\"\"") + "\""
}

enum Export {
    static func write(_ value: String, _ name: String, in folder: URL) throws {
        try Data(value.utf8).write(to: folder.appendingPathComponent(name), options: .withoutOverwriting)
    }

    static func folder() throws -> URL {
        try Paths.prepare(Paths.root)
        try Paths.prepare(Paths.results)
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "Asia/Shanghai")
        f.dateFormat = "yyyyMMdd_HHmmss"
        let label = f.string(from: Date()) + "_" + UUID().uuidString.prefix(6)
        let dir = Paths.results.appendingPathComponent(label, isDirectory: true)
        try Paths.fm.createDirectory(at: dir, withIntermediateDirectories: false,
                                     attributes: [.posixPermissions: 0o700])
        return dir
    }

    static func run(_ index: LibraryIndex, state: [String: Mark], keys: [String],
                    whole: Bool, listOnly: Bool, cancelled: () -> Bool,
                    progress: (Int, Int) -> Void) throws -> ExportReport {
        let scope = Set(keys)
        let items = index.cards.filter { scope.contains($0.key) }
        guard !items.isEmpty, items.count == keys.count else { throw ScreenError("选中的范围已变化，请重试。") }
        let dir = try folder()
        var report = ExportReport(directory: dir.lastPathComponent)
        let utf8BOM = "\u{feff}"
        var csv = utf8BOM + "截图文件,图库时间（北京时间）,红心收藏,已编辑,标记,框选,处理结果,输出文件\r\n"
        var combined = ""
        for (i, item) in items.enumerated() {
            if cancelled() { report.cancelled = true; break }
            autoreleasepool {
                let key = item.key
                let m = state[key]
                var status = m?.action == .trash ? "待删除，未执行" : (listOnly ? "仅导出清单" : "未处理")
                var path = ""
                let base = (item.file as NSString).deletingPathExtension
                if !listOnly, let m, m.action == .text || m.action == .image {
                    do {
                        let rec = try index.record(key)
                        guard rec.sha == m.sha else { throw ScreenError("内容已变化。") }
                        switch m.action {
                        case .text:
                            let text = try OCR.text(index.data(key), cut: m.crop)
                            if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                                status = "未识别到文字"
                                report.blank += 1
                            } else {
                                let texts = dir.appendingPathComponent("文案", isDirectory: true)
                                try Paths.prepare(texts)
                                let name = base + ".txt"
                                try write(text + "\n", name, in: texts)
                                combined += "【\(item.date)】 \(item.file)\n\(text)\n\n"
                                path = "文案/" + name
                                status = "已识别"
                                report.texts += 1
                            }
                        case .image:
                            if m.crop == nil && !whole {
                                report.unframed += 1
                                status = "等待框选"
                            } else {
                                let images = dir.appendingPathComponent("图片", isDirectory: true)
                                try Paths.prepare(images)
                                let data = try index.data(key)
                                let name = m.crop == nil ? item.file : base + "_框选.png"
                                let result = try m.crop.map { try Imaging.cutPNG(data, cut: $0) } ?? data
                                try result.write(to: images.appendingPathComponent(name), options: .withoutOverwriting)
                                path = "图片/" + name
                                status = m.crop == nil ? "整张副本" : "已框选"
                                report.images += 1
                            }
                        case .later, .trash: break
                        }
                    } catch {
                        report.failed += 1
                        status = "失败，需核对副本"
                    }
                }
                let row = [item.file, item.date, item.favorite ? "是" : "否", item.edited ? "是" : "否",
                           m?.action.title ?? "未选择", m?.crop == nil ? "否" : "是", status, path]
                csv += row.map(csvCell).joined(separator: ",") + "\r\n"
            }
            progress(i + 1, items.count)
        }
        try write(csv, "分拣清单.csv", in: dir)
        if !combined.isEmpty { try write(combined, "文案汇总.txt", in: dir) }
        return report
    }
}

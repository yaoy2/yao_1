import Foundation

enum Action: String, Codable {
    case text, image, both, later, trash
    var wantsText: Bool { self == .text || self == .both }
    var wantsImage: Bool { self == .image || self == .both }

    var title: String {
        switch self {
        case .text: "提取文案"
        case .image: "提取图片"
        case .both: "图文都留"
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
    // Older records used crop for whichever single task was selected. In
    // dual mode crop is the image region and textCrop is independent.
    var textCrop: Cut?
    var previousTextCrop: Cut?

    var readingArea: Cut? { action == .text ? crop : textCrop }
    var pictureArea: Cut? { action.wantsImage ? crop : nil }

    var restored: Mark? {
        guard action == .trash, let prior = previousAction, prior != .trash else { return nil }
        return Mark(action: prior, sha: sha, crop: previousCrop, textCrop: previousTextCrop)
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
        var protected = Set<String>()
        for name in ["initial-hearts.json", "after-hearts.json"] {
            let url = Paths.support.appendingPathComponent(name)
            if Paths.fm.fileExists(atPath: url.path) {
                let ids: [String] = try loadJSON(url)
                protected.formUnion(ids)
            }
        }
        let folder = Paths.shots
        let files = Set(try Paths.fm.contentsOfDirectory(atPath: folder.path))
        var available = [String: Record]()
        var visible = [Card]()
        for shot in manifest {
            guard let rec = saved[shot.key], rec.belongs(to: shot), files.contains(rec.file) else { continue }
            guard available[shot.key] == nil else { throw ScreenError("截图索引有重复标识。") }
            available[shot.key] = rec
            let hint = hints[shot.key].flatMap { $0.sha == rec.sha ? $0 : nil }
            visible.append(Card(key: shot.key, date: shot.date, file: rec.file,
                                favorite: shot.favorite || protected.contains(shot.id),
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

    mutating func mark(_ ids: [String], action: Action?, crop: Cut?, reset: Bool,
                       index: LibraryIndex, forText: Bool = false) throws {
        guard !ids.isEmpty, ids.count == Set(ids).count else { throw ScreenError("请选择有效截图。") }
        if crop != nil {
            guard action == .text || action == .image || action == .both else { throw ScreenError("请指定提取方式。") }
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
                                   previousAction: state[id]?.action, previousCrop: state[id]?.crop,
                                   previousTextCrop: state[id]?.textCrop)
            } else if let action {
                let old = state[id]
                let prior = old?.action == .trash ? old?.restored : old
                var image = prior?.pictureArea
                var text = prior?.readingArea
                if crop != nil || reset {
                    if action == .text || (action == .both && forText) { text = crop }
                    else { image = crop }
                }
                let area = action == .text ? text : (action.wantsImage ? image : nil)
                updated[id] = Mark(action: action, sha: record.sha, crop: area,
                                   textCrop: action == .both ? text : nil)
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
    let products: Products
    let savedCount: Int
}

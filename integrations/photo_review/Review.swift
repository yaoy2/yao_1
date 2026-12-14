import Foundation

struct Entry: Codable, Identifiable {
    let id: String
    let number: Int
    let name: String
    let bytes: Int64
    let category: String
}

enum Section: String, CaseIterable, Identifiable, Codable {
    case video, exact, possible, similar, picks, movies, shots, photos, keep, pending
    var id: String { rawValue }
    var grouped: Bool { [.video, .exact, .possible, .similar].contains(self) }

    var title: String {
        switch self {
        case .video: "视频待核"
        case .exact: "原件相同"
        case .possible: "照片待核"
        case .similar: "相似照片"
        case .picks: "年度精选"
        case .movies: "全部视频"
        case .shots: "系统截屏"
        case .photos: "全部项目"
        case .keep: "已保留"
        case .pending: "待删除"
        }
    }

    var note: String {
        switch self {
        case .video: "文件规格相同。请分别播放，核对画面和声音。"
        case .exact: "盘点时原始文件哈希一致。请核对相簿、编辑和收藏。"
        case .possible: "预览和大小相同，尚未核实原件。"
        case .similar: "画面相近。请放大检查眼睛、表情和动作。"
        case .picks: "按拍摄日期分散选取的候选照片。"
        case .movies: "按盘点时的文件大小排序，新视频可在全部项目找到。"
        case .shots, .photos: "按拍摄时间倒序。可按报告编号、日期或文件名查找。"
        case .keep: "本机保留标记。取消保留后才可选入待删除。"
        case .pending: "这里只是待删清单。可以随时撤选。"
        }
    }
}

struct Group: Codable {
    let kind: Section
    let members: [String]

    // Only a matched comparison group may offer bulk actions, never a search
    // result or the full photo library.
    static func current(_ scope: Section, index: Int, groups: [[String]], visible: [String]) -> Group? {
        guard scope.grouped, groups.indices.contains(index), visible.count >= 2,
              groups[index] == visible else { return nil }
        return Group(kind: scope, members: visible)
    }
}

struct Catalog: Codable {
    let items: [Entry]
    let groups: [Group]
    let picks: [String]

    static let folder = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("YaoPhotoDesk", isDirectory: true)

    static func load() throws -> Catalog {
        let url = folder.appendingPathComponent("Catalog.json")
        guard FileManager.default.fileExists(atPath: url.path) else {
            return Catalog(items: [], groups: [], picks: [])
        }
        let result = try JSONDecoder().decode(Catalog.self, from: Data(contentsOf: url))
        let ids = Set(result.items.map(\.id))
        var seen = Set<String>()
        guard ids.count == result.items.count, !ids.contains(""),
              Set(result.items.map(\.number)).count == result.items.count,
              result.picks.allSatisfy(ids.contains), Set(result.picks).count == result.picks.count,
              result.groups.allSatisfy({ group in
                  group.kind.grouped && group.members.count >= 2 &&
                  group.members.allSatisfy { ids.contains($0) && seen.insert($0).inserted }
              }) else { throw ReviewError("本机索引不完整，请重新核对盘点记录。") }
        return result
    }
}

struct ReviewError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

// This revision is captured from PhotoKit, never from a file name or report number.
struct Revision: Codable, Equatable {
    let id: String
    let modified: Date?
    let created: Date?
    let media: Int
    let width: Int
    let height: Int
    let duration: Double
    let favorite: Bool
    let edited: Bool
    let live: Bool
    let albumIDs: [String]
    let resources: [String]
}

struct Decisions: Codable, Equatable {
    var kept = Set<String>()
    var pending = [String: Revision]()

    mutating func toggleKeep(_ id: String) {
        if kept.remove(id) == nil {
            pending[id] = nil
            kept.insert(id)
        }
    }

    mutating func select(_ revision: Revision) throws {
        guard !kept.contains(revision.id) else { throw ReviewError("请先取消这项的保留标记。") }
        pending[revision.id] = revision
    }

    // Nil means this asset is protected. Throwing aborts the entire edit.
    func adding(_ ids: [String], checked: (String) throws -> Revision?) throws -> Decisions {
        var next = self
        for id in ids where !kept.contains(id) && next.pending[id] == nil {
            guard let revision = try checked(id) else { continue }
            guard revision.id == id else { throw ReviewError("图库标识不匹配，已停止选择。") }
            try next.select(revision)
        }
        return next
    }

    func removing(_ ids: [String]) -> Decisions {
        var next = self
        for id in ids { next.pending[id] = nil }
        return next
    }

    func plan() throws -> [Revision] {
        guard !pending.isEmpty, kept.isDisjoint(with: pending.keys),
              pending.allSatisfy({ $0.key == $0.value.id && !$0.key.isEmpty }) else {
            throw ReviewError("待删清单为空或保留标记冲突。")
        }
        return pending.values.sorted { $0.id < $1.id }
    }

    // All or nothing. The submitted snapshot, current choices and freshly
    // fetched resources must agree before the PhotoKit write is allowed.
    func validate(_ approved: [Revision], live: [Revision]) throws {
        let choices = try plan()
        guard choices == approved, live.sorted(by: { $0.id < $1.id }) == choices else {
            throw ReviewError("清单、原件或相簿有变化。已停止整批操作，请刷新并重新选择变化的项目。")
        }
    }

    static func read(from url: URL) throws -> Decisions {
        guard FileManager.default.fileExists(atPath: url.path) else { return Decisions() }
        let data = try JSONDecoder().decode(Decisions.self, from: Data(contentsOf: url))
        if !data.pending.isEmpty { _ = try data.plan() }
        return data
    }

    func save(to url: URL) throws {
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(),
                                                withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        try JSONEncoder().encode(self).write(to: url, options: .atomic)
    }
}

func fileSize(_ n: Int64) -> String {
    guard n > 0 else { return "大小未知" }
    if n >= 1_000_000_000 { return String(format: "%.2f GB", Double(n) / 1e9) }
    if n >= 1_000_000 { return String(format: "%.2f MB", Double(n) / 1e6) }
    return String(format: "%.1f KB", Double(n) / 1e3)
}

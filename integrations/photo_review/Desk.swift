import AppKit
import Photos
import SwiftUI

@MainActor
final class Desk: ObservableObject {
    @Published private(set) var library = Library()
    @Published private(set) var choices = Decisions()
    @Published private(set) var scope = Section.video
    @Published private(set) var group = 0
    @Published private(set) var visible = [String]()
    @Published private(set) var current: String?
    @Published private(set) var pinned: String?
    @Published private(set) var busy = false
    @Published private(set) var ready = false
    @Published private(set) var needsAccess = false
    @Published private(set) var generation = 0
    @Published var search = ""
    @Published var notice = ""
    @Published var error: String?
    @Published var reviewing = false
    @Published var multiSelect = false
    @Published var approved: [Revision]?
    private var cache = [String: AssetInfo]()
    private let saved = Catalog.folder.appendingPathComponent("Choices.json")

    func refresh() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        var status = PHPhotoLibrary.authorizationStatus(for: .readWrite)
        if status == .notDetermined {
            status = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
        }
        needsAccess = status != .authorized && status != .limited
        guard !needsAccess else {
            library = Library()
            ready = false
            return
        }
        do {
            let first = !ready
            let result = try await Task.detached(priority: .userInitiated) { try Library.fetch() }.value
            let marks = try Decisions.read(from: saved)
            choices = marks
            cache.removeAll()
            library = result
            ready = true
            generation += 1
            if first && count(.video) == 0 { scope = .photos }
            group = min(group, max(0, count(scope) - 1))
            rebuild()
        } catch {
            self.error = "载入失败，已停止操作。\n\(error.localizedDescription)"
            ready = false
        }
    }

    func info(_ id: String) -> AssetInfo? {
        if let value = cache[id] { return value }
        guard let asset = library.assets[id] else { return nil }
        let result = AssetInfo(asset, entry: library.entries[id])
        if cache.count > 300 { cache.removeAll() }
        cache[id] = result
        return result
    }

    private func ordered(_ lhs: String, _ rhs: String) -> Bool {
        let a = number(lhs), b = number(rhs)
        return a == b ? lhs < rhs : a < b
    }
    var pending: [String] { choices.pending.keys.sorted(by: ordered) }
    func number(_ id: String) -> Int { library.entries[id]?.number ?? Int.max }
    func code(_ id: String) -> String {
        library.entries[id].map { "#\($0.number)" } ?? String(id.prefix(8))
    }

    func count(_ section: Section) -> Int {
        switch section {
        case .pending: return choices.pending.count
        case .keep: return choices.kept.count
        default:
            let groups = library.sections[section] ?? []
            return section.grouped ? groups.count : groups.first?.count ?? 0
        }
    }

    func navigate(_ section: Section, group index: Int = 0) {
        guard !busy else { return }
        if scope != section { multiSelect = false }
        scope = section
        search = ""
        group = max(0, min(index, count(section) - 1))
        pinned = nil
        current = nil
        notice = ""
        rebuild()
    }

    func rebuild() {
        switch scope {
        case .pending: visible = pending
        case .keep: visible = choices.kept.sorted(by: ordered)
        default:
            let groups = library.sections[scope] ?? []
            visible = groups.indices.contains(group) ? groups[group] : []
        }
        let q = search.trimmingCharacters(in: .whitespacesAndNewlines)
        if !q.isEmpty && !scope.grouped {
            visible = visible.filter { id in
                if q.hasPrefix("#") { return code(id) == q }
                let entry = library.entries[id]
                return code(id).contains(q) || entry?.name.localizedCaseInsensitiveContains(q) == true ||
                    entry?.category.localizedCaseInsensitiveContains(q) == true ||
                    library.assets[id].map { Library.time($0).contains(q) } == true
            }
        }
        if let pin = pinned, !visible.contains(pin) || visible.count < 2 { pinned = nil }
        if current == nil || !visible.contains(current ?? "") || current == pinned {
            current = visible.first { $0 != pinned }
        }
    }

    func focus(_ id: String) {
        guard visible.contains(id) else { return }
        if pinned == id { pinned = current }
        current = id
    }

    func move(_ delta: Int) {
        guard let current, let start = visible.firstIndex(of: current) else { return }
        var offset = start + delta
        if visible.indices.contains(offset), visible[offset] == pinned { offset += delta }
        if visible.indices.contains(offset) { self.current = visible[offset] }
    }

    func pin() {
        if pinned != nil { pinned = nil; return }
        guard let id = current, let i = visible.firstIndex(of: id), visible.count > 1 else { return }
        pinned = id
        current = visible[(i + 1) % visible.count]
    }

    private func save(_ changes: Decisions) {
        do {
            try changes.save(to: saved)
            choices = changes
            notice = ""
            if scope == .keep || scope == .pending { rebuild() }
        } catch {
            self.error = "标记没有保存，原有清单未更改。\n\(error.localizedDescription)"
        }
    }

    func keep(_ id: String) {
        guard !busy else { return }
        var changed = choices
        changed.toggleKeep(id)
        save(changed)
    }

    var currentGroup: Group? {
        Group.current(scope, index: group, groups: library.sections[scope] ?? [], visible: visible)
    }

    func selectGroup() {
        guard !busy, let currentGroup else { return }
        addToPending(currentGroup.members)
    }

    func deselectGroup() {
        guard !busy, let currentGroup else { return }
        save(choices.removing(currentGroup.members))
    }

    func toggleDelete(_ id: String) {
        guard !busy else { return }
        if choices.pending[id] != nil {
            save(choices.removing([id]))
        } else if !choices.kept.contains(id) {
            addToPending([id])
        }
    }

    private func addToPending(_ ids: [String]) {
        let fresh = Library.fresh(ids)
        var blocked = 0
        do {
            let changed = try choices.adding(ids) { id in
                guard let displayed = info(id), let asset = fresh[id] else {
                    throw ReviewError("找不到 \(code(id)) 的原件，请刷新图库。")
                }
                let item = AssetInfo(asset, entry: displayed.entry)
                if let reason = item.blocked {
                    if ids.count == 1 { throw ReviewError(reason) }
                    blocked += 1
                    return nil
                }
                guard displayed.revision == item.revision else {
                    throw ReviewError("\(code(id)) 已发生变化，本次未加入待删。请刷新后重新辨认。")
                }
                return item.revision
            }
            if changed != choices { save(changed) }
            if blocked > 0 { notice = "已跳过 \(blocked) 个连拍或不可删除项目。" }
        } catch { self.error = error.localizedDescription }
    }

    func clearPending() {
        guard !busy else { return }
        var changed = choices
        changed.pending.removeAll()
        save(changed)
    }

    var wholeGroups: Int {
        let selected = Set(choices.pending.keys)
        return Set(selected.compactMap { library.groupForID[$0] }.filter {
            selected.isSuperset(of: $0)
        }).count
    }

    func prepare() async {
        guard !busy, reviewing else { return }
        busy = true
        defer { busy = false }
        do {
            let selected = try choices.plan()
            let marks = choices
            try await Task.detached { _ = try Library.verify(selected, choices: marks) }.value
            if reviewing && choices == marks { approved = selected }
        } catch { self.error = error.localizedDescription }
    }

    // Called only from the destructive button in the final confirmation.
    func commit(_ confirmed: [Revision]) async {
        guard reviewing, !busy else { return }
        busy = true
        approved = nil
        do {
            let snapshot = choices
            let path = saved
            try await Task.detached(priority: .userInitiated) {
                guard try Decisions.read(from: path) == snapshot else {
                    throw ReviewError("本机选择记录已改变，请刷新后重新核对。")
                }
                let targets = try Library.verify(confirmed, choices: snapshot)
                #if !REVIEW_TEST
                try await PHPhotoLibrary.shared().performChanges {
                    PHAssetChangeRequest.deleteAssets(targets as NSArray)
                }
                #else
                throw ReviewError("测试模式禁止写入图库。")
                #endif
            }.value
        } catch {
            busy = false
            self.error = "未完成删除，保留待删清单。\n\(error.localizedDescription)"
            return
        }
        var updated = choices
        for revision in confirmed { updated.pending[revision.id] = nil }
        reviewing = false
        busy = false
        do {
            try updated.save(to: saved)
            choices = updated
        } catch {
            ready = false
            self.error = "图库已完成删除，但本机清单保存失败。请刷新并核对，勿重复提交。"
            return
        }
        notice = "已从图库删除 \(confirmed.count) 项，可在「照片」的「最近删除」中查看。"
        await refresh()
    }
}

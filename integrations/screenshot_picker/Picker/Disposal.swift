import Foundation

// The web view supplies identifiers only. Paths come from the local collector's
// manifest, and must still point to the files shown when the review began.
struct RemovalPlan {
    let records: [Record]

    init(ids: [String], index: LibraryIndex, marks: [String: Mark]) throws {
        guard !ids.isEmpty, Set(ids).count == ids.count else {
            throw ScreenError("请选择待删除的截图，不能重复选择。")
        }
        records = try ids.map { id in
            let record = try index.record(id)
            guard !index.favorites.contains(id), let mark = marks[id], mark.action == .trash,
                  mark.sha == record.sha else {
                throw ScreenError("有截图已收藏、已撤选或发生变化，请重新核对。")
            }
            return record
        }
    }

    func check(index: LibraryIndex, marks: [String: Mark]) throws {
        let current = try RemovalPlan(ids: records.map(\.key), index: index, marks: marks)
        guard current.records == records else { throw ScreenError("归集记录已变化，请重新核对。") }
    }

    struct Result {
        var moved = [String]()
        var failed = [String]()
    }

    private func validateFolders() throws {
        for folder in [Paths.root, Paths.shots] {
            let meta = try folder.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
            guard meta.isDirectory == true, meta.isSymbolicLink != true else {
                throw ScreenError("截图文件夹已改变，请重新核对。")
            }
        }
    }

    func move(choices: Choices) throws -> Result {
        try validateFolders()
        let fresh = try LibraryIndex()
        try choices.checkDisk()
        try check(index: fresh, marks: choices.state)
        // Validate the entire scope first. Check file identity again immediately
        // before moving each item. No fallback to permanent removal.
        let checked = try records.map { record -> (URL, [FileAttributeKey: Any]) in
            let path = Paths.shots.appendingPathComponent(record.file)
            let attributes = try Paths.fm.attributesOfItem(atPath: path.path)
            try autoreleasepool { _ = try fresh.data(record.key) }
            return (path, attributes)
        }
        try choices.checkDisk()
        var result = Result()
        for (record, pair) in zip(records, checked) {
            let (path, before) = pair
            do {
                try validateFolders()
                let now = try Paths.fm.attributesOfItem(atPath: path.path)
                let fields: [FileAttributeKey] = [.systemNumber, .systemFileNumber, .size, .modificationDate]
                guard now[.type] as? FileAttributeType == .typeRegular, fields.allSatisfy({ key in
                    guard let old = before[key] as? NSObject, let current = now[key] as? NSObject else { return false }
                    return old.isEqual(current)
                }) else { throw ScreenError("文件已变化。") }
                #if SCREEN_FIXTURE
                let bin = Paths.base.appendingPathComponent("test-trash")
                try Paths.prepare(bin)
                try Paths.fm.moveItem(at: path, to: bin.appendingPathComponent(record.file))
                #else
                try Paths.fm.trashItem(at: path, resultingItemURL: nil)
                #endif
                result.moved.append(record.key)
            } catch {
                result.failed.append(record.key)
            }
        }
        return result
    }
}

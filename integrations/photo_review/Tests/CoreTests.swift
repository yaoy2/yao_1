import Foundation

private func item(_ id: String, album: String = "work", edited: Bool = false) -> Revision {
    Revision(id: id, modified: Date(timeIntervalSince1970: 1_600_000_000.123),
             created: nil, media: 2, width: 1920, height: 1080, duration: 6.25,
             favorite: false, edited: edited, live: false, albumIDs: [album],
             resources: ["2:1920x1080:50000:same.mov"])
}

private func expectFailure(_ action: () throws -> Void) {
    do { try action(); fatalError("Expected the request to be rejected") } catch {}
}

@main
struct Tests {
    static func testBatch() throws {
        let records = ["a", "b", "c", "d", "outside"].map { item($0) }
        let members = ["a", "b", "c", "d"]
        let groups = [members, ["other", "outside"]]
        for scope in Section.allCases {
            let group = Group.current(scope, index: 0, groups: groups, visible: members)
            precondition((group != nil) == [.video, .exact, .possible, .similar].contains(scope))
        }
        precondition(Group.current(.video, index: 0, groups: groups, visible: groups[1]) == nil)
        precondition(Group.current(.video, index: 2, groups: groups, visible: members) == nil)

        var initial = Decisions()
        initial.toggleKeep("a")
        try initial.select(records[1])
        try initial.select(records[4])
        var checked = [String]()
        let result = try initial.adding(members) { id in
            checked.append(id)
            return id == "d" ? nil : item(id)
        }
        precondition(checked == ["c", "d"])
        precondition(result.kept == ["a"] && Set(result.pending.keys) == ["b", "c", "outside"])
        let cleared = result.removing(members)
        precondition(cleared.kept == ["a"] && Set(cleared.pending.keys) == ["outside"])
        let single = result.removing(["c"])
        precondition(single == initial)

        let all = try Decisions().adding(members) { item($0) }
        let plan = try all.plan()
        try all.validate(plan, live: Array(records.prefix(4)))
        precondition(all.removing(members) == Decisions())
        let repeated = try all.adding(members) { _ in fatalError("Must not replace an existing selection") }
        precondition(repeated == all)
        expectFailure { _ = try initial.adding(members) { _ in item("outside") } }
        expectFailure {
            _ = try initial.adding(members) { id in
                if id == "d" { throw ReviewError("Changed") }
                return item(id)
            }
        }
        precondition(Set(initial.pending.keys) == ["b", "outside"])
        print("PASS — local group scope, multi-select, protected items, batch rollback, group deselection")
    }

    static func main() throws {
        try testBatch()
        let a = item("one"), b = item("two"), c = item("three")
        var state = Decisions()
        expectFailure { _ = try state.plan() }
        state.toggleKeep(a.id)
        expectFailure { try state.select(a) }
        try state.select(b)
        try state.select(c)
        let approved = try state.plan()
        precondition(approved.map(\.id) == ["three", "two"])
        try state.validate(approved, live: [b, c])
        // A same-name unselected file must never substitute for a selected identifier.
        expectFailure { try state.validate(approved, live: [a, b]) }
        expectFailure { try state.validate(approved, live: [b, b]) }
        expectFailure { try state.validate(approved, live: [b]) }
        expectFailure { try state.validate(approved, live: [a, b, c]) }
        expectFailure { try state.validate(approved, live: [item(b.id, album: "other"), c]) }
        expectFailure { try state.validate(approved, live: [b, item(c.id, edited: true)]) }
        expectFailure { try state.validate([b], live: [b, c]) }

        let tmp = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString).appendingPathComponent("test.json")
        try state.save(to: tmp)
        let loaded = try Decisions.read(from: tmp)
        precondition(loaded == state)
        try loaded.validate(approved, live: [b, c])
        state.toggleKeep(b.id)
        precondition(state.kept.contains(b.id) && state.pending[b.id] == nil)
        expectFailure { try state.validate(approved, live: approved) }
        state.toggleKeep(b.id)
        precondition(!state.kept.contains(b.id) && state.pending[b.id] == nil)
        state.pending[c.id] = a
        expectFailure { _ = try state.plan() }
        var invalid = loaded
        invalid.kept.insert(c.id)
        expectFailure { _ = try invalid.plan() }
        print("PASS — exact selection, changed/missing originals, keep, cancellation, local persistence")
    }
}

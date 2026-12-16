import AppKit
import Foundation

private func picture(_ i: Int, width: Int = 540, height: Int = 1000) throws -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height, bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                               bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    defer { NSGraphicsContext.restoreGraphicsState() }
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let context = NSGraphicsContext.current!.cgContext
    let colors: [NSColor] = [.systemBlue, .systemIndigo, .systemTeal, .systemOrange, .systemPurple, .systemPink]
    let color = colors[i % colors.count]
    context.setFillColor(NSColor.white.cgColor)
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    context.setFillColor(color.cgColor)
    context.fill(CGRect(x: 0, y: height-320, width: width, height: 320))
    context.setFillColor(NSColor.black.cgColor)
    context.fill(CGRect(x: 0, y: 0, width: width, height: 46))
    let lines = ["SCREEN \(i)", "提取文案", "HELLO 2026", "示例图片", "REVIEW", "文字识别"]
    for (n, line) in lines.enumerated() {
        let attr: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: n < 2 ? 48 : 42, weight: .bold),
            .foregroundColor: n < 2 ? NSColor.white : NSColor.black
        ]
        (line as NSString).draw(at: CGPoint(x: 44, y: height - 160 - n*137), withAttributes: attr)
    }
    return rep.representation(using: .png, properties: [:])!
}

private func expectFailure(_ block: () throws -> Void) {
    do { try block(); fatalError("An invalid operation succeeded") } catch {}
}

private func longScreenshot() throws -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 720, pixelsHigh: 5140, bitsPerSample: 8,
                              samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                              bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    defer { NSGraphicsContext.restoreGraphicsState() }
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    NSColor.white.setFill()
    NSBezierPath(rect: CGRect(x: 0, y: 0, width: 720, height: 5140)).fill()
    for (offset, label) in [(180, "FIRST"), (2242, "SECOND"), (4512, "THIRD"), (4960, "LAST")] {
        (label as NSString).draw(at: NSPoint(x: 80, y: 5140-offset-60),
                                 withAttributes: [.font: NSFont.systemFont(ofSize: 66, weight: .bold),
                                                  .foregroundColor: NSColor.black])
    }
    return rep.representation(using: .png, properties: [:])!
}

@main
struct CoreTests {
    static func testRemoval(_ index: LibraryIndex, _ keys: [String], _ cut: Cut) throws {
        let a = keys[0], red = keys[1], b = keys[2], untouched = keys[3]
        let store = Paths.support.appendingPathComponent("trash-test.json")
        var choices = try Choices(url: store)
        try choices.mark([a, red], action: .image, crop: cut, reset: false, index: index)
        let original = choices.state
        try choices.mark([a, red, b], action: .trash, crop: nil, reset: false, index: index)
        precondition(choices.state[red] == original[red])
        precondition(choices.state[a]?.action == .trash && choices.state[b]?.action == .trash)
        let reloaded = try Choices(url: store)
        precondition(choices.state == reloaded.state)
        try choices.mark([a], action: nil, crop: nil, reset: false, index: index)
        precondition(choices.state[a] == original[a])
        _ = try choices.undo()
        precondition(choices.state == reloaded.state)
        let onlyTrash = try Export.run(index, state: choices.state, keys: [a, b], listOnly: false,
                                       cancelled: {false}, progress: {_,_ in })
        precondition(onlyTrash.texts == 0 && onlyTrash.images == 0 && onlyTrash.failed == 0)
        let listing = try String(contentsOf: Paths.results.appendingPathComponent(onlyTrash.directory)
            .appendingPathComponent("分拣清单.csv"), encoding: .utf8)
        precondition(listing.contains("待删除，未执行"))
        for ids in [[], [a, a], [a, untouched], [a, red], ["../outside"]] {
            expectFailure { _ = try RemovalPlan(ids: ids, index: index, marks: choices.state) }
        }
        var forged = choices.state
        forged[red] = Mark(action: .trash, sha: try index.record(red).sha, crop: nil)
        expectFailure { _ = try RemovalPlan(ids: [red], index: index, marks: forged) }
        let batch = try RemovalPlan(ids: [a,b], index: index, marks: choices.state)
        let fileA = Paths.shots.appendingPathComponent(try index.record(a).file)
        let fileB = Paths.shots.appendingPathComponent(try index.record(b).file)
        let bytes = try index.data(b)
        try Data("changed".utf8).write(to: fileB)
        expectFailure { _ = try batch.move(choices: choices) }
        precondition(Paths.fm.fileExists(atPath: fileA.path))
        try bytes.write(to: fileB)
        try choices.mark([b], action: .later, crop: nil, reset: false, index: index)
        expectFailure { _ = try batch.move(choices: reloaded) }
        expectFailure { _ = try batch.move(choices: choices) }
        let one = try RemovalPlan(ids: [a], index: index, marks: choices.state)
        let result = try one.move(choices: choices)
        precondition(result.moved == [a] && result.failed.isEmpty)
        precondition(!Paths.fm.fileExists(atPath: fileA.path) && Paths.fm.fileExists(atPath: fileB.path))
        try choices.finishRemoval(result.moved)
        precondition(choices.state[a] == original[a] && choices.state[b]?.action == .later)
        try Paths.fm.moveItem(at: Paths.base.appendingPathComponent("test-trash/" + fileA.lastPathComponent), to: fileA)
        let restored = try LibraryIndex()
        precondition(restored.cards.count == index.cards.count)
        print("PASS — protected favorites, cancelling, stale selection, changed bytes, scoped mock trash and restore")
    }

    static func testCombined(_ index: LibraryIndex, _ ids: [String]) throws {
        let a = ids[10], b = ids[11], heart = ids[8], waiting = ids[12], trash = ids[13]
        let url = Paths.support.appendingPathComponent("combined.json")
        var choices = try Choices(url: url)
        let text = Cut(x: 0, y: 0.31, w: 1, h: 0.65)
        let image = Cut(x: 0, y: 0, w: 1, h: 0.3)
        try choices.mark([a,heart], action: .text, crop: text, reset: false, index: index)
        try choices.mark([b], action: .image, crop: image, reset: false, index: index)
        try choices.mark([b], action: .both, crop: text, reset: false, index: index, forText: true)
        try choices.mark([waiting], action: .later, crop: nil, reset: false, index: index)
        try choices.mark([trash], action: .trash, crop: nil, reset: false, index: index)
        precondition(choices.state[b]?.readingArea == text && choices.state[b]?.pictureArea == image)
        let old = choices.state
        try choices.mark([b], action: .trash, crop: nil, reset: false, index: index)
        try choices.mark([b], action: nil, crop: nil, reset: false, index: index)
        precondition(old == choices.state)
        let snapshot = try Choices(url: url)
        precondition(snapshot.state == old)
        let keys = [a,b,heart,waiting,trash]
        let summary = try Export.run(index, state: old, keys: keys, listOnly: true,
                                     cleanup: snapshot, cancelled: {false}, progress: {_,_ in})
        precondition(summary.moved == 0 && summary.texts == 0)
        let keep = try Export.run(index, state: old, keys: [a], listOnly: false,
                                  cancelled: {false}, progress: {_,_ in})
        precondition(keep.moved == 0 && keep.texts == 1)
        let artifact = try Products.read().texts[a]!
        let file = try artifact.url()
        let proof = VerifiedText(mark: old[a]!, file: file, sha: artifact.sha)
        let plan = try RemovalPlan(ids: [a], index: index, marks: old, texts: [a: proof])
        expectFailure { _ = try RemovalPlan(ids: [heart], index: index, marks: old, texts: [heart: proof]) }
        expectFailure { _ = try RemovalPlan(ids: [b], index: index, marks: old, texts: [b: proof]) }
        expectFailure { _ = try RemovalPlan(ids: [a,trash], index: index, marks: old, texts: [a: proof]) }
        try Data().write(to: file)
        expectFailure { _ = try plan.move(choices: snapshot) }
        _ = try index.data(a)
        var stopped = false
        let interrupted = try Export.run(index, state: old, keys: [a,b], listOnly: false, cleanup: snapshot,
                                         cancelled: {stopped}, progress: {_,_ in stopped = true})
        precondition(interrupted.cancelled && interrupted.moved == 0)
        let report = try Export.run(index, state: old, keys: keys, listOnly: false, cleanup: snapshot,
                                    cancelled: {false}, progress: {_,_ in})
        guard report.texts == 3 && report.images == 1 && report.movedKeys == [a] && report.failed == 0
        else { throw ScreenError("Unexpected export results: \(report)") }
        for id in [b,heart,waiting,trash] { _ = try index.data(id) }
        let updated = try LibraryIndex()
        precondition(updated.records[a] == nil && snapshot.state[a]?.action == .text)
        let items = try Products.read()
        let savedImage = try items.images[b]!.verified()
        let pic = try Picture(data: savedImage)
        precondition(pic.height == 300 && pic.width == 540)
        _ = try items.texts[a]!.verified()
        _ = try items.texts[heart]!.verified()
        let name = try index.record(a).file
        try Paths.fm.moveItem(at: Paths.base.appendingPathComponent("test-trash/" + name),
                             to: Paths.shots.appendingPathComponent(name))
        let blank = ids[14]
        try choices.mark([blank], action: .text, crop: Cut(x: 0.7, y: 0.92, w: 0.2, h: 0.05),
                         reset: false, index: index)
        let empty = try Export.run(index, state: choices.state, keys: [blank], listOnly: false, cleanup: choices,
                                   cancelled: {false}, progress: {_,_ in})
        precondition(empty.moved == 0 && empty.texts == 0)
        _ = try index.data(blank)
        print("PASS — dual selection, separate regions, persistence, verified text only, list/blank/favorite/cancel safety")
    }

    static func testToolbar() {
        let w = Layout.width
        var px = [UInt8](repeating: 20, count: w * Layout.height)
        func light(_ x: Int, _ y: Int) { px[(787+y)*w+w/2+x] = 255 }
        for i in -6...6 { light(i, 0); light(0, i) }
        precondition(!Layout.matches(px))
        for sign in [-1,1] {
            for t in -16...16 { light(t, sign*13) }
            for t in -13...13 { light(sign*16, t) }
        }
        precondition(!Layout.matches(px), "A plus alone should not count as a video interface")
        for x in [40,115,275,350] { light(x-w/2, 0) }
        precondition(Layout.matches(px))
        precondition(!Layout.matches(Array(px.prefix(128))))
    }

    static func main() throws {
        guard ProcessInfo.processInfo.environment["TEST_ROOT"] != nil else { fatalError("Must use fixture directory") }
        testToolbar()
        umask(0o077)
        try [Paths.support, Paths.root, Paths.shots].forEach { try Paths.prepare($0) }
        for name in ["Screenshot_20250106_120000.png", "截屏2025-04-12.png", "Screen Shot 2024-12-10.jpg"] {
            precondition(Shot.isScreenshotName(name))
        }
        for name in ["IMG_1970.PNG", "Notes20191215.jpg", "截图大纲.jpg", "my screenshot 2025-01-02.jpg"] {
            precondition(!Shot.isScreenshotName(name))
        }
        let top = Cut(x: 0, y: 0, w: 1, h: 0.10)
        let full = try picture(0)
        let sample = try Imaging.cutPNG(full, cut: top)
        let rep = NSBitmapImageRep(data: sample)!
        precondition(rep.pixelsWide == 540 && rep.pixelsHigh == 100)
        let color = rep.colorAt(x: 22, y: 52)!.usingColorSpace(.deviceRGB)!
        precondition(color.blueComponent > 0.5 && color.redComponent < 0.45, "Wrong crop origin")
        expectFailure { _ = try Cut(x: 0.8, y: 0.2, w: 0.4, h: 0.1).pixels(100, 100) }
        expectFailure { _ = try Cut(x: 0, y: -0.1, w: 0.1, h: 0.1).pixels(100, 100) }
        expectFailure { _ = try Cut(x: 0, y: 0, w: 0, h: 0.1).pixels(100, 100) }
        precondition(csvCell("=2*3").contains("'="))
        let names = ["关注 推荐", "首页  朋友 消息 我"]
        let detected = names.enumerated().map { n, value in
            Line(value: value, box: CGRect(x: 0.1, y: n==0 ? 0.07 : 0.93, width: 0.4, height: 0.03))
        }
        let video = Hint(key: "foo", sha: "bar", lines: detected)
        precondition(video.douyin)
        var all = [Shot]()
        var records = Data(), hints = Data()
        let encoder = JSONEncoder()
        let fmt = DateFormatter()
        fmt.dateFormat = "yyyy-MM-dd HH:mm:ss"; fmt.timeZone = TimeZone(identifier: "Asia/Shanghai")
        for i in 0..<62 {
            let wide = i == 6
            let img = try picture(i, width: wide ? 800 : 540)
            let item = Shot(id: digest("fixture-\(i)"),
                            date: fmt.string(from: Date().addingTimeInterval(-Double(i<60 ? 86400*i : 86400*950))),
                            favorite: i%7 == 1, edited: i%9 == 1, source: "system",
                            width: wide ? 800 : 540, height: 1000, expected: Int64(img.count), version: "00000001")
            let r = try writeCopy(img, shot: item, folder: Paths.shots)
            if i == 0 {
                let second = try writeCopy(img, shot: item, folder: Paths.shots)
                precondition(second.file == r.file)
                var other = img
                other[other.count/2] ^= 1
                expectFailure { _ = try writeCopy(other, shot: item, folder: Paths.shots) }
                let after = try regularData(Paths.shots.appendingPathComponent(r.file))
                precondition(after == img)
            }
            all.append(item)
            records.append(try encoder.encode(r))
            records.append(10)
            let fixture = Line(value: String(repeating: "文", count: i%3==0 ? 140 : 42), box: CGRect(x: 0.1, y: 0.3, width: 0.4, height: 0.11))
            let labels = (i%3==2 ? [] : [fixture]) + (i%5==0 ? detected : [])
            hints.append(try encoder.encode(Hint(key: item.key, sha: r.sha, lines: labels)))
            hints.append(10)
        }
        try saveJSON(all, to: Paths.manifest)
        try records.write(to: Paths.history)
        try hints.write(to: Hint.url)
        let index = try LibraryIndex()
        precondition(index.cards.count == 62)
        precondition(index.cards.filter { $0.date >= index.since }.count == 60)
        precondition(index.cards.filter(\.favorite).count == 9)
        let ids = all.map(\.key)
        try testRemoval(index, ids, top)
        let url = Paths.support.appendingPathComponent("test-labels.json")
        var choices = try Choices(url: url)
        try choices.mark([ids[0]], action: .text, crop: nil, reset: false, index: index)
        try choices.mark([ids[1],ids[2]], action: .image, crop: top, reset: false, index: index)
        try choices.mark([ids[3]], action: .later, crop: nil, reset: false, index: index)
        try choices.mark([ids[4]], action: .image, crop: nil, reset: false, index: index)
        let saved = choices.state
        expectFailure { try choices.mark([ids[2], ids[6]], action: .image, crop: top, reset: false, index: index) }
        expectFailure { try choices.mark([ids[2], "outside"], action: .text, crop: nil, reset: false, index: index) }
        precondition(choices.state == saved)
        let reopened = try Choices(url: url)
        precondition(reopened.state == saved)
        try choices.mark([ids[1],ids[2]], action: .later, crop: nil, reset: false, index: index)
        _ = try choices.undo()
        precondition(choices.state == saved)
        let report = try Export.run(index, state: saved, keys: Array(ids.prefix(6)), listOnly: false,
                                    cancelled: {false}, progress: { _,_ in })
        precondition(report.texts == 1 && report.images == 2 && report.unframed == 1 && report.failed == 0)
        let folder = Paths.results.appendingPathComponent(report.directory)
        let text = try String(contentsOf: folder.appendingPathComponent("文案汇总.txt"), encoding: .utf8)
        precondition(text.contains("2026") && text.contains("文案"), "OCR did not preserve test text")
        let long = try longScreenshot()
        let lines = try OCR.text(long).uppercased().split(separator: "\n")
        precondition(lines == ["FIRST", "SECOND", "THIRD", "LAST"], "Long OCR clipped or repeated a line")
        let region = try OCR.text(long, cut: Cut(x: 0, y: 0.8, w: 1, h: 0.2))
        precondition(region.uppercased().split(separator: "\n") == ["THIRD", "LAST"])
        let originalAfter = try index.data(ids[0])
        precondition(originalAfter == full)
        let csv = try String(contentsOf: folder.appendingPathComponent("分拣清单.csv"), encoding: .utf8)
        precondition(csv.contains("暂不处理") && csv.contains("是") && csv.contains("已列入待修复"))
        let again = try Export.run(index, state: saved, keys: [ids[4]], listOnly: false,
                                   cancelled: {false}, progress: { _,_ in })
        precondition(again.images == 0 && again.unframed == 1 && again.directory != report.directory)
        let jobs = try String(contentsOf: Paths.results.appendingPathComponent(again.directory)
            .appendingPathComponent("待修复图片.txt"), encoding: .utf8)
        precondition(jobs.contains(index.cards[4].file) && !jobs.contains(index.cards[0].file))
        let cancelled = try Export.run(index, state: saved, keys: ids, listOnly: false,
                                       cancelled: {true}, progress: { _,_ in fatalError() })
        precondition(cancelled.cancelled && cancelled.images == 0 && cancelled.texts == 0)
        try testCombined(index, ids)
        // UI tests use the same synthetic sources but start without prior exports.
        try Products().save()
        print("PASS — screenshot names, crop geometry, copy hash, grouping, hearts, undo, Chinese OCR, export exclusions")
    }
}

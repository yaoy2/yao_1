import AppKit
import Photos
import UserNotifications
import Vision

// 用法：WorkAlbum [run|preview|score <编号文件> <输出文件>]。只向相簿添加，不删除、不移动、不联网。
let home = FileManager.default.homeDirectoryForCurrentUser.path.components(separatedBy: "/Library/Containers/")[0]
let folder = URL(fileURLWithPath: home + "/Library/Application Support/WorkAlbum")
let mode = CommandLine.arguments.dropFirst().first { !$0.hasPrefix("-") } ?? "run"

func log(_ s: String) {
    let line = ISO8601DateFormatter.string(from: Date(), timeZone: .current, formatOptions: .withInternetDateTime) + " [\(mode)] " + s + "\n"
    let url = folder.appendingPathComponent("history.log")
    if let h = try? FileHandle(forWritingTo: url) { h.seekToEndOfFile(); h.write(Data(line.utf8)); try? h.close() }
    else { try? Data(line.utf8).write(to: url) }
}
func fail(_ s: String) -> Never { log("失败：" + s); exit(1) }

func feature(_ a: PHAsset) -> [Float]? {
    let o = PHImageRequestOptions()
    o.isSynchronous = true; o.isNetworkAccessAllowed = false; o.deliveryMode = .highQualityFormat; o.resizeMode = .exact
    var image: CGImage?
    PHImageManager.default().requestImage(for: a, targetSize: CGSize(width: 360, height: 360), contentMode: .aspectFit, options: o) { i, _ in
        image = i?.cgImage(forProposedRect: nil, context: nil, hints: nil)
    }
    guard let image else { return nil }
    let r = VNGenerateImageFeaturePrintRequest()
    r.revision = VNGenerateImageFeaturePrintRequestRevision2; r.imageCropAndScaleOption = .scaleFill
    guard (try? VNImageRequestHandler(cgImage: image).perform([r])) != nil, let v = r.results?.first, v.elementType == .float else { return nil }
    return normalized(v.data.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) })
}
func features(_ list: [PHAsset]) -> [String: [Float]] {
    var out = [String: [Float]](); let lock = NSLock()
    DispatchQueue.concurrentPerform(iterations: list.count) { i in autoreleasepool {
        if let f = feature(list[i]) { lock.lock(); out[list[i].localIdentifier] = f; lock.unlock() }
    } }
    return out
}
func shot(_ a: PHAsset) -> Shot {
    Shot(id: a.localIdentifier, time: a.creationDate ?? .distantPast, lat: a.location?.coordinate.latitude, lon: a.location?.coordinate.longitude)
}
func all(_ r: PHFetchResult<PHAsset>) -> [PHAsset] { var v = [PHAsset](); r.enumerateObjects { a, _, _ in v.append(a) }; return v }

func notify(_ text: String) {
    let center = UNUserNotificationCenter.current(), wait = DispatchSemaphore(value: 0)
    center.requestAuthorization(options: [.alert]) { ok, _ in
        guard ok else { wait.signal(); return }
        let c = UNMutableNotificationContent(); c.title = "工作相簿"; c.body = text
        center.add(UNNotificationRequest(identifier: UUID().uuidString, content: c, trigger: nil)) { _ in wait.signal() }
    }
    _ = wait.wait(timeout: .now() + 60)
}

func work() {
    guard let u = Bundle.main.url(forResource: "model", withExtension: "json"), let m = try? JSONDecoder().decode(Model.self, from: Data(contentsOf: u)) else { fail("读不到模型") }
    let c = m.settings, stateURL = folder.appendingPathComponent("state.json")
    let options = PHFetchOptions(); options.includeAssetSourceTypes = [.typeUserLibrary]

    if mode == "score" {
        let a = CommandLine.arguments, ids = ((try? String(contentsOfFile: a[2], encoding: .utf8)) ?? "").split(separator: "\n").map(String.init)
        let list = all(PHAsset.fetchAssets(withLocalIdentifiers: ids, options: options)), f = features(list)
        let lines = list.compactMap { x in f[x.localIdentifier].map { "\(x.localIdentifier)\t\(probability($0, atWork: inside(shot(x), c.work), m))" } }
        try? lines.joined(separator: "\n").write(toFile: a[3], atomically: true, encoding: .utf8); log("核对 \(lines.count)/\(ids.count)"); return
    }

    guard var state = try? JSONDecoder().decode(State.self, from: Data(contentsOf: stateURL)) else { fail("读不到记录，未改动相簿") }
    let named = PHFetchOptions(); named.predicate = NSPredicate(format: "title = %@", c.album)
    let albums = PHAssetCollection.fetchAssetCollections(with: .album, subtype: .albumRegular, options: named)
    guard albums.count == 1, let album = albums.firstObject else { fail("名为「\(c.album)」的相簿有 \(albums.count) 个，未改动") }

    let library = all(PHAsset.fetchAssets(with: options)), byID = Dictionary(library.map { ($0.localIdentifier, $0) }, uniquingKeysWith: { a, _ in a })
    let current = Set(all(PHAsset.fetchAssets(in: album, options: nil)).map(\.localIdentifier))
    // 只有仍可见、却不在相簿里的，才算用户移出；被隐藏或删除的不算。
    let removed = state.album.subtracting(current).filter { byID[$0] != nil }, manual = current.subtracting(state.album)
    let learned = features((Array(removed) + Array(manual)).compactMap { byID[$0] })
    let changed = removed.union(manual)
    state.examples.removeAll { changed.contains($0.id) }
    state.examples += learned.map { Example(id: $0.key, keep: manual.contains($0.key), feature: $0.value) }
    state.seen.formUnion(current); state.unsure.subtract(current)

    let fresh = library.filter { !state.seen.contains($0.localIdentifier) && !$0.isHidden && !$0.mediaSubtypes.contains(.photoScreenshot) }
    let homeTimes = library.map(shot).filter { inside($0, c.home) }.map(\.time)
    let ready = fresh.filter { eligible(shot($0), homeTimes: homeTimes, c) }
    let f = features(ready)
    var add = [PHAsset](), unsure = Set<String>()
    for a in ready { guard let v = f[a.localIdentifier] else { continue }
        switch decide(v, atWork: inside(shot(a), c.work), located: a.location != nil, m, state.examples) {
        case .add: add.append(a); case .unsure: unsure.insert(a.localIdentifier); case .skip: break } }
    let waiting = ready.count - f.count
    let summary = "新照片 \(fresh.count)，分析 \(f.count)，放入 \(add.count)，拿不准 \(unsure.count)，缩略图未就绪 \(waiting)；学到移出 \(removed.count)、手动加入 \(manual.count)"
    if mode != "run" {
        let lines = add.map { "add\t" + $0.localIdentifier } + unsure.map { "unsure\t" + $0 }
        try? lines.joined(separator: "\n").write(to: folder.appendingPathComponent("preview.txt"), atomically: true, encoding: .utf8)
        log("预演，未改动：" + summary); return }
    guard add.count <= c.maxAdd else { fail("一次要放入 \(add.count) 张，超过上限 \(c.maxAdd)，未改动") }
    if !add.isEmpty {
        do { try PHPhotoLibrary.shared().performChangesAndWait { PHAssetCollectionChangeRequest(for: album)?.addAssets(add as NSArray) } }
        catch { fail("写入相簿出错 \((error as NSError).code)") }
    }
    let after = Set(all(PHAsset.fetchAssets(in: album, options: nil)).map(\.localIdentifier))
    let missing = add.filter { !after.contains($0.localIdentifier) }.count
    // 缩略图未就绪或没写进去的不记为已看过，下次重试。
    let retry = Set(ready.filter { f[$0.localIdentifier] == nil }.map(\.localIdentifier)).union(add.map(\.localIdentifier).filter { !after.contains($0) })
    state.seen.formUnion(fresh.map(\.localIdentifier).filter { !retry.contains($0) })
    state.album = after; state.unsure.formUnion(unsure)
    do { try JSONEncoder().encode(state).write(to: stateURL, options: .atomic) } catch { fail("记录没有保存") }
    log("完成：" + summary + "，未写入 \(missing)，相簿共 \(after.count)")
    if !add.isEmpty || !unsure.isEmpty { notify("新放入 \(add.count) 张" + (unsure.isEmpty ? "" : "，\(unsure.count) 张拿不准没放")) }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
DispatchQueue.global().async {
    PHPhotoLibrary.requestAuthorization(for: .readWrite) { s in
        DispatchQueue.global().async { if s == .authorized { work(); exit(0) } else { fail("没有照片权限（\(s.rawValue)）") } }
    }
}
app.run()

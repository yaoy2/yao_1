import AppKit
import Photos
import Foundation

// This helper only uses PhotoKit read APIs. The picker never accesses Photos.
struct Snapshot {
    var shots = [Shot]()
    var sources = [String: PHAssetResource]()
    var favorites = Set<String>()
    var visible = 0
    var smartCount = 0
    var matched = 0
    var knownBytes: Int64 = 0
}

struct Status: Codable {
    var phase: String
    var stamp = Date().timeIntervalSince1970
    var details = ""
    var fullAccess = false
    var visible = 0
    var favorites = 0
    var favoriteShots = 0
    var smartAlbum = 0
    var system = 0
    var total = 0
    var edited = 0
    var expected: Int64 = 0
    var processed = 0
    var copied = 0
    var bytes: Int64 = 0
    var failed = 0
    var addedHearts = 0
    var missingHearts = 0
    var finalVisible = 0
    var finalFavorites = 0

    func publish() throws { try saveJSON(self, to: Paths.progress) }
}

func photoOptions() -> PHFetchOptions {
    let opt = PHFetchOptions()
    opt.includeHiddenAssets = false
    opt.includeAllBurstAssets = false
    opt.includeAssetSourceTypes = [.typeUserLibrary]
    return opt
}

func scan(_ status: inout Status) throws -> Snapshot {
    let fmt = DateFormatter()
    fmt.locale = Locale(identifier: "en_US_POSIX")
    fmt.timeZone = TimeZone(identifier: "Asia/Shanghai")
    fmt.dateFormat = "yyyy-MM-dd HH:mm:ss"
    let opts = photoOptions()
    let albums = PHAssetCollection.fetchAssetCollections(with: .smartAlbum, subtype: .smartAlbumScreenshots, options: nil)
    var smart = Set<String>()
    for i in 0..<albums.count {
        PHAsset.fetchAssets(in: albums.object(at: i), options: opts).enumerateObjects { asset, _, _ in
            if !asset.isHidden && asset.mediaType == .image { smart.insert(asset.localIdentifier) }
        }
    }
    opts.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
    let all = PHAsset.fetchAssets(with: opts)
    var result = Snapshot()
    result.smartCount = smart.count
    status.visible = all.count
    status.smartAlbum = smart.count
    try status.publish()
    for i in 0..<all.count {
        autoreleasepool {
            let a = all.object(at: i)
            guard !a.isHidden else { return }
            result.visible += 1
            let id = a.localIdentifier
            if a.isFavorite { result.favorites.insert(digest(id)) }
            guard a.mediaType == .image else { return }
            let isSystem = a.mediaSubtypes.contains(.photoScreenshot) || smart.contains(id)
            let parts = PHAssetResource.assetResources(for: a)
            let original = parts.first { $0.type == .photo }
            var name = ""
            if let original {
                if #available(macOS 27, *) { name = original.filename ?? "" }
                else { name = original.originalFilename }
            }
            guard isSystem || Shot.isScreenshotName(name) else { return }
            // Do not disclose an unredacted/untrimmed original if the user edited the screenshot.
            let edited = a.hasAdjustments
            let resource = edited ? parts.first { $0.type == .fullSizePhoto } : original
            var size: Int64 = 0
            if #available(macOS 27, *), let n = resource?.dataSize { size = Int64(n) }
            let adjustment = edited ? (a.adjustmentTimestamp?.timeIntervalSince1970 ?? 0) : 0
            let revision = digest("\(a.pixelWidth)|\(a.pixelHeight)|\(edited)|\(adjustment)|\(size)")
            let item = Shot(id: digest(id), date: a.creationDate.map(fmt.string(from:)) ?? "无日期",
                            favorite: a.isFavorite, edited: edited, source: isSystem ? "system" : "filename",
                            width: a.pixelWidth, height: a.pixelHeight, expected: size,
                            version: String(revision.prefix(8)))
            result.shots.append(item)
            if isSystem { result.matched += 1 }
            if let resource { result.sources[item.id] = resource }
            result.knownBytes += size
        }
        if (i+1) % 1000 == 0 {
            status.processed = i+1
            status.total = result.shots.count
            try status.publish()
        }
    }
    guard Set(result.shots.map(\.id)).count == result.shots.count,
          Set(result.shots.map(\.stem)).count == result.shots.count else {
        throw ScreenError("出现重复标识，已停止。")
    }
    return result
}

func hearts() -> (Int, Set<String>) {
    var all = Set<String>()
    let assets = PHAsset.fetchAssets(with: photoOptions())
    assets.enumerateObjects { a, _, _ in if a.isFavorite && !a.isHidden { all.insert(digest(a.localIdentifier)) } }
    return (assets.count, all)
}

func fetch(_ part: PHAssetResource, allowCloud: Bool) throws -> Data {
    let options = PHAssetResourceRequestOptions()
    options.isNetworkAccessAllowed = allowCloud
    let done = DispatchSemaphore(value: 0)
    var buffer = Data()
    var requestError: Error?
    let request = PHAssetResourceManager.default().requestData(for: part, options: options) { fragment in
        buffer.append(fragment)
    } completionHandler: { error in
        requestError = error
        done.signal()
    }
    if done.wait(timeout: .now() + (allowCloud ? 150 : 25)) == .timedOut {
        PHAssetResourceManager.default().cancelDataRequest(request)
        throw ScreenError("读取超时")
    }
    if let requestError { throw requestError }
    return buffer
}

final class Journal: @unchecked Sendable {
    private let lock = NSLock()
    private var status: Status
    private let handle: FileHandle
    private var errors = [String: String]()
    private var ioError: Error?
    init(_ status: Status) throws {
        self.status = status
        let url = Paths.history
        if !Paths.fm.fileExists(atPath: url.path) { try Data().write(to: url, options: .withoutOverwriting) }
        handle = try FileHandle(forWritingTo: url)
        _ = try handle.seekToEnd()
        try handle.write(contentsOf: Data([10]))
    }

    func finished(_ item: Shot, _ outcome: Result<Record, Error>, reused: Bool) {
        lock.withLock {
            do {
                switch outcome {
                case .success(let record):
                    if !reused {
                        var line = try JSONEncoder().encode(record)
                        line.append(10)
                        try handle.write(contentsOf: line)
                    }
                    status.bytes += Int64(record.bytes)
                    status.copied += 1
                case .failure(let e):
                    let ns = e as NSError
                    errors[item.key] = "\(ns.domain):\(ns.code)"
                    status.failed += 1
                }
                status.processed += 1
                if status.processed % 40 == 0 || status.processed <= 3 {
                    try handle.synchronize()
                    try status.publish()
                }
            } catch { ioError = error }
        }
    }

    func close() throws -> Status {
        try handle.synchronize()
        try handle.close()
        if let ioError { throw ioError }
        try saveJSON(errors, to: Paths.support.appendingPathComponent("errors.json"))
        return status
    }
}

func collect(_ snapshot: Snapshot, _ status: Status, allowCloud: Bool) throws -> Status {
    try Paths.prepare(Paths.root)
    try Paths.prepare(Paths.shots)
    let old = try Record.read()
    let available = try Paths.shots.resourceValues(forKeys: [.volumeAvailableCapacityKey]).volumeAvailableCapacity
    let estimated = snapshot.shots.filter { old[$0.key] == nil }.reduce(Int64(0)) { $0 + $1.expected }
    if let available, Int64(available) < estimated + 512_000_000 {
        throw ScreenError("磁盘可用空间不足，未开始复制。")
    }
    let journal = try Journal(status)
    let queue = OperationQueue()
    queue.maxConcurrentOperationCount = 5
    queue.qualityOfService = .utility
    let outstanding = DispatchSemaphore(value: 30)
    for shot in snapshot.shots {
        let part = snapshot.sources[shot.id]
        outstanding.wait()
        queue.addOperation {
            defer { outstanding.signal() }
            autoreleasepool {
                do {
                    if let record = old[shot.key], record.belongs(to: shot) {
                        let url = Paths.shots.appendingPathComponent(record.file)
                        if Paths.fm.fileExists(atPath: url.path) {
                            let data = try regularData(url)
                            guard data.count == record.bytes, digest(data) == record.sha else {
                                throw ScreenError("本地文件已变动，保留待核对。")
                            }
                            journal.finished(shot, .success(record), reused: true)
                            return
                        }
                    }
                    guard let part else { throw ScreenError("没有当前版本的资源。") }
                    let data = try fetch(part, allowCloud: allowCloud)
                    let record = try writeCopy(data, shot: shot, folder: Paths.shots)
                    journal.finished(shot, .success(record), reused: false)
                } catch { journal.finished(shot, .failure(error), reused: false) }
            }
        }
    }
    queue.waitUntilAllOperationsAreFinished()
    return try journal.close()
}

func execute(_ mode: String) {
    var status = Status(phase: "scanning")
    do {
        let permission = PHPhotoLibrary.authorizationStatus(for: .readWrite)
        guard permission == .authorized || permission == .limited else {
            throw ScreenError("请在系统设置的「隐私与安全性 → 照片」中允许「截图归集」访问。")
        }
        status.fullAccess = permission == .authorized
        let baseline = Paths.support.appendingPathComponent("initial-hearts.json")
        if mode != "--verify" {
            let snapshot = try scan(&status)
            guard !snapshot.shots.isEmpty else { throw ScreenError("没有可见的截图。") }
            status.visible = snapshot.visible
            status.total = snapshot.shots.count
            status.system = snapshot.matched
            status.edited = snapshot.shots.filter(\.edited).count
            status.favorites = snapshot.favorites.count
            status.favoriteShots = snapshot.shots.filter(\.favorite).count
            status.expected = snapshot.knownBytes
            status.processed = 0
            if !Paths.fm.fileExists(atPath: baseline.path) {
                try saveJSON(snapshot.favorites.sorted(), to: baseline)
            }
            try saveJSON(snapshot.favorites.sorted(), to: Paths.support.appendingPathComponent("before-hearts.json"))
            try saveJSON(snapshot.shots, to: Paths.manifest)
            status.phase = mode == "--inventory" ? "inventory" : "copying"
            try status.publish()
            if mode != "--inventory" {
                let activity = ProcessInfo.processInfo.beginActivity(options: [.idleSystemSleepDisabled, .userInitiatedAllowingIdleSystemSleep], reason: "复制用户选择的截图")
                defer { ProcessInfo.processInfo.endActivity(activity) }
                status = try collect(snapshot, status, allowCloud: mode == "--collect")
                status.phase = status.failed == 0 ? "complete" : "partial"
            }
        } else {
            status = try loadJSON(Paths.progress)
        }
        let (count, after) = hearts()
        let before: Set<String> = try loadJSON(baseline)
        status.finalVisible = count
        status.finalFavorites = after.count
        status.missingHearts = before.subtracting(after).count
        status.addedHearts = after.subtracting(before).count
        try saveJSON(after.sorted(), to: Paths.support.appendingPathComponent("after-hearts.json"))
        try status.publish()
        exit(0)
    } catch {
        status.phase = "error"
        status.details = error.localizedDescription
        try? status.publish()
        exit(2)
    }
}

umask(0o077)
let mode = CommandLine.arguments.dropFirst().first ?? "--inventory"
guard ["--inventory", "--local", "--collect", "--verify"].contains(mode) else { exit(1) }
try Paths.prepare(Paths.support)
let fd = open(Paths.support.appendingPathComponent("collector.lock").path, O_CREAT | O_RDWR, 0o600)
guard fd >= 0, flock(fd, LOCK_EX | LOCK_NB) == 0 else { exit(3) }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
app.finishLaunching()
if PHPhotoLibrary.authorizationStatus(for: .readWrite) == .notDetermined {
    try Status(phase: "permission").publish()
    PHPhotoLibrary.requestAuthorization(for: .readWrite) { _ in
        DispatchQueue.global(qos: .userInitiated).async { execute(mode) }
    }
} else {
    DispatchQueue.global(qos: .userInitiated).async { execute(mode) }
}
app.run()

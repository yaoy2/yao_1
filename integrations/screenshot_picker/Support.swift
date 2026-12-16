import Foundation
import CryptoKit
import ImageIO
import UniformTypeIdentifiers

struct ScreenError: LocalizedError {
    var errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

enum Paths {
    static let fm = FileManager.default
    #if SCREEN_FIXTURE
    static let base = URL(fileURLWithPath: ProcessInfo.processInfo.environment["TEST_ROOT"]!, isDirectory: true)
    static let support = base.appendingPathComponent("store", isDirectory: true)
    static let root = base.appendingPathComponent("pictures", isDirectory: true)
    #else
    static let support = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("YaoScreens", isDirectory: true)
    static let root = fm.urls(for: .picturesDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("截图整理", isDirectory: true)
    #endif
    static let shots = root.appendingPathComponent("全部截图", isDirectory: true)
    static let results = root.appendingPathComponent("提取结果", isDirectory: true)
    static let manifest = support.appendingPathComponent("screens.json")
    static let history = support.appendingPathComponent("records.jsonl")
    static let progress = support.appendingPathComponent("status.json")

    static func prepare(_ folder: URL) throws {
        try fm.createDirectory(at: folder, withIntermediateDirectories: true,
                               attributes: [.posixPermissions: 0o700])
        let meta = try folder.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        guard meta.isDirectory == true, meta.isSymbolicLink != true else { throw ScreenError("需要普通文件夹。") }
    }
}

func digest(_ bytes: Data) -> String {
    SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
}

func digest(_ text: String) -> String { digest(Data(text.utf8)) }

func saveJSON<T: Encodable>(_ value: T, to url: URL) throws {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    try encoder.encode(value).write(to: url, options: .atomic)
}

func loadJSON<T: Decodable>(_ url: URL) throws -> T {
    try JSONDecoder().decode(T.self, from: Data(contentsOf: url))
}

struct Shot: Codable {
    let id: String       // SHA-256 local key, not a PhotoKit identifier
    let date: String     // Beijing time
    let favorite: Bool
    let edited: Bool
    let source: String
    let width: Int
    let height: Int
    let expected: Int64
    let version: String
    var key: String { id + "-" + version }
    var stem: String {
        let prefix = String(date.filter(\.isNumber).prefix(14))
        return (prefix.isEmpty ? "无日期" : prefix) + "_" + id.prefix(12) + "_" + version
    }
    static func isScreenshotName(_ filename: String) -> Bool {
        // e.g. a transferred Android long screenshot not in the Apple smart album.
        let pattern = #"(?i)^(?:screenshot|screen[ _-]?shot|截屏|屏幕快照|屏幕截图|截图)[\s_-]*20\d{2}[-_./年]?[01]\d[-_./月]?[0-3]\d"#
        return filename.range(of: pattern, options: .regularExpression) != nil
    }
}

struct Record: Codable, Equatable {
    let key: String
    let file: String
    let bytes: Int
    let sha: String
    let width: Int
    let height: Int
    func belongs(to shot: Shot) -> Bool {
        key == shot.key && file.hasPrefix(shot.stem + ".") && !file.contains("/") &&
        bytes > 0 && width > 0 && height > 0 && sha.count == 64
    }

    static func read(from url: URL = Paths.history) throws -> [String: Record] {
        guard Paths.fm.fileExists(atPath: url.path) else { return [:] }
        let data = try Data(contentsOf: url)
        var result = [String: Record]()
        let decoder = JSONDecoder()
        for line in data.split(separator: 10) {
            if let item = try? decoder.decode(Record.self, from: line) { result[item.key] = item }
        }
        return result
    }
}

struct Picture {
    let ext: String
    let width: Int
    let height: Int

    init(data: Data) throws {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              CGImageSourceGetStatus(source) == .statusComplete,
              let info = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let w = info[kCGImagePropertyPixelWidth] as? Int, w > 0,
              let h = info[kCGImagePropertyPixelHeight] as? Int, h > 0,
              let uti = CGImageSourceGetType(source), let format = UTType(uti as String),
              format.conforms(to: .image), let suffix = format.preferredFilenameExtension,
              suffix.allSatisfy({ $0.isLetter || $0.isNumber }) else {
            throw ScreenError("文件不完整或不是有效图像。")
        }
        let rotated = (info[kCGImagePropertyOrientation] as? Int ?? 1) >= 5
        width = rotated ? h : w
        height = rotated ? w : h
        ext = suffix == "jpeg" ? "jpg" : suffix
    }
}

func regularData(_ url: URL) throws -> Data {
    let meta = try url.resourceValues(forKeys: [.isSymbolicLinkKey, .isRegularFileKey])
    guard meta.isRegularFile == true, meta.isSymbolicLink != true else { throw ScreenError("文件路径异常。") }
    return try Data(contentsOf: url, options: [.mappedIfSafe])
}

// Re-running cannot overwrite an edited local file or merge different library items.
func writeCopy(_ data: Data, shot: Shot, folder: URL) throws -> Record {
    let pic = try Picture(data: data)
    guard shot.expected == 0 || Int64(data.count) == shot.expected else { throw ScreenError("字节数不符。") }
    let name = shot.stem + "." + pic.ext
    guard URL(fileURLWithPath: name).lastPathComponent == name else { throw ScreenError("文件名无效。") }
    let path = folder.appendingPathComponent(name)
    let sha = digest(data)
    if !Paths.fm.fileExists(atPath: path.path) {
        try data.write(to: path, options: .withoutOverwriting)
    }
    let stored = try regularData(path)
    guard stored.count == data.count && digest(stored) == sha else { throw ScreenError("副本校验失败，已保留原文件。") }
    return Record(key: shot.key, file: name, bytes: data.count, sha: sha, width: pic.width, height: pic.height)
}

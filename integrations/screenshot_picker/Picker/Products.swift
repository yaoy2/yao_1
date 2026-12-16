import Foundation

// These references are local to the Mac. A result is only reusable for the
// same source bytes and the same crop. No paths originate in the web view.
struct Product: Codable, Equatable {
    enum Kind: String, Codable { case text, crop, repair }
    let kind: Kind
    let batch: String
    let name: String
    let sourceSHA: String
    let sha: String
    let date: String
    var area: Cut?

    func url() throws -> URL {
        let parent = kind == .text ? "文案" : "图片"
        guard [name, batch].allSatisfy({ !$0.isEmpty && !$0.contains("/") && !$0.contains("\0") &&
                  $0 != "." && $0 != ".." }) else { throw ScreenError("成品路径无效。") }
        let file = Paths.results.appendingPathComponent(batch, isDirectory: true)
            .appendingPathComponent(parent, isDirectory: true).appendingPathComponent(name)
        guard file.pathExtension.lowercased() == (kind == .text ? "txt" : "png"),
              file.standardizedFileURL.path == file.resolvingSymlinksInPath().path else {
            throw ScreenError("成品路径已变化。")
        }
        return file
    }

    func verified() throws -> Data {
        let data = try regularData(url())
        guard !data.isEmpty, digest(data) == sha else { throw ScreenError("已有成品发生变化，请检查文件。") }
        return data
    }
}

struct Products: Codable {
    var texts = [String: Product]()
    var images = [String: Product]()

    static let location = Paths.support.appendingPathComponent("products.json")

    static func read() throws -> Products {
        if Paths.fm.fileExists(atPath: location.path) { return try loadJSON(location) }
        let seed = Paths.support.appendingPathComponent("finished.json")
        var items = Products()
        if Paths.fm.fileExists(atPath: seed.path) {
            let previous: [String: Product] = try loadJSON(seed)
            for (id, entry) in previous {
                if entry.kind == .text { items.texts[id] = entry }
                else { items.images[id] = entry }
            }
        }
        return items
    }

    func valid(_ id: String, index: LibraryIndex, image: Bool) -> Product? {
        let product = image ? images[id] : texts[id]
        guard let product, (product.kind != .text) == image,
              product.sourceSHA == index.records[id]?.sha else { return nil }
        return product
    }

    func save() throws {
        try saveJSON(self, to: Self.location)
        let stored: Products = try loadJSON(Self.location)
        guard stored.texts == texts && stored.images == images else {
            throw ScreenError("成品记录未通过核验，本机截图未清理。")
        }
    }
}

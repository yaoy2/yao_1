import Foundation
import Photos

struct AssetInfo {
    let asset: PHAsset
    let entry: Entry?
    let name: String
    let revision: Revision
    let albumNames: [String]
    let bytes: Int64

    var id: String { asset.localIdentifier }
    var video: Bool { asset.mediaType == .video }
    var serial: String { entry.map { "#\($0.number)" } ?? String(id.prefix(8)) }
    var time: String { Library.time(asset) }
    var duration: String {
        let seconds = Int(asset.duration.rounded())
        return String(format: "%d:%02d", seconds / 60, seconds % 60)
    }
    var metadata: String {
        [time, video ? duration : nil, "\(asset.pixelWidth) × \(asset.pixelHeight)",
         fileSize(bytes)].compactMap { $0 }.joined(separator: "   ·   ")
    }
    var warning: String {
        [asset.isFavorite ? "已收藏" : nil, asset.hasAdjustments ? "已编辑" : nil,
         revision.live ? "实况照片（含动态部分）" : nil, asset.burstIdentifier != nil ? "系统连拍" : nil,
         albumNames.isEmpty ? nil : "相簿  " + albumNames.joined(separator: "、")]
            .compactMap { $0 }.joined(separator: "   ·   ")
    }
    var blocked: String? {
        if asset.burstIdentifier != nil || asset.representsBurst {
            return "系统连拍可能包含多帧，请在「照片」中逐帧选择。"
        }
        if asset.isHidden || asset.sourceType != .typeUserLibrary ||
            !asset.canPerform(.delete) || revision.resources.isEmpty {
            return "当前项目不可删除，请检查图库权限。"
        }
        return nil
    }

    init(_ asset: PHAsset, entry: Entry?) {
        self.asset = asset
        self.entry = entry
        let parts = PHAssetResource.assetResources(for: asset)
        let primary = parts.first { $0.type == .photo || $0.type == .video }
        let filename = primary.map(Library.filename) ?? ""
        name = filename.isEmpty ? (entry?.name ?? "未命名") : filename
        let originals = parts.filter { [.photo, .video, .audio, .alternatePhoto, .pairedVideo].contains($0.type) }
        let sizes = originals.compactMap(Library.size)
        bytes = !sizes.isEmpty && sizes.count == originals.count ? sizes.reduce(0, +) : (entry?.bytes ?? 0)
        let albums = PHAssetCollection.fetchAssetCollectionsContaining(asset, with: .album, options: nil)
        var ids = [String](), names = [String]()
        albums.enumerateObjects { album, _, _ in
            ids.append(album.localIdentifier)
            names.append(album.localizedTitle ?? "未命名相簿")
        }
        albumNames = names.sorted()
        revision = Revision(id: asset.localIdentifier, modified: asset.modificationDate,
                            created: asset.creationDate, media: asset.mediaType.rawValue,
                            width: asset.pixelWidth, height: asset.pixelHeight, duration: asset.duration,
                            favorite: asset.isFavorite, edited: asset.hasAdjustments,
                            live: asset.mediaSubtypes.contains(.photoLive), albumIDs: ids.sorted(),
                            resources: parts.map { part in
                                "\(part.type.rawValue):\(part.pixelWidth)x\(part.pixelHeight):\(Library.size(part) ?? -1):\(Library.filename(part))"
                            }.sorted())
    }
}

struct Library {
    var assets = [String: PHAsset]()
    var entries = [String: Entry]()
    var sections = [Section: [[String]]]()
    var groupNumbers = [Section: [Int]]()
    var all = [String]()
    var groupForID = [String: [String]]()

    static let formatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        f.timeZone = TimeZone(identifier: "Asia/Shanghai")
        return f
    }()

    static func time(_ asset: PHAsset) -> String {
        asset.creationDate.map(formatter.string(from:)) ?? "日期未知"
    }
    static func filename(_ part: PHAssetResource) -> String {
        if #available(macOS 27, *) { return part.filename ?? "" }
        return part.originalFilename
    }
    static func size(_ part: PHAssetResource) -> Int64? {
        if #available(macOS 27, *) { return part.dataSize.map { Int64($0) } }
        return nil
    }
    static func options() -> PHFetchOptions {
        let options = PHFetchOptions()
        options.includeHiddenAssets = false
        options.includeAllBurstAssets = false
        options.includeAssetSourceTypes = [.typeUserLibrary]
        return options
    }
    static func fetch() throws -> Library {
        let catalog = try Catalog.load()
        let opts = options()
        opts.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
        let result = PHAsset.fetchAssets(with: opts)
        var library = Library()
        library.entries = Dictionary(uniqueKeysWithValues: catalog.items.map { ($0.id, $0) })
        var videos = [String](), screenshots = [String]()
        result.enumerateObjects { a, _, _ in
            guard !a.isHidden, a.mediaType == .image || a.mediaType == .video else { return }
            let id = a.localIdentifier
            library.all.append(id)
            library.assets[id] = a
            if a.mediaType == .video { videos.append(id) }
            if a.mediaSubtypes.contains(.photoScreenshot) { screenshots.append(id) }
        }
        var number = [Section: Int]()
        for group in catalog.groups {
            let scope = group.kind
            number[scope, default: 0] += 1
            let present = group.members.filter { library.assets[$0] != nil }
            guard present.count >= 2 else { continue }
            library.sections[scope, default: []].append(present)
            library.groupNumbers[scope, default: []].append(number[scope]!)
            for id in present { library.groupForID[id] = present }
        }
        library.sections[.picks] = [catalog.picks.filter { library.assets[$0] != nil }]
        library.sections[.movies] = [videos.sorted {
            (library.entries[$0]?.bytes ?? 0) > (library.entries[$1]?.bytes ?? 0)
        }]
        library.sections[.shots] = [screenshots]
        library.sections[.photos] = [library.all]
        return library
    }

    static func fresh(_ ids: [String]) -> [String: PHAsset] {
        var map = [String: PHAsset]()
        PHAsset.fetchAssets(withLocalIdentifiers: ids, options: options()).enumerateObjects { a, _, _ in
            if !a.isHidden { map[a.localIdentifier] = a }
        }
        return map
    }

    static func verify(_ approved: [Revision], choices: Decisions) throws -> [PHAsset] {
        let assets = fresh(approved.map(\.id))
        var revisions = [Revision]()
        let selected = try approved.map { expected -> PHAsset in
            guard let asset = assets[expected.id] else {
                throw ReviewError("有项目已不可见或已被移除。请刷新图库后重新核对。")
            }
            let info = AssetInfo(asset, entry: nil)
            if let blocked = info.blocked { throw ReviewError(blocked) }
            revisions.append(info.revision)
            return asset
        }
        try choices.validate(approved, live: revisions)
        return selected
    }
}

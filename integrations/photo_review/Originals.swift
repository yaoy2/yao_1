import SwiftUI
import Photos
import CryptoKit

// Stream the original components directly into SHA-256, without exporting files.
private final class DigestRequest: @unchecked Sendable {
    private let lock = NSLock()
    private var request: PHAssetResourceDataRequestID?
    private var cancelled = false
    private var hasher = SHA256()
    private var length: Int64 = 0

    func read(_ resource: PHAssetResource) async throws -> String {
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                let options = PHAssetResourceRequestOptions()
                options.isNetworkAccessAllowed = true
                let handle = PHAssetResourceManager.default().requestData(for: resource, options: options) {
                    [self] bytes in
                    lock.withLock {
                        hasher.update(data: bytes)
                        length += Int64(bytes.count)
                    }
                } completionHandler: { [self] error in
                    lock.withLock {
                        request = nil
                        if let error { continuation.resume(throwing: error); return }
                        guard length > 0, Library.size(resource).map({ $0 == length }) ?? true else {
                            continuation.resume(throwing: ReviewError("原件数据不完整。"))
                            return
                        }
                        let sha = hasher.finalize().map { String(format: "%02x", $0) }.joined()
                        continuation.resume(returning: "\(resource.type.rawValue)-\(length)-\(sha)")
                    }
                }
                if lock.withLock({ request = handle; return cancelled }) {
                    PHAssetResourceManager.default().cancelDataRequest(handle)
                }
            }
        } onCancel: { [self] in
            let handle = lock.withLock { cancelled = true; return request }
            if let handle { PHAssetResourceManager.default().cancelDataRequest(handle) }
        }
    }

    static func fingerprint(_ asset: PHAsset) async throws -> String {
        let resources = PHAssetResource.assetResources(for: asset).filter {
            [.photo, .video, .alternatePhoto, .audio, .pairedVideo].contains($0.type)
        }
        let main: PHAssetResourceType = asset.mediaType == .video ? .video : .photo
        guard resources.contains(where: { $0.type == main }),
              !asset.mediaSubtypes.contains(.photoLive) || resources.contains(where: { $0.type == .pairedVideo })
        else { throw ReviewError("缺少原件或实况组件。") }
        var signatures = [String]()
        for resource in resources {
            try Task.checkCancellation()
            signatures.append(try await DigestRequest().read(resource))
        }
        return signatures.sorted().joined(separator: "/")
    }
}

struct CheckOriginals: View {
    let ids: [String]
    @EnvironmentObject var desk: Desk
    @ViewState private var shown = false
    @ViewState private var result = [String: String]()
    @ViewState private var work: Task<Void, Never>?
    @ViewState private var failure = ""

    private var finished: Bool { result.count == ids.count }
    private var summary: String {
        if work != nil { return "校验中 \(result.count)/\(ids.count)" }
        if !finished { return "校验本组原件" }
        let count = Set(result.values).count
        return count == 1 ? "本组原件一致" : "有 \(count) 种原件"
    }

    private func run() {
        result = [:]
        failure = ""
        work = Task {
            defer { work = nil }
            do {
                for id in ids {
                    try Task.checkCancellation()
                    guard let info = desk.info(id), info.asset.burstIdentifier == nil else {
                        throw ReviewError("含连拍或缺失项目，无法整组比对。")
                    }
                    let hash = try await DigestRequest.fingerprint(info.asset)
                    try Task.checkCancellation()
                    guard let now = Library.fresh([id])[id],
                          AssetInfo(now, entry: info.entry).revision == info.revision else {
                        throw ReviewError("校验期间原件有变化，请刷新图库。")
                    }
                    result[id] = hash
                }
            } catch {
                result = [:]
                failure = Task.isCancelled ? "已取消校验" : "未完成校验。\(error.localizedDescription)"
            }
        }
    }

    var body: some View {
        Button(summary, systemImage: "equal.square") { shown.toggle() }
            .onDisappear { work?.cancel() }
            .popover(isPresented: $shown) {
                VStack(alignment: .leading, spacing: 10) {
                    Text(summary).font(.headline)
                    let bytes = ids.reduce(Int64(0)) { $0 + (desk.info($1)?.bytes ?? 0) }
                    Text("按 SHA-256 比对 \(ids.count) 项原始文件（\(fileSize(bytes))），可能从 iCloud 下载。相同编号代表原件一致，编辑效果和相簿仍可能不同。不会代你勾选。")
                        .font(.callout).fixedSize(horizontal: false, vertical: true)
                    if !failure.isEmpty { Text(failure).foregroundStyle(.orange) }
                    if work != nil { ProgressView(value: Double(result.count), total: Double(ids.count)) }
                    if finished {
                        let unique = Array(Set(result.values)).sorted()
                        ForEach(ids, id: \.self) { id in
                            if let value = result[id], let i = unique.firstIndex(of: value) {
                                HStack {
                                    Text(desk.code(id)).monospacedDigit()
                                    Spacer()
                                    Text("原件 \(i + 1)").bold()
                                    Text("共 \(result.values.filter { $0 == value }.count) 份")
                                }
                            }
                        }
                    }
                    HStack {
                        Button("关闭") { shown = false }
                        Spacer()
                        if work != nil { Button("取消校验") { work?.cancel() } }
                        else { Button(finished ? "重新校验" : "开始校验") { run() }.buttonStyle(.borderedProminent) }
                    }
                }.padding().frame(width: 350)
            }
    }
}

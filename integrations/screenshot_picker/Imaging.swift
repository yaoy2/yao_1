import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
import Vision

// Fractional rectangle in the displayed screenshot, measured from its top left.
struct Cut: Codable, Equatable {
    let x, y, w, h: Double

    func pixels(_ width: Int, _ height: Int) throws -> CGRect {
        guard [x,y,w,h].allSatisfy(\.isFinite), x >= 0, y >= 0, w > 0, h > 0,
              x + w <= 1.000001, y + h <= 1.000001, width > 0, height > 0 else {
            throw ScreenError("框选范围无效。")
        }
        let left = (x * Double(width)).rounded()
        let top = (y * Double(height)).rounded()
        let right = min(Double(width), ((x+w) * Double(width)).rounded())
        let bottom = min(Double(height), ((y+h) * Double(height)).rounded())
        guard right-left >= 2 && bottom-top >= 2 else { throw ScreenError("裁剪范围太小。") }
        return CGRect(x: left, y: top, width: right-left, height: bottom-top)
    }
}

enum Imaging {
    static func decode(_ data: Data, longest: Int? = nil) throws -> CGImage {
        let info = try Picture(data: data)
        guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { throw ScreenError("无法读取图片。") }
        // A full-size, upright source should never pass through the thumbnail
        // pipeline. Cropping keeps the source pixels, bit depth and color space.
        if longest == nil,
           let meta = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
           (meta[kCGImagePropertyOrientation] as? Int ?? 1) == 1,
           let original = CGImageSourceCreateImageAtIndex(source, 0, nil) {
            return original
        }
        let size = max(info.width, info.height)
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceThumbnailMaxPixelSize: min(longest ?? size, size),
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true
        ]
        guard let img = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
        else { throw ScreenError("无法解码这张图片。") }
        return img
    }

    static func encoded(_ img: CGImage, png: Bool) throws -> Data {
        let out = NSMutableData()
        let type = (png ? UTType.png : UTType.jpeg).identifier as CFString
        guard let dest = CGImageDestinationCreateWithData(out, type, 1, nil) else { throw ScreenError("图像编码失败。") }
        let options = [kCGImageDestinationLossyCompressionQuality: 0.83]
        CGImageDestinationAddImage(dest, img, png ? nil : options as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { throw ScreenError("图像保存失败。") }
        return out as Data
    }

    static func cutPNG(_ data: Data, cut: Cut) throws -> Data {
        let full = try decode(data)
        let rect = try cut.pixels(full.width, full.height)
        guard let cropped = full.cropping(to: rect) else { throw ScreenError("无法裁剪，请重新框选。") }
        return try encoded(cropped, png: true)
    }
}

struct Line {
    let value: String
    let box: CGRect
}

struct Hint: Codable {
    let key: String
    let sha: String
    let kind: String
    let douyin: Bool
    let version: Int
    static let current = 1
    static var layoutURL: URL { Paths.support.appendingPathComponent("toolbar.json") }
    static var url: URL { Paths.support.appendingPathComponent("hints.jsonl") }

    static func read(_ url: URL = Hint.url) throws -> [String: Hint] {
        guard Paths.fm.fileExists(atPath: url.path) else { return [:] }
        var map = [String: Hint]()
        let decoder = JSONDecoder()
        for row in try Data(contentsOf: url).split(separator: 10) {
            if let hint = try? decoder.decode(Hint.self, from: row), hint.version == current {
                map[hint.key] = hint
            }
        }
        return map
    }

    // Only the broad hints are persisted. Never store recognized text here.
    init(key: String, sha: String, lines: [Line]) {
        self.key = key
        self.sha = sha
        version = Self.current
        let top = lines.filter { $0.box.midY < 0.18 }.map(\.value).joined()
        let bottom = lines.filter { $0.box.midY > 0.78 }.map(\.value).joined()
        let page = lines.map(\.value).joined().filter { !$0.isWhitespace }
        let tabs = ["首页","朋友","消息","我"].filter { bottom.contains($0) }.count
        let nav = ["同城","关注","推荐","精选","商城","直播"].filter { top.contains($0) }.count
        let watermark = ["抖音号", "抖音商城", "抖音精选", "抖音搜索", "抖音极速版", "打开抖音", "来自抖音"].contains { page.contains($0) }
        let comment = ["说点什么", "留下你的精彩评论", "抢首评", "善语结善缘"].contains { bottom.contains($0) }
        let mark = (top + bottom).contains("抖音") && !page.contains("小红书")
        douyin = watermark || mark || (nav >= 2 && tabs >= 2) ||
            ((comment || page.contains("搜你想看的")) && nav >= 2)
        let body = lines.filter { $0.box.midY > 0.07 && $0.box.midY < 0.94 }
        let letters = body.reduce(0) { $0 + $1.value.count }
        let area = body.reduce(CGFloat(0)) { $0 + $1.box.width * $1.box.height }
        if letters >= 95 || area > 0.215 || (body.count >= 8 && letters >= 60) {
            kind = "text"
        } else if letters <= 27 && area < 0.09 {
            kind = "image"
        } else { kind = "mixed" }
    }
}

enum OCR {
    static func lines(_ img: CGImage, coarse: Bool) throws -> [Line] {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
        request.usesLanguageCorrection = !coarse
        request.minimumTextHeight = coarse ? 0.011 : 0.004
        try VNImageRequestHandler(cgImage: img, options: [:]).perform([request])
        return (request.results ?? []).compactMap { result in
            guard let best = result.topCandidates(1).first,
                  best.confidence > (coarse ? 0.32 : 0.15) else { return nil }
            let b = result.boundingBox
            let box = CGRect(x: b.minX, y: 1 - b.maxY, width: b.width, height: b.height)
            return Line(value: best.string, box: box)
        }
    }

    // Read long screenshots in overlapping strips. Assign each line to a
    // single strip by its midpoint, preserving intentional repeated lines.
    static func isPageControl(_ line: String, x: CGFloat, y: CGFloat) -> Bool {
        let s = line.filter { !$0.isWhitespace }
        if y < 0.055 && (s.contains(":") || s.count < 6) { return true }
        if y < 0.14 && ["推荐", "同城", "精选", "直播", "关注", "商城", "团购", "经验"].contains(where: {
            s == $0 || (s.count < 18 && s.contains($0) && s.contains("推荐"))
        }) { return true }
        if y > 0.91 && (s.count <= 5 || s.contains("首页") || s.contains("消息")) { return true }
        if x > 0.86 {
            if ["点赞", "收藏", "分享", "评论", "转发", "拍同款", "音乐"].contains(s) { return true }
            if s.count < 12 && s.allSatisfy({ $0.isNumber || "万千亿+.,KkWw".contains($0) }) { return true }
        }
        return false
    }

    static func text(_ data: Data, cut: Cut? = nil, cleanUI: Bool = false) throws -> String {
        let full = try Imaging.decode(data)
        let image: CGImage
        if let cut {
            guard let cropped = full.cropping(to: try cut.pixels(full.width, full.height)) else {
                throw ScreenError("无法读取框选内容。")
            }
            image = cropped
        } else { image = full }
        let span = 2260
        let pad = 160
        var text = [String]()
        for start in stride(from: 0, to: image.height, by: span) {
            try autoreleasepool {
                let end = min(image.height, start + span)
                let top = max(0, start - pad)
                let bottom = min(image.height, end + pad)
                let rect = CGRect(x: 0, y: top, width: image.width, height: bottom - top)
                guard let tile = image.cropping(to: rect) else { throw ScreenError("长图分段读取失败。") }
                for line in try lines(tile, coarse: false) {
                    let middle = line.box.midY * Double(tile.height) + Double(top)
                    guard middle >= Double(start), middle < Double(end) else { continue }
                    if cleanUI && cut == nil && isPageControl(line.value, x: line.box.midX, y: middle / Double(image.height)) {
                        continue
                    }
                    text.append(line.value)
                }
            }
        }
        return text.joined(separator: "\n")
    }
}

import Foundation
import CoreGraphics

// A hint for portrait video screenshots which have little or no legible text.
// Require all three: a high-contrast hollow rounded box, the central plus,
// and four spaced navigation labels on a mostly flat background.
enum Layout {
    static let width = 390
    static let height = 844

    static func hasVideoBar(_ image: CGImage) -> Bool {
        guard image.height > image.width else { return false }
        var pixels = [UInt8](repeating: 0, count: width * height)
        let ok = pixels.withUnsafeMutableBytes { buffer -> Bool in
            guard let ctx = CGContext(data: buffer.baseAddress, width: width, height: height,
                                      bitsPerComponent: 8, bytesPerRow: width,
                                      space: CGColorSpaceCreateDeviceGray(),
                                      bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return false }
            ctx.interpolationQuality = .high
            ctx.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
            return true
        }
        return ok && matches(pixels)
    }

    static func matches(_ pixels: [UInt8]) -> Bool {
        guard pixels.count == width * height else { return false }
        for row in 763...815 {
            func sample(_ x: Int, _ y: Int) -> Int { Int(pixels[width * (row + y) + width/2 + x]) }
            let base = (sample(-9, 6) + sample(9, 6) + sample(-9, -6) + sample(9, -6)) / 4
            let delta = sample(0, 0) - base
            guard abs(delta) >= 145 else { continue }
            func contrast(_ x: Int, _ y: Int) -> Int { (delta > 0 ? 1 : -1) * (sample(x, y) - base) }
            var cross = 0, outline = 0, outside = 0, lowest = 255
            for sign in [-1, 1] {
                for i in 0...5 {
                    let h = max(contrast(sign*i, 0), contrast(sign*i, -1))
                    let v = max(contrast(0, sign*i), contrast(-1, sign*i))
                    cross += h + v
                    lowest = min(lowest, h, v)
                }
                for t in stride(from: -9, through: 9, by: 3) {
                    let h = (12...16).map { contrast(t, sign*$0) }.max() ?? 0
                    let v = (15...20).map { contrast(sign*$0, t) }.max() ?? 0
                    outline += h + v
                    lowest = min(lowest, h, v)
                    outside += abs(contrast(sign*23, t)) + abs(contrast(t, sign*19))
                }
            }
            guard lowest > 80, cross/24 > 175, outline/28 > 175 else { continue }
            var inside = 0
            for x in [-10,-6,6,10] {
                for y in [-8,-4,4,8] { inside += abs(contrast(x, y)) }
            }
            guard cross/24 + outline/28 - outside/28 - inside/16 > 380 else { continue }
            let band = (0..<width).map { abs(Int(pixels[row*width + $0]) - base) }
            guard band.filter({ $0 < 18 }).count >= 210 else { continue }
            let tabs = [40,115,275,350]
            if tabs.allSatisfy({ x in band[(x-19)...(x+19)].contains(where: { $0 > 50 }) }) {
                return true
            }
        }
        return false
    }

    // Kept separately so this quick pass can run independently of OCR.
    static func scan(_ shots: [Shot], _ records: [String: Record]) throws {
        let candidates = shots.compactMap { shot -> Record? in
            guard let record = records[shot.key], record.belongs(to: shot),
                  record.height > record.width else { return nil }
            return record
        }
        let found = Results()
        let queue = OperationQueue()
        queue.maxConcurrentOperationCount = 3
        queue.qualityOfService = .utility
        for rec in candidates {
            queue.addOperation {
                autoreleasepool {
                    do {
                        let data = try regularData(Paths.shots.appendingPathComponent(rec.file))
                        guard digest(data) == rec.sha else { throw ScreenError("本机内容有变化。") }
                        if hasVideoBar(try Imaging.decode(data, longest: 1050)) { found.add(rec) }
                    } catch { found.failure() }
                }
            }
        }
        queue.waitUntilAllOperationsAreFinished()
        guard found.errors == 0 else { throw ScreenError("部分副本未能核对，没有更新界面提示。") }
        try saveJSON(found.byKey, to: Hint.layoutURL)
        print("Portrait screens \(candidates.count) · toolbar matches \(found.byKey.count)")
    }

    private final class Results: @unchecked Sendable {
        private let lock = NSLock()
        private(set) var byKey = [String: String]()
        private(set) var errors = 0
        func add(_ record: Record) { lock.withLock { byKey[record.key] = record.sha } }
        func failure() { lock.withLock { errors += 1 } }
    }
}

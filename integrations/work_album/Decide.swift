import Foundation

struct Place: Codable { let lat, lon, radius: Double }
struct Settings: Codable {
    let album: String, since: Double, add: Double, unsure: Double, similar: Float, maxAdd: Int
    let work: Place, home: Place, firstHour: Int, lastHour: Int
}
struct Model: Codable { let weights: [Float]; let campusWeight: Float; let bias: Float; let settings: Settings }
struct Example: Codable { let id: String; let keep: Bool; let feature: [Float] }
struct State: Codable { var seen: Set<String>; var album: Set<String>; var examples: [Example]; var unsure: Set<String> }
struct Shot { let id: String; let time: Date; let lat, lon: Double? }
enum Verdict: String { case add, unsure, skip }

func inside(_ s: Shot, _ p: Place) -> Bool {
    guard let a = s.lat, let b = s.lon else { return false }
    return abs(a - p.lat) < p.radius && abs(b - p.lon) < p.radius
}

/// 住处、深夜，以及没有定位但紧挨住处照片的，一律不分析。
func eligible(_ s: Shot, homeTimes: [Date], _ c: Settings, calendar: Calendar = .current) -> Bool {
    let hour = calendar.component(.hour, from: s.time)
    if s.time.timeIntervalSince1970 < c.since || hour < c.firstHour || hour >= c.lastHour || inside(s, c.home) { return false }
    return s.lat != nil || !homeTimes.contains { abs($0.timeIntervalSince(s.time)) < 3600 }
}

func dot(_ a: [Float], _ b: [Float]) -> Float { zip(a, b).reduce(0) { $0 + $1.0 * $1.1 } }
func normalized(_ v: [Float]) -> [Float] { let n = max(dot(v, v).squareRoot(), 1e-9); return v.map { $0 / n } }

func probability(_ f: [Float], atWork: Bool, _ m: Model) -> Double {
    1 / (1 + exp(-Double(dot(f, m.weights) + (atWork ? m.campusWeight : 0) + m.bias)))
}

/// 用户移出或手动加入过的相似照片优先于模型判断；移出过的相似照片只会降级，不会放入。
/// 没有定位的可能是截图或别人发来的图，最多算拿不准。
func decide(_ f: [Float], atWork: Bool, located: Bool = true, _ m: Model, _ examples: [Example]) -> Verdict {
    let v = judge(f, atWork: atWork, m, examples)
    return v == .add && !located ? .unsure : v
}

private func judge(_ f: [Float], atWork: Bool, _ m: Model, _ examples: [Example]) -> Verdict {
    let p = probability(f, atWork: atWork, m), c = m.settings
    if let near = examples.map({ (dot($0.feature, f), $0.keep) }).max(by: { $0.0 < $1.0 }), near.0 >= c.similar {
        if near.1 { return p >= c.unsure ? .add : .unsure }
        return p >= c.unsure ? .unsure : .skip
    }
    return p >= c.add ? .add : p >= c.unsure ? .unsure : .skip
}

import Foundation

let c = Settings(album: "工作", since: 1000, add: 0.8, unsure: 0.4, similar: 0.9, maxAdd: 10, work: Place(lat: 10, lon: 10, radius: 0.02), home: Place(lat: 20, lon: 20, radius: 0.01), firstHour: 7, lastHour: 22)
let m = Model(weights: [4, -4], campusWeight: 1, bias: 0, settings: c)
var utc = Calendar(identifier: .gregorian); utc.timeZone = TimeZone(identifier: "UTC")!
func at(_ h: Double, _ lat: Double? = nil) -> Shot { Shot(id: "x", time: Date(timeIntervalSince1970: 86400 * 100 + h * 3600), lat: lat, lon: lat) }
func check(_ ok: Bool, _ name: String) { if !ok { print("失败：\(name)"); exit(1) } }

check(eligible(at(10, 10), homeTimes: [], c, calendar: utc), "工作地点白天")
check(!eligible(at(10, 20), homeTimes: [], c, calendar: utc), "住处")
check(!eligible(at(23, 10), homeTimes: [], c, calendar: utc), "深夜")
check(!eligible(at(6.9, 10), homeTimes: [], c, calendar: utc), "清晨")
check(!eligible(at(10), homeTimes: [at(10.5).time], c, calendar: utc), "无定位且紧挨住处照片")
check(eligible(at(10), homeTimes: [at(14).time], c, calendar: utc), "无定位但离住处照片很久")
check(!eligible(Shot(id: "x", time: Date(timeIntervalSince1970: 36000 - 36000), lat: 10, lon: 10), homeTimes: [], c, calendar: utc), "早于起始日期")
check(decide([1, 0], atWork: true, m, []) == .add, "像工作")
check(decide([0, 1], atWork: true, m, []) == .skip, "不像工作")
check(decide(normalized([1, 1]), atWork: true, m, []) == .unsure, "拿不准")
check(decide([1, 0], atWork: true, m, [Example(id: "a", keep: false, feature: [1, 0])]) == .unsure, "移出过的相似照片不放入")
check(decide(normalized([1, 1]), atWork: true, m, [Example(id: "a", keep: true, feature: normalized([1, 1]))]) == .add, "手动加入过的相似照片放入")
check(decide([0, 1], atWork: false, m, [Example(id: "a", keep: true, feature: [0, 1])]) == .unsure, "把握很低时不因相似直接放入")
check(decide([1, 0], atWork: false, located: false, m, []) == .unsure, "没有定位的不自动放入")
check(decide([0, 1], atWork: false, located: false, m, []) == .skip, "没有定位且不像工作")
print("判断规则测试通过")

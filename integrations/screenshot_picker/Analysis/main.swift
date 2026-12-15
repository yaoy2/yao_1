import Foundation
import Darwin

// The analysis executable has no PhotoKit linkage or write access to the user's library.
umask(0o077)
let all: [Shot] = try loadJSON(Paths.manifest)
let records = try Record.read()
if CommandLine.arguments.contains("--layout") {
    try Layout.scan(all, records)
    exit(0)
}
let known = try Hint.read()
let todo = all.compactMap { shot -> Record? in
    guard let rec = records[shot.key], rec.belongs(to: shot),
          known[shot.key]?.sha != rec.sha else { return nil }
    return rec
}
let lock = NSLock()
if !Paths.fm.fileExists(atPath: Hint.url.path) { try Data().write(to: Hint.url, options: .withoutOverwriting) }
let out = try FileHandle(forWritingTo: Hint.url)
guard flock(out.fileDescriptor, LOCK_EX | LOCK_NB) == 0 else { exit(4) }
try out.seekToEnd()
try out.write(contentsOf: Data([10]))
var done = 0, failed = 0, withWords = 0, dy = 0
func report() {
    print("Checked \(done)/\(todo.count) · with text \(withWords) · possible Douyin \(dy) · failed \(failed)")
    fflush(stdout)
}
let queue = OperationQueue()
queue.qualityOfService = .utility
queue.maxConcurrentOperationCount = 3
let limiter = DispatchSemaphore(value: 15)
report()
for rec in todo {
    limiter.wait()
    queue.addOperation {
        defer { limiter.signal() }
        autoreleasepool {
            do {
                let data = try regularData(Paths.shots.appendingPathComponent(rec.file))
                guard digest(data) == rec.sha else { throw ScreenError("文件有变动。") }
                let img = try Imaging.decode(data, longest: 1260)
                let lines = try OCR.lines(img, coarse: true)
                let hint = Hint(key: rec.key, sha: rec.sha, lines: lines)
                try lock.withLock {
                    var bytes = try JSONEncoder().encode(hint)
                    bytes.append(10)
                    try out.write(contentsOf: bytes)
                    done += 1
                    if !lines.isEmpty { withWords += 1 }
                    if hint.douyin { dy += 1 }
                    if done == 10 || done % 100 == 0 {
                        try out.synchronize()
                        report()
                    }
                }
            } catch {
                lock.withLock { failed += 1 }
            }
        }
    }
}
queue.waitUntilAllOperationsAreFinished()
try out.synchronize()
try out.close()
report()
exit(failed > 0 ? 2 : 0)

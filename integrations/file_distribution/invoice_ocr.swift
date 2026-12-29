import Foundation
import Vision

guard CommandLine.arguments.count == 2 else { exit(2) }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans", "en-US"]
let handler = VNImageRequestHandler(url: URL(fileURLWithPath: CommandLine.arguments[1]))
do {
    try handler.perform([request])
    for line in request.results ?? [] {
        if let text = line.topCandidates(1).first?.string { print(text) }
    }
} catch {
    exit(1)
}

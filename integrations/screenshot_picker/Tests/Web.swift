#if SCREEN_FIXTURE
import AppKit
import WebKit

@MainActor func runFixture(_ page: WKWebView) {
    Task { @MainActor in
        do {
            let base = Paths.base
            let test = try String(contentsOfFile: ProcessInfo.processInfo.environment["CASE_JS"]!, encoding: .utf8)
            func evaluate(_ code: String) async throws -> Any? {
                try await page.callAsyncJavaScript(code, arguments: [:], in: nil, contentWorld: .page)
            }
            func screenshot(_ name: String) async throws {
                let image = try await page.takeSnapshot(configuration: nil)
                guard let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
                      let png = rep.representation(using: .png, properties: [:]) else {
                    throw ScreenError("WebKit snapshot failed")
                }
                try png.write(to: base.appendingPathComponent(name))
            }
            var loaded = false
            for _ in 0..<100 {
                if let ready = try? await evaluate("return !!document.body && document.body.dataset.ready === 'yes'"),
                   ready as? Bool == true { loaded = true; break }
                try await Task.sleep(nanoseconds: 120_000_000)
            }
            guard loaded else {
                let diagnostic = try await evaluate("return [location.href,document.body?.innerText.slice(-450),typeof window.webkit,typeof load]")
                print("Web view not ready", diagnostic ?? "no details")
                exit(4)
            }
            try await Task.sleep(nanoseconds: 750_000_000)
            try await screenshot("desktop.png")
            let result = try await evaluate(test)
            print(result ?? "no test output")
            try await screenshot("review.png")
            page.window?.setContentSize(NSSize(width: 950, height: 620))
            try await Task.sleep(nanoseconds: 350_000_000)
            try await screenshot("compact.png")
            let clipped = try await evaluate("return [document.body,document.getElementById('inspector'),document.querySelector('header')].filter(v=>v.scrollWidth>v.clientWidth+1).map(v=>v.tagName).join(',')")
            guard clipped as? String == "" else { throw ScreenError("Compact layout overflows") }
            exit(0)
        } catch {
            print("UI ERROR", error as NSError)
            exit(2)
        }
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 130) { print("UI timed out"); exit(9) }
}
#endif

import AppKit

func icon(_ pixels: Int) -> Data {
    let image = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
                                 bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                                 isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    defer { NSGraphicsContext.restoreGraphicsState() }
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: image)
    let k = CGFloat(pixels) / 1024
    let ctx = NSGraphicsContext.current!.cgContext
    ctx.scaleBy(x: k, y: k)
    let start = NSColor(srgbRed: 0.01, green: 0.29, blue: 0.30, alpha: 1)
    let finish = NSColor(srgbRed: 0.16, green: 0.69, blue: 0.57, alpha: 1)
    let tile = NSBezierPath(roundedRect: NSRect(x: 94, y: 94, width: 836, height: 836), xRadius: 186, yRadius: 186)
    NSGradient(starting: start, ending: finish)!.draw(in: tile, angle: 60)
    ctx.setLineWidth(45)
    ctx.setLineCap(.round)
    ctx.setStrokeColor(NSColor.white.cgColor)
    for _ in 0..<4 {
        ctx.move(to: CGPoint(x: 258, y: 379))
        ctx.addLine(to: CGPoint(x: 258, y: 304))
        ctx.addQuadCurve(to: CGPoint(x: 304, y: 258), control: CGPoint(x: 258, y: 258))
        ctx.addLine(to: CGPoint(x: 379, y: 258))
        ctx.strokePath()
        ctx.translateBy(x: 1024, y: 0)
        ctx.rotate(by: .pi / 2)
    }
    for (y, end) in [(620,660),(512,606),(404,532)] {
        ctx.move(to: CGPoint(x: 365, y: y))
        ctx.addLine(to: CGPoint(x: end, y: y))
        ctx.strokePath()
    }
    ctx.setFillColor(NSColor(srgbRed: 0.99, green: 0.8, blue: 0.41, alpha: 1).cgColor)
    ctx.fillEllipse(in: CGRect(x: 637, y: 360, width: 88, height: 88))
    return image.representation(using: .png, properties: [:])!
}

let dir = URL(fileURLWithPath: CommandLine.arguments[1])
for points in [16,32,128,256,512] {
    for factor in 1...2 {
        let suffix = factor == 2 ? "@2x" : ""
        let file = dir.appendingPathComponent("icon_\(points)x\(points)\(suffix).png")
        try icon(points * factor).write(to: file)
    }
}

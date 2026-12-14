import AppKit

// Render the same original vector mark at every macOS icon scale.
func raster(_ pixels: Int) throws -> Data {
    let image = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
                                 bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                 colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    defer { NSGraphicsContext.restoreGraphicsState() }
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: image)
    let scale = CGFloat(pixels) / 1024
    let context = NSGraphicsContext.current!.cgContext
    context.scaleBy(x: scale, y: scale)
    func shape(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ r: CGFloat) -> NSBezierPath {
        NSBezierPath(roundedRect: NSRect(x: x, y: y, width: w, height: h), xRadius: r, yRadius: r)
    }
    let sea = NSColor(srgbRed: 0.02, green: 0.35, blue: 0.38, alpha: 1)
    let mint = NSColor(srgbRed: 0.15, green: 0.76, blue: 0.66, alpha: 1)
    NSGradient(starting: sea, ending: mint)!.draw(in: shape(94, 94, 836, 836, 188), angle: 70)
    context.saveGState()
    context.translateBy(x: 515, y: 551)
    context.rotate(by: -0.17)
    NSColor.white.withAlphaComponent(0.5).setFill()
    shape(-253, -185, 540, 403, 63).fill()
    context.restoreGState()
    NSColor.white.setFill()
    shape(218, 302, 545, 406, 66).fill()
    NSGradient(starting: mint, ending: sea)!.draw(in: shape(257, 370, 467, 300, 34), angle: 90)
    NSColor.white.setFill()
    NSBezierPath(ovalIn: NSRect(x: 555, y: 533, width: 94, height: 94)).fill()
    let peaks = NSBezierPath()
    peaks.move(to: .init(x: 257, y: 412))
    for p in [(390, 560), (502, 436), (560, 483), (710, 355), (257, 355)] {
        peaks.line(to: .init(x: p.0, y: p.1))
    }
    peaks.close()
    peaks.fill()
    NSColor(srgbRed: 1, green: 0.78, blue: 0.28, alpha: 1).setFill()
    NSBezierPath(ovalIn: NSRect(x: 551, y: 206, width: 278, height: 278)).fill()
    sea.setStroke()
    let check = NSBezierPath()
    check.move(to: .init(x: 622, y: 344))
    check.line(to: .init(x: 674, y: 291))
    check.line(to: .init(x: 765, y: 401))
    check.lineWidth = 33
    check.lineJoinStyle = .round
    check.lineCapStyle = .round
    check.stroke()
    return image.representation(using: .png, properties: [:])!
}

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
for base in [16, 32, 128, 256, 512] {
    for scale in 1...2 {
        let suffix = scale == 1 ? "" : "@2x"
        let name = "icon_\(base)x\(base)\(suffix).png"
        try raster(base * scale).write(to: folder.appendingPathComponent(name))
    }
}

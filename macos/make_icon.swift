import AppKit
import Foundation

guard CommandLine.arguments.count > 1 else {
    fputs("Usage: make_icon <output_png_path>\n", stderr)
    exit(1)
}

let outPath = CommandLine.arguments[1]
let size = 1024
let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: size,
    pixelsHigh: size,
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
)!

NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)

let rect = NSRect(x: 0, y: 0, width: size, height: size)
let insetRect = rect.insetBy(dx: 64, dy: 64)
let bgPath = NSBezierPath(roundedRect: insetRect, xRadius: 210, yRadius: 210)

let gradient = NSGradient(
    colors: [
        NSColor(red: 0.90, green: 0.04, blue: 0.08, alpha: 1.0),
        NSColor(red: 0.58, green: 0.02, blue: 0.05, alpha: 1.0),
    ]
)!
gradient.draw(in: bgPath, angle: -65)

// Subtle inner dark vignette
NSColor(white: 0.0, alpha: 0.16).setStroke()
bgPath.lineWidth = 10
bgPath.stroke()

// Bold white 'M' emblem
let text = "M" as NSString
let font = NSFont.systemFont(ofSize: 600, weight: .black)
let shadow = NSShadow()
shadow.shadowColor = NSColor(white: 0.0, alpha: 0.45)
shadow.shadowBlurRadius = 28
shadow.shadowOffset = NSSize(width: 0, height: -12)

let attrs: [NSAttributedString.Key: Any] = [
    .font: font,
    .foregroundColor: NSColor.white,
    .shadow: shadow,
]
let textSize = text.size(withAttributes: attrs)
let textRect = NSRect(
    x: (CGFloat(size) - textSize.width) / 2.0,
    y: (CGFloat(size) - textSize.height) / 2.0 - 18,
    width: textSize.width,
    height: textSize.height
)
text.draw(in: textRect, withAttributes: attrs)

NSGraphicsContext.restoreGraphicsState()

guard let pngData = rep.representation(using: .png, properties: [:]) else {
    fputs("Failed to encode PNG\n", stderr)
    exit(1)
}
try pngData.write(to: URL(fileURLWithPath: outPath))

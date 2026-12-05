import AppKit
import Foundation

let size = NSSize(width: 600, height: 360)
let image = NSImage(size: size)
image.lockFocus()
NSColor(calibratedWhite: 0.08, alpha: 1).setFill()
NSBezierPath(rect: NSRect(origin: .zero, size: size)).fill()
let attributes: [NSAttributedString.Key: Any] = [
    .font: NSFont.systemFont(ofSize: 17, weight: .medium),
    .foregroundColor: NSColor.white
]
("Media Converter · by Scale One Lab" as NSString).draw(at: NSPoint(x: 28, y: 30), withAttributes: attributes)
image.unlockFocus()
let bitmap = NSBitmapImageRep(data: image.tiffRepresentation!)!
try bitmap.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))

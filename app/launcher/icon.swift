import AppKit
// Draws the app icon: a soft card with three pastel bars.
let size = 1024.0
let img = NSImage(size: NSSize(width: size, height: size))
img.lockFocus()
let bg = NSBezierPath(roundedRect: NSRect(x: 80, y: 80, width: 864, height: 864), xRadius: 190, yRadius: 190)
NSColor(red: 0.98, green: 0.97, blue: 0.95, alpha: 1).setFill(); bg.fill()
NSColor(red: 0.86, green: 0.83, blue: 0.79, alpha: 1).setStroke(); bg.lineWidth = 10; bg.stroke()
let bars: [(Double, NSColor)] = [(300, NSColor(red: 0.66, green: 0.78, blue: 0.91, alpha: 1)),
                                  (470, NSColor(red: 0.97, green: 0.85, blue: 0.55, alpha: 1)),
                                  (620, NSColor(red: 0.71, green: 0.85, blue: 0.66, alpha: 1))]
for (i, (h, c)) in bars.enumerated() {
  c.setFill()
  NSBezierPath(roundedRect: NSRect(x: 230 + Double(i) * 205, y: 230, width: 155, height: h), xRadius: 30, yRadius: 30).fill()
}
img.unlockFocus()
let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))

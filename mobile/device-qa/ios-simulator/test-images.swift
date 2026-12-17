// Synthetic type samples for the host OCR test. No app or Simulator is involved.
import CoreGraphics
import CoreText
import Foundation
import ImageIO

let output = URL(fileURLWithPath: CommandLine.arguments[1])
let width = 1320
let height = 2868

func draw(_ name: String, dark: Bool, lines: [String]) {
    let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                            bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    context.setFillColor(gray: dark ? 0.1 : 1, alpha: 1)
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))

    func label(_ text: String, y: CGFloat, bold: Bool = false) {
        let font = CTFontCreateUIFontForLanguage(
            bold ? .emphasizedSystem : .system, bold ? 54 : 37.5, nil)!
        let color = CGColor(gray: dark ? 0.76 : 0.35, alpha: 1)
        let string = NSAttributedString(string: text, attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): font,
            NSAttributedString.Key(kCTForegroundColorAttributeName as String): color
        ])
        context.textPosition = CGPoint(x: 126, y: CGFloat(height) - y * 3)
        CTLineDraw(CTLineCreateWithAttributedString(string), context)
    }

    label("ClearSign", y: 96, bold: true)
    label("Independent transaction verification", y: 115)
    for (index, text) in lines.enumerated() {
        label(text, y: 158 + CGFloat(index) * 18)
    }
    label("SAFE TRANSACTION", y: 227)
    label("Review the signed fields", y: 250, bold: true)
    label("Example", y: 800)  // Below the OCR region
    let url = output.appendingPathComponent(name + ".png")
    let destination = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil)!
    CGImageDestinationAddImage(destination, context.makeImage()!, nil)
    precondition(CGImageDestinationFinalize(destination))
}

draw("ready", dark: false, lines: ["Rust engine loaded. Reviews stay on this device."])
draw("wrapped", dark: true, lines: ["Rust engine loaded. Reviews stay", "on this device."])
draw("preview", dark: false, lines: ["Native engine unavailable in this preview build."])
draw("incomplete", dark: true, lines: ["Rust engine loaded."])

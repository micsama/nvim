import CoreGraphics
import CoreText
import Foundation
import ImageIO
import UniformTypeIdentifiers

@main struct Icon {
  static func main() {
    let c = CGContext(
      data: nil, width: 36, height: 36, bitsPerComponent: 8, bytesPerRow: 0,
      space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    c.setFillColor(CGColor(gray: 0, alpha: 1))
    c.addPath(
      CGPath(
        roundedRect: CGRect(x: 1, y: 1, width: 34, height: 34), cornerWidth: 8, cornerHeight: 8,
        transform: nil))
    c.fillPath()
    c.setBlendMode(.destinationOut)
    let font = CTFontCreateWithName("PingFangSC-Semibold" as CFString, 25, nil)
    let line = CTLineCreateWithAttributedString(
      NSAttributedString(
        string: "鹤", attributes: [NSAttributedString.Key(kCTFontAttributeName as String): font]))
    c.textPosition = CGPoint(x: 5.5, y: 8.5)
    CTLineDraw(line, c)
    let dest = CGImageDestinationCreateWithURL(
      URL(fileURLWithPath: CommandLine.arguments[1]) as CFURL, UTType.tiff.identifier as CFString,
      1, nil)!
    CGImageDestinationAddImage(
      dest, c.makeImage()!,
      [kCGImagePropertyDPIWidth: 144, kCGImagePropertyDPIHeight: 144] as CFDictionary)
    precondition(CGImageDestinationFinalize(dest))
  }
}

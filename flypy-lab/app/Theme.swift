import AppKit

// 0 is adaptive, 1...3 are the existing palettes, -1 uses IMKCandidates.
enum HostTheme {
  static func style(for host: String?, defaults: UserDefaults = .standard) -> Int {
    let appKey = host.flatMap { $0.isEmpty ? nil : "theme." + $0 }
    let key = appKey.flatMap { defaults.object(forKey: $0) == nil ? nil : $0 } ?? "skin"
    guard defaults.object(forKey: key) != nil else {
      #if CURSOR
        return 0
      #else
        return -1
      #endif
    }
    let value = defaults.integer(forKey: key)
    return (-1...Skin.examples.count).contains(value) ? value : 0
  }

  static func set(_ style: Int, for host: String?, defaults: UserDefaults = .standard) {
    let key = host.flatMap { $0.isEmpty ? nil : "theme." + $0 } ?? "skin"
    defaults.set(style, forKey: key)
  }

  // Use a representative hue only. This is not access to the app's private theme.
  // This runs on activation, outside of key handling. Ignore grey and transparent pixels.
  static func tint(_ icon: NSImage?) -> NSColor? {
    guard let icon,
      let bitmap = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: 24,
        pixelsHigh: 24, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
      let context = NSGraphicsContext(bitmapImageRep: bitmap)
    else { return nil }
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    icon.draw(
      in: NSRect(x: 0, y: 0, width: 24, height: 24), from: .zero, operation: .copy, fraction: 1)
    NSGraphicsContext.restoreGraphicsState()
    var weights = [CGFloat](repeating: 0, count: 24)
    for y in 0..<24 {
      for x in 0..<24 {
        guard let color = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.sRGB),
          color.alphaComponent > 0.7, color.saturationComponent > 0.28,
          color.brightnessComponent > 0.36
        else { continue }
        let bucket = Int((color.hueComponent * 24).rounded()) % 24
        weights[bucket] += color.saturationComponent * color.brightnessComponent
      }
    }
    guard let hue = weights.indices.max(by: { weights[$0] < weights[$1] }),
      weights[hue] > 12
    else { return nil }
    return NSColor(hue: CGFloat(hue) / 24, saturation: 0.84, brightness: 0.86, alpha: 1)
  }

  static func adaptive(
    appearance: NSAppearance, background: NSColor? = nil,
    foreground: NSColor? = nil, accent: NSColor? = nil
  ) -> Skin {
    var dark = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
    var selection = 0x086CEF
    var active = 0xFFFFFF
    appearance.performAsCurrentDrawingAppearance {
      func luminance(_ c: NSColor) -> CGFloat {
        func linear(_ v: CGFloat) -> CGFloat {
          v <= 0.04045 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * linear(c.redComponent) + 0.7152 * linear(c.greenComponent)
          + 0.0722 * linear(c.blueComponent)
      }
      if let bg = background?.usingColorSpace(.sRGB), bg.alphaComponent > 0.8 {
        dark = luminance(bg) < 0.28
      } else if let fg = foreground?.usingColorSpace(.sRGB), fg.alphaComponent > 0.8,
        fg.saturationComponent < 0.22
      {
        if luminance(fg) > 0.75 { dark = true }
        if luminance(fg) < 0.08 { dark = false }
      }
      if let c = (accent ?? NSColor.controlAccentColor).usingColorSpace(.sRGB) {
        func byte(_ v: CGFloat) -> Int { Int((min(1, max(0, v)) * 255).rounded()) }
        selection =
          (byte(c.redComponent) << 16) | (byte(c.greenComponent) << 8) | byte(c.blueComponent)
        if luminance(c) > 0.4 {
          active = 0x112238
        } else {
          let factor = min(1, sqrt(0.17 / max(luminance(c), 0.001)))
          selection =
            (byte(c.redComponent * factor) << 16) | (byte(c.greenComponent * factor) << 8)
            | byte(c.blueComponent * factor)
        }
      }
    }
    let base = Skin.examples[dark ? 2 : 0]
    return Skin(
      name: "自动", bg: base.bg, border: base.border, text: base.text,
      muted: base.muted, selection: selection, active: active, canvas: base.canvas)
  }
}

import AppKit

// What the candidate window is made of. Shared by every application.
enum Material: Int, CaseIterable, Codable {
  case glass, frosted, solid, soft
  var name: String { ["液态玻璃", "磨砂", "纯色", "柔光玻璃"][rawValue] }
  var isGlass: Bool { self == .glass || self == .soft }
  static let hasGlass: Bool = {
    #if compiler(>=6.2)
    if #available(macOS 26.0, *) { return true }
    #endif
    return false
  }()
  static var choices: [Material] { [.glass, .soft, .frosted, .solid].filter { !$0.isGlass || hasGlass } }
  static var allowed: Bool { !NSWorkspace.shared.accessibilityDisplayShouldReduceTransparency }
  /// The surface to build. The accessibility setting always wins over the saved choice.
  var effective: Material {
    if !Self.allowed { return .solid }
    return isGlass && !Self.hasGlass ? .frosted : self
  }
}

/// The application settles the color. White and black are for those who want none.
enum Palette: String, CaseIterable, Codable {
  case app, white, black
  var name: String {
    switch self {
    case .app: return "跟随应用"
    case .white: return "白"
    case .black: return "黑"
    }
  }
}

/// Colors for the application being typed in. There is nothing to set per application.
enum HostTheme {
  /// What the icon settles. No color means graphite, not the system accent.
  struct Accent {
    var color: NSColor?
    var dark = false
  }

  private static var accents: [String: Accent] = [:]
  // Runs on activation, outside of key handling. Each icon is sampled once.
  static func accent(for host: String?) -> Accent? {
    guard let host, !host.isEmpty else { return nil }
    if let known = accents[host] { return known }
    let app = NSRunningApplication.runningApplications(withBundleIdentifier: host).first
    let value = accent(of: app?.icon)
    accents[host] = value
    return value
  }

  // The average color of the icon's dominant hue. This is not access to the app's private theme.
  static func accent(of icon: NSImage?) -> Accent? {
    let side = 32
    guard let icon,
      let bitmap = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: side, pixelsHigh: side, bitsPerSample: 8,
        samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
        bytesPerRow: 0, bitsPerPixel: 0),
      let context = NSGraphicsContext(bitmapImageRep: bitmap)
    else { return nil }
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    icon.draw(
      in: NSRect(x: 0, y: 0, width: side, height: side), from: .zero, operation: .copy, fraction: 1)
    NSGraphicsContext.restoreGraphicsState()
    let count = 24
    var weights = [CGFloat](repeating: 0, count: count)
    var sums = [SIMD3<Double>](repeating: .zero, count: count)
    var opaque: CGFloat = 0
    var black: CGFloat = 0
    for y in 0..<side {
      for x in 0..<side {
        guard let c = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.sRGB), c.alphaComponent > 0.7
        else { continue }
        opaque += 1
        if luminance(c) < 0.05 { black += 1 }
        guard c.saturationComponent > 0.25, c.brightnessComponent > 0.3 else { continue }
        let i = Int((c.hueComponent * CGFloat(count)).rounded()) % count
        let w = c.saturationComponent * c.brightnessComponent
        weights[i] += w
        sums[i] += SIMD3(Double(c.redComponent), Double(c.greenComponent), Double(c.blueComponent)) * Double(w)
      }
    }
    guard opaque > 0 else { return nil }
    let dark = black > opaque * 0.5
    // A hue near a bucket edge is split in two, so judge each with its neighbors.
    func near(_ i: Int) -> [Int] { [(i + count - 1) % count, i, (i + 1) % count] }
    func mass(_ i: Int) -> CGFloat { near(i).reduce(0) { $0 + weights[$1] } }
    guard let best = weights.indices.max(by: { mass($0) < mass($1) }), mass(best) > opaque * 0.05
    else { return Accent(dark: dark) }
    let mean = near(best).reduce(SIMD3<Double>.zero) { $0 + sums[$1] } / Double(mass(best))
    let c = NSColor(srgbRed: mean.x, green: mean.y, blue: mean.z, alpha: 1)
    return Accent(
      color: NSColor(
        colorSpace: .sRGB, hue: c.hueComponent, saturation: min(1, max(0.72, c.saturationComponent * 1.25)),
        brightness: min(1, max(0.7, c.brightnessComponent * 1.08)), alpha: 1),
      dark: dark)
  }

  private static func luminance(_ c: NSColor) -> CGFloat {
    func linear(_ v: CGFloat) -> CGFloat {
      v <= 0.04045 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4)
    }
    return 0.2126 * linear(c.redComponent) + 0.7152 * linear(c.greenComponent)
      + 0.0722 * linear(c.blueComponent)
  }

  static func adaptive(
    appearance: NSAppearance, background: NSColor? = nil, foreground: NSColor? = nil,
    accent: Accent? = nil
  ) -> Skin {
    var dark = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
    var selection = 0x086CEF
    var active = 0xFFFFFF
    var wash: CGFloat = 0
    let look = Look.current
    // A mostly black icon settles on dark. Others go by the text of the host, then the system.
    let settled = look.palette == .app ? (accent?.dark == true ? true : nil) : look.palette == .black
    let accent = look.palette == .app ? accent : Accent()
    appearance.performAsCurrentDrawingAppearance {
      if let bg = background?.usingColorSpace(.sRGB), bg.alphaComponent > 0.8 {
        dark = luminance(bg) < 0.28
      } else if let fg = foreground?.usingColorSpace(.sRGB), fg.alphaComponent > 0.8,
        fg.saturationComponent < 0.22
      {
        if luminance(fg) > 0.75 { dark = true }
        if luminance(fg) < 0.08 { dark = false }
      }
      if let settled { dark = settled }
      let color: NSColor
      if let accent {
        guard let c = accent.color else {
          selection = dark ? 0xE3E5EA : 0x3B3E46
          active = dark ? 0x1D1F24 : 0xFFFFFF
          return
        }
        color = c
        wash = dark ? 0.10 : 0.06
      } else {
        color = .controlAccentColor
      }
      guard var c = color.usingColorSpace(.sRGB) else { return }
      if look.saturation != 1 {
        c = NSColor(
          colorSpace: .sRGB, hue: c.hueComponent, saturation: min(1, c.saturationComponent * look.saturation),
          brightness: c.brightnessComponent, alpha: 1)
      }
      // White text needs a dark enough pill. Yellow and similar hues take dark text instead.
      let light = luminance(c)
      let factor = light > 0.4 ? 1 : min(1, sqrt(0.18 / max(light, 0.001)))
      func byte(_ v: CGFloat) -> Int { Int((min(1, max(0, v * factor)) * 255).rounded()) }
      selection = (byte(c.redComponent) << 16) | (byte(c.greenComponent) << 8) | byte(c.blueComponent)
      if light > 0.4 { active = 0x112238 }
    }
    let base = Skin.examples[dark ? 1 : 0]
    return Skin(
      name: "跟随应用", bg: mix(base.bg, selection, wash), border: mix(base.border, selection, wash * 2),
      text: base.text, muted: base.muted, selection: selection, active: active, canvas: base.canvas)
  }
}

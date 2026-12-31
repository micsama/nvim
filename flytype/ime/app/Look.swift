import AppKit

/// Appearance the user can tune. Every value is clamped to a range that stays readable.
struct Look: Codable, Equatable {
  var material = Material.glass
  var custom: Int?  // nil follows the application icon.
  var tone = Tone.auto  // Only used with a custom color.
  var saturation = 1.0
  var tint = 0.16
  var gradient = 0.5
  var angle = 20.0
  var opacity = 0.7
  var clarity = 0.6  // Base coat, plus a faint soft edge on the text.
  var grain = 0.0
  var coarse = 1.0

  static let saturationRange = 0.4...1.5
  static let tintRange = 0.0...0.45
  static let gradientRange = 0.0...1.0
  static let angleRange = 0.0...360.0
  static let opacityRange = 0.3...1.0
  static let clarityRange = 0.0...1.0
  static let grainRange = 0.0...1.0
  static let coarseRange = 1.0...2.0

  static let changed = Notification.Name("FlyLookChanged")
  // One domain for the trial and the input method, so a look tuned in either applies to both.
  private static let store = UserDefaults(suiteName: "local.flypylab.Look") ?? .standard
  private static func load() -> Look {
    guard let data = store.data(forKey: "look"),
      let saved = try? JSONDecoder().decode(Look.self, from: data)
    else { return Look() }
    return saved.clamped
  }
  private static var value = load()
  static var current: Look {
    get { value }
    set {
      let next = newValue.clamped
      guard next != value else { return }
      value = next
      if let data = try? JSONEncoder().encode(next) { store.set(data, forKey: "look") }
      NotificationCenter.default.post(name: changed, object: nil)
    }
  }
  /// Picks up changes made by the other process.
  static func reload() {
    let next = load()
    guard next != value else { return }
    value = next
    NotificationCenter.default.post(name: changed, object: nil)
  }
  private var clamped: Look {
    func fit(_ v: Double, _ r: ClosedRange<Double>) -> Double { min(r.upperBound, max(r.lowerBound, v)) }
    var l = self
    l.custom = custom.map { $0 & 0xFFFFFF }
    l.saturation = fit(saturation, Self.saturationRange)
    l.tint = fit(tint, Self.tintRange)
    l.gradient = fit(gradient, Self.gradientRange)
    l.angle = fit(angle, Self.angleRange)
    l.opacity = fit(opacity, Self.opacityRange)
    l.clarity = fit(clarity, Self.clarityRange)
    l.grain = fit(grain, Self.grainRange)
    l.coarse = fit(coarse, Self.coarseRange)
    return l
  }
}

extension Look {
  // A field missing from an older save keeps its default instead of discarding the rest.
  init(from decoder: Decoder) throws {
    self.init()
    let c = try decoder.container(keyedBy: CodingKeys.self)
    material = try c.decodeIfPresent(Material.self, forKey: .material) ?? material
    custom = try c.decodeIfPresent(Int.self, forKey: .custom)
    tone = try c.decodeIfPresent(Tone.self, forKey: .tone) ?? tone
    func read(_ key: CodingKeys, _ path: WritableKeyPath<Look, Double>) throws {
      if let v = try c.decodeIfPresent(Double.self, forKey: key) { self[keyPath: path] = v }
    }
    try read(.saturation, \.saturation)
    try read(.tint, \.tint)
    try read(.gradient, \.gradient)
    try read(.angle, \.angle)
    try read(.opacity, \.opacity)
    try read(.clarity, \.clarity)
    try read(.grain, \.grain)
    try read(.coarse, \.coarse)
  }
}

/// Color, gradient and grain between the surface and the text.
final class Wash: NSView {
  private let color = CAGradientLayer()
  private let grain = CALayer()
  init(radius: CGFloat) {
    super.init(frame: .zero)
    wantsLayer = true
    layer?.cornerRadius = radius
    layer?.cornerCurve = .continuous
    layer?.masksToBounds = true
    layer?.addSublayer(color)
    layer?.addSublayer(grain)
    grain.contentsGravity = .topLeft
    grain.magnificationFilter = .nearest
    grain.masksToBounds = true
  }
  required init?(coder: NSCoder) { nil }
  override func layout() {
    super.layout()
    CATransaction.begin()
    CATransaction.setDisableActions(true)
    color.frame = bounds
    grain.frame = bounds
    CATransaction.commit()
  }
  func apply(_ look: Look, _ skin: Skin) {
    CATransaction.begin()
    CATransaction.setDisableActions(true)
    layer?.backgroundColor = look.material.effective == .glass
      ? paint(skin.bg, look.clarity * 0.55).cgColor : nil
    let far = Self.turn(skin.selection, by: 70 * look.gradient)
    color.colors = [
      vivid(skin.selection, look.tint), vivid(far, look.tint * (1 - 0.5 * look.gradient)),
    ]
    let r = look.angle * .pi / 180
    let d = CGPoint(x: cos(r) / 2, y: sin(r) / 2)
    color.startPoint = CGPoint(x: 0.5 - d.x, y: 0.5 - d.y)
    color.endPoint = CGPoint(x: 0.5 + d.x, y: 0.5 + d.y)
    grain.isHidden = look.grain == 0
    if look.grain > 0 {
      if grain.contents == nil { grain.contents = Self.noise }
      grain.contentsScale = 2 / look.coarse
      grain.opacity = Float(look.grain * 0.2)
    }
    CATransaction.commit()
  }
  static func turn(_ value: Int, by degrees: Double) -> Int {
    guard let c = paint(value).usingColorSpace(.sRGB) else { return value }
    return hex(
      NSColor(
        colorSpace: .sRGB, hue: (c.hueComponent + degrees / 360).truncatingRemainder(dividingBy: 1),
        saturation: c.saturationComponent, brightness: c.brightnessComponent, alpha: 1))
  }
  // Large enough for the widest expanded list, so there is no tile seam. Built on first use.
  static let noise: CGImage? = {
    let width = 2240, height = 520
    var seed: UInt64 = 0x9E37_79B9_7F4A_7C15
    var bytes = [UInt8](repeating: 0, count: width * height * 2)
    for i in 0..<(width * height) {
      seed ^= seed << 13
      seed ^= seed >> 7
      seed ^= seed << 17
      let alpha = UInt8(truncatingIfNeeded: seed >> 24)
      bytes[i * 2] = seed >> 40 & 1 == 0 ? 0 : alpha  // Premultiplied black or white.
      bytes[i * 2 + 1] = alpha
    }
    guard let data = CGDataProvider(data: Data(bytes) as CFData) else { return nil }
    return CGImage(
      width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 16, bytesPerRow: width * 2,
      space: CGColorSpaceCreateDeviceGray(),
      bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
      provider: data, decode: nil, shouldInterpolate: false, intent: .defaultIntent)
  }()
}

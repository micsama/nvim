import AppKit

/// What the user chooses: color, surface and motion. Everything else is tuned here once.
struct Look: Codable, Equatable {
  var palette = Palette.app
  var depth = 0.5  // How strong the color is. The middle is the tuned default.
  var material = Material.glass
  var clear = 0.5  // How much of what is behind shows through. The middle is the tuned default.
  var grain = 0.0  // Lies on top of any material.
  var motion = Motion.lively
  var charm = ""

  var saturation: Double { 0.5 + depth }
  var tint: Double { 0.32 * depth }
  static let opacity = 0.7  // Clear glass only.
  static let edge: Float = 0.42  // A faint soft edge on the text.
  /// How opaque the coat of the window color is on this surface.
  func coat(_ surface: Material, dark: Bool) -> Double {
    let more = 0.5 - clear
    switch surface {
    case .glass: return 0.33 + more * 0.6
    case .soft: return (dark ? 0.55 : 0.65) + more * 0.6
    case .frosted: return 0.55 + more * 0.8
    case .solid: return 1
    }
  }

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
    var l = self
    for path in [\Look.depth, \.clear, \.grain] { l[keyPath: path] = min(1, max(0, self[keyPath: path])) }
    if !CharmView.choices.contains(charm) { l.charm = "" }
    return l
  }
}

extension Look {
  // Read one by one, so a missing or outdated field keeps its default instead of discarding the rest.
  init(from decoder: Decoder) throws {
    self.init()
    let c = try decoder.container(keyedBy: CodingKeys.self)
    func read<T: Decodable>(_ key: CodingKeys, _ path: WritableKeyPath<Look, T>) {
      if let v = try? c.decodeIfPresent(T.self, forKey: key) { self[keyPath: path] = v }
    }
    read(.palette, \.palette)
    read(.depth, \.depth)
    read(.material, \.material)
    read(.clear, \.clear)
    read(.grain, \.grain)
    read(.motion, \.motion)
    read(.charm, \.charm)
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
      ? paint(skin.bg, look.coat(.glass, dark: skin.dark)).cgColor : nil
    let far = Self.turn(skin.selection, by: 35)
    color.colors = [
      vivid(skin.selection, look.tint), vivid(far, look.tint * 0.75),
    ]
    let r = 20 * Double.pi / 180
    let d = CGPoint(x: cos(r) / 2, y: sin(r) / 2)
    color.startPoint = CGPoint(x: 0.5 - d.x, y: 0.5 - d.y)
    color.endPoint = CGPoint(x: 0.5 + d.x, y: 0.5 + d.y)
    let grainy = look.grain > 0 && Material.allowed
    grain.isHidden = !grainy
    if grainy, grain.contents == nil {
      grain.contents = Self.noise
      grain.contentsScale = 2
    }
    grain.opacity = Float(look.grain * 0.2)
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

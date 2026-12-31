import AppKit

/// How lively the candidate window is. Fast typing must not pull the eye, so nothing here plays on
/// every key, and words only fade in or settle by a few points. They never scale or bounce.
/// Effects only add animations. The window is there and usable from the first frame.
enum Motion: String, CaseIterable, Codable {
  case quiet, lively, bouncy
  var name: String {
    switch self {
    case .quiet: return "安静"
    case .lively: return "灵动"
    case .bouncy: return "Q 弹"
    }
  }
  /// The accessibility setting always wins over the saved choice.
  static var allowed: Bool { !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

  /// The selection on its way to another word.
  func glide(_ path: String, from: Any) -> CAAnimation {
    Self.spring(path, from: from, stiffness: 620, damping: self == .bouncy ? 0.55 : 0.8)
  }
  /// The window has just appeared. It grows away from the line being typed in.
  func appear(words: CALayer, pills: [CALayer], above: Bool) {
    guard self != .quiet, Self.allowed else { return }
    words.add(Self.fade(0.08), forKey: "appearFade")
    if self == .bouncy {
      for pill in pills { Self.jelly(pill, 0.12) }
    } else {
      words.add(Self.settle(from: above ? -2.5 : 2.5), forKey: "appear")
    }
  }
  /// New rows arrive from the side they come from. The selected word stays where it is.
  func turn(_ rows: CALayer, back: Bool) {
    guard self != .quiet, Self.allowed else { return }
    rows.add(Self.settle(from: back ? 4 : -4), forKey: "slide")
    rows.add(Self.fade(0.1), forKey: "slideIn")
  }
  /// Squashed and let go. Width and height swing against each other, as in something soft.
  static func jelly(_ layer: CALayer, _ amount: Double) {
    layer.add(spring("transform.scale.x", from: 1 + amount * 0.6, to: 1, stiffness: 1100, damping: 0.48), forKey: "jellyX")
    layer.add(spring("transform.scale.y", from: 1 - amount, to: 1, stiffness: 1100, damping: 0.48), forKey: "jellyY")
  }
  /// Damping is a ratio: 1 arrives without passing the target.
  static func spring(_ path: String, from: Any, to: Any? = nil, stiffness: Double, damping: Double) -> CAAnimation {
    let a = CASpringAnimation(keyPath: path)
    a.fromValue = from
    a.toValue = to
    a.stiffness = stiffness
    a.damping = 2 * sqrt(stiffness) * damping
    a.duration = a.settlingDuration
    return smooth(a)
  }
  private static func settle(from away: Double) -> CAAnimation {
    spring("transform.translation.y", from: away, to: 0, stiffness: 1500, damping: 1)
  }
  /// Never from fully clear, so the words can be read from the first frame.
  private static func fade(_ seconds: Double) -> CAAnimation {
    let a = CABasicAnimation(keyPath: "opacity")
    a.fromValue = 0.5
    a.toValue = 1
    a.duration = seconds
    a.timingFunction = CAMediaTimingFunction(name: .easeOut)
    return smooth(a)
  }
  /// Asks for the display's full rate. Without this it may run at 60 on a 120 Hz screen.
  private static func smooth(_ a: CAAnimation) -> CAAnimation {
    a.preferredFrameRateRange = CAFrameRateRange(minimum: 80, maximum: 120, preferred: 120)
    return a
  }
}

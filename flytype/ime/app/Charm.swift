import AppKit

/// A small sticker at the tail of the candidate window that reacts to typing.
/// Eyes stay on the caret and the first word, so what is playful happens here, at the far end.
final class CharmView: NSView {
  static let choices = ["", "🐱", "🐰", "🐻", "🐣", "🔔"]
  enum Event { case appear, key, turn }
  private static let side: CGFloat = 44
  private let bit = CALayer()
  private var shown = ""
  init() {
    super.init(frame: NSRect(x: 0, y: 0, width: Self.side, height: Self.side))
    wantsLayer = true
    bit.bounds = NSRect(x: 0, y: 0, width: 22, height: 22)
    bit.contentsGravity = .resizeAspect
    bit.shadowOpacity = 0.25
    bit.shadowRadius = 2
    bit.shadowOffset = CGSize(width: 0, height: -1)
    layer?.addSublayer(bit)
  }
  required init?(coder: NSCoder) { nil }
  override func hitTest(_ point: NSPoint) -> NSView? { nil }
  /// Where it goes on a candidate window with this frame.
  static func origin(on frame: NSRect, above: Bool) -> NSPoint {
    NSPoint(x: frame.maxX - 26 - side / 2, y: (above ? frame.maxY + 6 : frame.minY - 6) - side / 2)
  }
  /// Hangs below the window, or sits on top when the text being typed is below it.
  func show(_ glyph: String, above: Bool) {
    CATransaction.begin()
    CATransaction.setDisableActions(true)
    bit.anchorPoint = CGPoint(x: 0.5, y: above ? 0 : 1)
    bit.position = CGPoint(x: Self.side / 2, y: Self.side / 2 + (above ? -11 : 11))
    if glyph != shown {
      shown = glyph
      bit.contents = glyph.isEmpty ? nil : Self.image(glyph)
    }
    CATransaction.commit()
  }
  func react(_ event: Event) {
    guard Motion.allowed, !shown.isEmpty, Look.current.motion != .quiet else { return }
    switch event {
    case .key: Motion.jelly(bit, 0.14)
    case .turn:
      bit.add(Motion.spring("transform.rotation.z", from: 0.12, to: 0, stiffness: 620, damping: 0.5), forKey: "tilt")
    case .appear:
      bit.add(Motion.spring("transform.scale", from: 0.7, to: 1, stiffness: 620, damping: 0.6), forKey: "pop")
    }
  }
  private static func image(_ glyph: String) -> NSImage {
    let text = NSAttributedString(string: glyph, attributes: [.font: NSFont.systemFont(ofSize: 36)])
    return NSImage(size: text.size(), flipped: false) { _ in
      text.draw(at: .zero)
      return true
    }
  }
}

/// The sticker's own window. It is only created once a charm is chosen.
final class CharmWindow {
  private let view = CharmView()
  private lazy var panel: NSPanel = {
    let p = NSPanel(
      contentRect: view.frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
    p.isOpaque = false
    p.backgroundColor = .clear
    p.hasShadow = false
    p.ignoresMouseEvents = true
    p.level = .popUpMenu
    p.hidesOnDeactivate = false
    p.isReleasedWhenClosed = false
    p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
    p.contentView = view
    return p
  }()
  private var shown = false
  func show(_ glyph: String, on parent: NSWindow, frame: NSRect, above: Bool) {
    guard !glyph.isEmpty else { return hide() }
    view.show(glyph, above: above)
    if !shown {
      shown = true
      parent.addChildWindow(panel, ordered: .above)
    }
    pin(to: frame, above: above)
  }
  func pin(to frame: NSRect, above: Bool) {
    if shown { panel.setFrameOrigin(CharmView.origin(on: frame, above: above)) }
  }
  func react(_ event: CharmView.Event) { if shown { view.react(event) } }
  func hide() {
    guard shown else { return }
    shown = false
    panel.parent?.removeChildWindow(panel)
    panel.orderOut(nil)
  }
}

import AppKit

private enum Shape {
  static let window: CGFloat = 18
  // Concentric with the window, which keeps 5 pt around the cells.
  static let cell: CGFloat = 13
}

/// Moves a layer without implicit animation, or lets it glide from wherever it is on screen.
private func move(_ layer: CALayer, to rect: NSRect, spring: Bool, lift: CGFloat = 0) {
  let shown = layer.presentation() ?? layer
  var from = shown.position
  from.y += lift
  let size = shown.bounds.size
  CATransaction.begin()
  CATransaction.setDisableActions(true)
  layer.removeAllAnimations()
  layer.frame = rect
  layer.isHidden = rect.isEmpty  // An empty layer with round corners can leave a speck.
  CATransaction.commit()
  guard spring, size.width > 0 else { return }
  for (path, value) in [
    ("position", NSValue(point: from)), ("bounds.size", NSValue(size: size)),
  ] {
    layer.add(Look.current.motion.glide(path, from: value), forKey: path)
  }
}

/// One pass of candidate text. The lit pass is only visible through the selection pill.
private final class Ink: NSView {
  weak var strip: StripView?
  let lit: Bool
  init(lit: Bool) {
    self.lit = lit
    super.init(frame: .zero)
    wantsLayer = true
  }
  required init?(coder: NSCoder) { nil }
  override func draw(_ dirtyRect: NSRect) {
    guard let ctx = NSGraphicsContext.current?.cgContext else { return }
    let start = KeyTiming.now()
    strip?.ink(ctx, lit: lit)
    KeyTiming.onDraw?(KeyTiming.ms(start))
  }
}

// Back to front: row band and hover, plain text, selection pill, lit text masked by the pill.
// Moving the pill then recolors the text under it without a redraw.
private final class StripView: NSView {
  var select: ((Int) -> Void)?
  var turn: ((Bool) -> Void)?
  var arrows: [NSRect] = []
  var skin = Skin.examples[0] { didSet { if oldValue != skin { recolor() } } }
  var state = Frame()
  var cells: [NSRect] = []
  let font = Frame.font
  private var delta: CGFloat = 0
  private var hover: Int? { didSet { if oldValue != hover { showHover() } } }
  private let under = NSView()
  private let plain = Ink(lit: false)
  private let over = NSView()
  private let lit = Ink(lit: true)
  private let band = CALayer()
  private let glow = CALayer()
  private let pillLayer = CAGradientLayer()
  private let lens = CALayer()
  override init(frame: NSRect) {
    super.init(frame: frame)
    wantsLayer = true
    for view in [under, plain, over, lit] {
      view.wantsLayer = true
      view.autoresizingMask = [.width, .height]
      view.frame = bounds
      addSubview(view)
    }
    plain.strip = self
    lit.strip = self
    under.layer?.addSublayer(band)
    under.layer?.addSublayer(glow)
    over.layer?.addSublayer(pillLayer)
    for layer in [band, glow, pillLayer, lens] {
      layer.cornerRadius = Shape.cell
      layer.cornerCurve = .continuous
    }
    glow.opacity = 0
    lens.backgroundColor = .black
    lit.layer?.mask = lens
    recolor()
  }
  required init?(coder: NSCoder) { nil }
  // The strip handles every click itself.
  override func hitTest(_ point: NSPoint) -> NSView? { frame.contains(point) ? self : nil }
  private func recolor() {
    CATransaction.begin()
    CATransaction.setDisableActions(true)
    band.backgroundColor = vivid(skin.selection, 0.14)
    glow.backgroundColor = vivid(skin.selection, 0.18)
    // Layer coordinates point up, so the second color is at the top.
    pillLayer.colors = isDark(skin.active)
      ? [vivid(skin.selection), vivid(skin.shade)] : [vivid(skin.shade), vivid(skin.selection)]
    pillLayer.borderWidth = 0.5
    pillLayer.borderColor = CGColor(gray: 1, alpha: skin.dark ? 0.22 : 0.30)
    CATransaction.commit()
    redraw()
  }
  // The window server blurs the text's own shape, so this costs no drawing time per key.
  // Kept tight and faint: a soft edge, not a visible glow. The base coat in Wash does the rest.
  func glowText(_ look: Look) {
    CATransaction.begin()
    CATransaction.setDisableActions(true)
    let on = look.material.effective != .solid
    plain.layer?.masksToBounds = false
    plain.layer?.shadowOffset = .zero
    plain.layer?.shadowRadius = 1
    plain.layer?.shadowColor = rgb(skin.bg)
    plain.layer?.shadowOpacity = on ? Look.edge : 0
    CATransaction.commit()
  }
  private func redraw() {
    plain.needsDisplay = true
    lit.needsDisplay = true
  }
  private func showHover() {
    if let hover, cells.indices.contains(hover) {
      move(glow, to: cells[hover], spring: glow.opacity > 0 && Self.animates)
      glow.opacity = 1
    } else {
      glow.opacity = 0
    }
  }
  static var animates: Bool { Motion.allowed }
  func playAppear(above: Bool) {
    guard let words = layer else { return }
    Look.current.motion.appear(words: words, pills: [pillLayer, lens], above: above)
  }
  func playTurn(back: Bool) {
    guard let rows = plain.layer else { return }
    Look.current.motion.turn(rows, back: back)
  }
  private var area: NSTrackingArea?
  override func updateTrackingAreas() {
    super.updateTrackingAreas()
    if let area { removeTrackingArea(area) }
    let a = NSTrackingArea(
      rect: .zero, options: [.activeAlways, .mouseMoved, .mouseEnteredAndExited, .inVisibleRect],
      owner: self, userInfo: nil)
    addTrackingArea(a)
    area = a
  }
  override func mouseMoved(with event: NSEvent) {
    let point = convert(event.locationInWindow, from: nil)
    hover = cells.firstIndex { $0.contains(point) }
  }
  override func mouseExited(with event: NSEvent) { hover = nil }
  override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
  override func mouseDown(with event: NSEvent) {
    let p = convert(event.locationInWindow, from: nil)
    if let i = arrows.firstIndex(where: { $0.contains(p) }) {
      let back = state.expanded && i == 0
      if back || state.hasNext { turn?(back) }
      return
    }
    if let i = cells.firstIndex(where: { $0.contains(p) }) { select?(i) }
  }
  override func scrollWheel(with event: NSEvent) {
    guard event.momentumPhase.isEmpty else { return }
    if event.phase.contains(.began) { delta = 0 }
    let amount = event.scrollingDeltaY
    if amount * delta < 0 { delta = 0 }
    delta += amount
    if abs(delta) >= (event.hasPreciseScrollingDeltas ? 30 : 1) {
      let back = delta > 0
      delta = 0
      if back ? state.expanded : state.hasNext { turn?(back) }
    }
  }
  func layout(_ state: Frame, _ width: CGFloat, animated: Bool = false) -> NSSize {
    if self.state.raw != state.raw { delta = 0 }
    hover = nil
    sliding = animated
    self.state = state
    let rows = state.visibleRows
    let paged = state.expanded || state.hasNext
    let available = max(0, width - 10 - (paged ? 34 : 0))
    let budget = min(available, max(Frame.rowWidth, state.widths.max() ?? 0))
    let stride: CGFloat = 39
    let height = CGFloat(rows.count - 1) * stride + 46
    cells = []
    arrows = []
    var x: CGFloat = 5
    for (line, range) in rows.enumerated() {
      let widths = state.widths[range]
      let natural = widths.reduce(0, +)
      let fill = paged || range.count == Frame.maxColumns
      let target = fill ? budget : min(budget, natural)
      // Each row is packed independently. Only scale text for an unusually
      // narrow screen or a single entry wider than the screen.
      let count = CGFloat(range.count)
      let inset = min(30, target / count)
      let scale = min(1, (target - count * inset) / (natural - count * inset))
      let extra = max(0, target - natural) / count
      x = 5
      for width in widths {
        let next = x + inset + (width - inset) * scale + extra
        cells.append(NSRect(x: x.rounded(), y: height - 41 - CGFloat(line) * stride,
                            width: max(0, next.rounded() - x.rounded() - 2), height: 36))
        x = next
      }
      x = x.rounded()
    }
    if paged {
      x += 4
      if state.expanded { arrows.append(NSRect(x: x, y: height - 41, width: 30, height: 36)) }
      arrows.append(NSRect(x: x, y: 5, width: 30, height: 36))
      x += 30
    }
    let size = NSSize(width: x + 5, height: height)
    // Rows are measured from the bottom. Keep the pill level when rows appear or go away.
    let lift = size.height - bounds.height
    setFrameSize(size)
    let focus = state.rowOffset + state.active
    let target = cells.indices.contains(focus) ? cells[focus] : .zero
    move(pillLayer, to: target, spring: animated, lift: lift)
    move(lens, to: target, spring: animated, lift: lift)
    move(band, to: rowBand, spring: false)
    redraw()
    return size
  }
  private var rowBand: NSRect {
    let last = state.rowOffset + state.items.count - 1
    guard state.expanded, cells.indices.contains(state.rowOffset), cells.indices.contains(last)
    else { return .zero }
    return cells[state.rowOffset].union(cells[last])
  }
  private static let middle = inkMiddle("国", Frame.font)
  private static let small = NSFont(name: "PingFangSC-Medium", size: 11.5) ?? .systemFont(ofSize: 11.5)
  private static let digit = inkMiddle("8", small)
  // The lit pass needs every cell only while the pill slides between them.
  private var sliding = false
  func ink(_ ctx: CGContext, lit: Bool) {
    let items = state.visible
    let color = lit ? skin.active : skin.text
    let base = Self.middle
    let focus = state.rowOffset + state.active
    for (i, cell) in cells.enumerated() where !lit || sliding || i == focus {
      let column = i - state.rowOffset
      if state.items.indices.contains(column) {
        ctx.saveGState()
        if lit { ctx.setAlpha(0.88) }
        TextLines.draw(
          ctx, String(column + 1), Self.small, cell.minX + 9, cell.midY - Self.digit,
          lit ? skin.active : skin.faint)
        ctx.restoreGState()
      }
      let symbol = items[i].isSymbol
      let face = symbol ? (NerdSymbols.font ?? font) : font
      let textWidth = max(1, state.widths[state.visibleStart + i] - 36)
      let scale = min(1, max(0, cell.width - 24) / textWidth)
      guard scale > 0 else { continue }
      ctx.saveGState()
      ctx.translateBy(x: cell.minX + 22, y: cell.midY)
      ctx.scaleBy(x: scale, y: scale)
      TextLines.draw(
        ctx, items[i].text, face, 0, -(symbol ? inkMiddle(items[i].text, face) : base), color)
      ctx.restoreGState()
    }
    guard !lit else { return }
    if let first = arrows.first {
      ctx.setFillColor(rgb(skin.muted).copy(alpha: 0.3) ?? rgb(skin.muted))
      ctx.fill(NSRect(x: first.minX - 3, y: 12, width: 1, height: bounds.height - 24))
    }
    ctx.setStrokeColor(rgb(skin.faint))
    ctx.setLineWidth(1.8)
    ctx.setLineCap(.round)
    ctx.setLineJoin(.round)
    for (i, arrow) in arrows.enumerated() {
      let up = state.expanded && i == 0
      let d: CGFloat = up ? 2.2 : -2.2
      ctx.saveGState()
      ctx.setAlpha(up || state.hasNext ? 1 : 0.25)
      ctx.move(to: CGPoint(x: arrow.midX - 4.4, y: arrow.midY - d))
      ctx.addLine(to: CGPoint(x: arrow.midX, y: arrow.midY + d))
      ctx.addLine(to: CGPoint(x: arrow.midX + 4.4, y: arrow.midY - d))
      ctx.strokePath()
      ctx.restoreGState()
    }
  }
  // Flat composition for test images. Glass and blur only exist in the window server.
  override func draw(_ dirtyRect: NSRect) {
    guard flat, let ctx = NSGraphicsContext.current?.cgContext else { return }
    pill(ctx, bounds, Shape.window, skin.border)
    pill(ctx, bounds.insetBy(dx: 0.8, dy: 0.8), Shape.window - 0.8, skin.bg)
    if rowBand.width > 0 { pill(ctx, rowBand, Shape.cell, mix(skin.bg, skin.selection, 0.10)) }
    ink(ctx, lit: false)
    let focus = state.rowOffset + state.active
    guard cells.indices.contains(focus) else { return }
    pill(ctx, cells[focus], Shape.cell, skin.selection)
    ctx.saveGState()
    ctx.clip(to: cells[focus])
    ink(ctx, lit: true)
    ctx.restoreGState()
  }
  private var flat = false
  func snapshot() -> NSBitmapImageRep? {
    guard let bitmap = bitmapImageRepForCachingDisplay(in: bounds) else { return nil }
    flat = true
    subviews.forEach { $0.isHidden = true }
    cacheDisplay(in: bounds, to: bitmap)
    subviews.forEach { $0.isHidden = false }
    flat = false
    return bitmap
  }
}

/// Holds the strip against its top edge while the window grows or shrinks.
private final class Holder: NSView {
  let strip: StripView
  init(_ strip: StripView) {
    self.strip = strip
    super.init(frame: .zero)
    addSubview(strip)
  }
  required init?(coder: NSCoder) { nil }
  func glow(_ look: Look) { strip.glowText(look) }
  func pin() { strip.setFrameOrigin(NSPoint(x: 0, y: bounds.height - strip.frame.height)) }
  override func setFrameSize(_ size: NSSize) {
    super.setFrameSize(size)
    pin()
  }
}

/// The surface behind the text.
private final class Backdrop: NSView {
  private let holder: Holder
  private let sheet = NSView()
  private var surface: NSView?
  private var material: Material?
  private var skin: Skin?
  private var look: Look?
  private let wash = Wash(radius: Shape.window)
  init(_ holder: Holder) {
    self.holder = holder
    super.init(frame: .zero)
    sheet.wantsLayer = true
    sheet.layer?.cornerRadius = Shape.window
    sheet.layer?.cornerCurve = .continuous
    sheet.layer?.borderWidth = 0.8
  }
  required init?(coder: NSCoder) { nil }
  private static let mask: NSImage = {
    let r = Shape.window
    let image = NSImage(size: NSSize(width: r * 2 + 1, height: r * 2 + 1), flipped: false) {
      NSBezierPath(roundedRect: $0, xRadius: r, yRadius: r).fill()
      return true
    }
    image.capInsets = NSEdgeInsets(top: r, left: r, bottom: r, right: r)
    image.resizingMode = .stretch
    return image
  }()
  private func fill(_ view: NSView, in parent: NSView) {
    view.frame = parent.bounds
    view.autoresizingMask = [.width, .height]
    parent.addSubview(view)
  }
  func apply(_ wanted: Material, _ skin: Skin) {
    let material = wanted.effective
    let look = Look.current
    guard material != self.material || skin != self.skin || look != self.look else { return }
    self.look = look
    if material != self.material {
      holder.removeFromSuperview()
      sheet.removeFromSuperview()
      wash.removeFromSuperview()
      surface?.removeFromSuperview()
      surface = nil
      switch material {
      case .glass, .soft:
        #if compiler(>=6.2)
        if #available(macOS 26.0, *) {
          let glass = NSGlassEffectView()
          glass.cornerRadius = Shape.window
          glass.style = material == .glass ? .clear : .regular
          #if compiler(>=6.4)
          if #available(macOS 27.0, *) { glass.effectIsInteractive = material == .glass }
          #endif
          let content = NSView(frame: bounds)
          fill(wash, in: content)
          fill(holder, in: content)
          glass.contentView = content
          fill(glass, in: self)
          surface = glass
        }
        #endif
      case .frosted:
        let blur = NSVisualEffectView()
        blur.material = .popover
        blur.state = .active
        blur.maskImage = Self.mask
        fill(blur, in: self)
        surface = blur
        fill(sheet, in: self)
        fill(wash, in: self)
        fill(holder, in: self)
      case .solid:
        fill(sheet, in: self)
        fill(wash, in: self)
        fill(holder, in: self)
      }
    }
    self.material = material
    self.skin = skin
    #if compiler(>=6.2)
    if #available(macOS 26.0, *), let glass = surface as? NSGlassEffectView {
      glass.tintColor = paint(
        mix(skin.bg, skin.selection, look.tint), look.coat(material, dark: skin.dark))
    }
    #endif
    wash.apply(look, skin)
    holder.glow(look)
    sheet.layer?.backgroundColor = paint(skin.bg, look.coat(material, dark: skin.dark)).cgColor
    sheet.layer?.borderColor = paint(skin.border, material == .solid ? 1 : 0.7).cgColor
  }
}

/// A candidate row inside another window, drawn by the same views as the real one.
final class CandidateSample: NSView {
  private let strip = StripView()
  private lazy var holder = Holder(strip)
  private lazy var backdrop = Backdrop(holder)
  private var size = NSSize.zero
  private var scene = 0
  private static let words = ["你好", "拟好", "你", "呢"]
  let charm = CharmView()
  init() {
    super.init(frame: .zero)
    list(Self.words, "nihc")
    addSubview(backdrop)
  }
  private func list(_ words: [String], _ keys: String) {
    var state = Frame()
    state.raw = keys
    let pool = words.enumerated().map { Entry(text: $1, engineIndex: $0) }
    state.fit(pool)
    state.display(pool, target: 0, column: 0, top: 0, expanded: false)
    size = strip.layout(state, 340)
    holder.pin()
    invalidateIntrinsicContentSize()
    superview?.layoutSubtreeIfNeeded()
  }
  override func layout() {
    super.layout()
    backdrop.frame = bounds
    holder.pin()
    charm.setFrameOrigin(CharmView.origin(on: frame, above: false))
  }
  required init?(coder: NSCoder) { nil }
  override var intrinsicContentSize: NSSize { size }
  override func hitTest(_ point: NSPoint) -> NSView? { nil }
  func show(_ skin: Skin) {
    appearance = NSAppearance(named: skin.dark ? .darkAqua : .aqua)
    strip.skin = skin
    backdrop.apply(Look.current.material, skin)
    holder.pin()
    charm.show(Look.current.charm, above: false)
  }
  private func fade(to alpha: CGFloat, _ seconds: Double) {
    charm.isHidden = alpha == 0
    NSAnimationContext.runAnimationGroup { context in
      context.duration = seconds
      animator().alphaValue = alpha
    }
  }
  /// What typing looks like: letters, = and - for other words, then a digit.
  func demo() {
    scene += 1
    let current = scene
    let appear = { [unowned self] in
      fade(to: 1, 0)
      strip.playAppear(above: false)
      charm.react(.appear)
    }
    let turn = { [unowned self] (back: Bool) in
      strip.playTurn(back: back)
      charm.react(.turn)
    }
    let steps: [(at: Double, run: () -> Void)] = [
      (0, { [unowned self] in list(["你", "那", "年", "能"], "n"); appear() }),
      (0.2, { [unowned self] in list(["你", "呢", "尼", "泥"], "ni"); charm.react(.key) }),
      (0.4, { [unowned self] in list(["你和", "你会", "你好", "你"], "nih"); charm.react(.key) }),
      (0.6, { [unowned self] in list(Self.words, "nihc"); charm.react(.key) }),
      (1.2, { [unowned self] in list(["尼", "泥", "拟", "逆"], "nihc"); turn(false) }),
      (1.8, { [unowned self] in list(Self.words, "nihc"); turn(true) }),
      (2.4, { [unowned self] in fade(to: 0, StripView.animates ? 0.11 : 0) }),
      (2.9, appear),
    ]
    for step in steps {
      DispatchQueue.main.asyncAfter(deadline: .now() + step.at) { [weak self] in
        if self?.scene == current { step.run() }
      }
    }
  }
}

/// Never takes focus, but is drawn as active: the system blurs glass heavily in inactive windows.
/// AppKit asks this undocumented getter. If that ever changes, the glass only turns blurry again.
private final class ActiveLookPanel: NSPanel {
  @objc func hasKeyAppearance() -> Bool { true }
}

// A nonactivating panel keeps the text insertion point in the host.
final class CandidatePanel {
  private let panel = ActiveLookPanel(
    contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered,
    defer: true)
  private let strip = StripView()
  private lazy var holder = Holder(strip)
  private lazy var backdrop = Backdrop(holder)
  private var shown = false
  private var resizing = false
  private var goal = NSRect.zero
  private var above = false
  private let charm = CharmWindow()
  // Outdated animation completions compare against these.
  private var fade = 0
  private var resize = 0
  private var screens: [(area: NSRect, safe: NSRect)] = []
  @objc private func resetScreens() { screens.removeAll() }
  init() {
    NotificationCenter.default.addObserver(
      self, selector: #selector(resetScreens),
      name: NSApplication.didChangeScreenParametersNotification, object: nil)
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.level = .popUpMenu
    panel.hidesOnDeactivate = false
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
    panel.contentView = backdrop
    panel.isReleasedWhenClosed = false
  }
  func hide() {
    strip.select = nil
    strip.turn = nil
    guard shown else { return }
    shown = false
    charm.hide()
    guard StripView.animates else {
      panel.orderOut(nil)
      return
    }
    panel.ignoresMouseEvents = true
    fade += 1
    let current = fade
    NSAnimationContext.runAnimationGroup { context in
      context.duration = 0.11
      panel.animator().alphaValue = 0
    } completionHandler: { [weak self] in
      guard let self, self.fade == current else { return }
      self.panel.orderOut(nil)
    }
  }
  // Appearing is immediate. Only leaving fades, so typing never waits for an effect.
  private func appear() {
    guard !shown else { return }
    shown = true
    fade += 1
    panel.ignoresMouseEvents = false
    NSAnimationContext.runAnimationGroup { context in
      context.duration = 0
      panel.animator().alphaValue = 1
    }
    panel.alphaValue = 1
    if !panel.isVisible { panel.orderFrontRegardless() }
  }
  private func place(_ target: NSRect, animated: Bool) {
    guard target != goal || (!resizing && panel.frame != target) else { return }
    goal = target
    resize += 1
    let current = resize
    guard animated || resizing else {
      panel.setFrame(target, display: false)
      return
    }
    resizing = animated
    NSAnimationContext.runAnimationGroup { context in
      context.duration = animated ? 0.2 : 0
      context.timingFunction = CAMediaTimingFunction(controlPoints: 0.2, 0.9, 0.25, 1)
      panel.animator().setFrame(target, display: true)
    } completionHandler: { [weak self] in
      guard let self, self.resize == current else { return }
      self.resizing = false
      if self.panel.hasShadow { self.panel.invalidateShadow() }
      // The charm rides along with the window, so put it back on its corner.
      if self.shown { self.charm.pin(to: self.goal, above: self.above) }
    }
    if !animated { panel.setFrame(target, display: false) }
  }
  func show(
    _ f: Frame, at anchor: NSRect, skin: Skin, material: Material = Look.current.material,
    turn: @escaping (Bool) -> Void, select: @escaping (Int) -> Void
  ) {
    let finding = KeyTiming.now()
    if screens.isEmpty {
      screens = NSScreen.screens.map { ($0.frame, $0.visibleFrame.insetBy(dx: 6, dy: 6)) }
    }
    guard let safe = (screens.first { $0.area.contains(anchor.origin) } ?? screens.first)?.safe
    else { return }
    if strip.skin != skin || panel.appearance == nil {
      panel.appearance = NSAppearance(named: skin.dark ? .darkAqua : .aqua)
    }
    strip.skin = skin
    backdrop.apply(material, skin)
    // Glass has no shadow in macOS. Its edge bends what is behind instead.
    let shadow = !material.effective.isGlass
    if panel.hasShadow != shadow { panel.hasShadow = shadow }
    strip.select = select
    strip.turn = turn
    KeyTiming.sample.screen = KeyTiming.ms(finding)
    let layoutStart = KeyTiming.now()
    // New keys replace the list at once. Only moving through the same list is animated.
    let fresh = !shown
    let old = strip.state
    let browsing = shown && strip.state.raw == f.raw && StripView.animates
    let unfolding = browsing && strip.state.visibleRows.count != f.visibleRows.count
    let size = strip.layout(f, min(safe.width, 1120), animated: browsing)
    holder.pin()
    var pos = CGPoint(x: anchor.minX, y: anchor.minY - size.height - 4)
    if pos.y < safe.minY { pos.y = anchor.maxY + 4 }
    pos.x = min(max(pos.x, safe.minX), safe.maxX - size.width)
    pos.y = min(max(pos.y, safe.minY), safe.maxY - size.height)
    var target = NSRect(origin: CGPoint(x: pos.x.rounded(), y: pos.y.rounded()), size: size)
    KeyTiming.sample.layout = KeyTiming.ms(layoutStart)
    let resizeStart = KeyTiming.now()
    if KeyTiming.fixedForTest { target.size.width = min(safe.width, 1000) }
    place(target, animated: unfolding)
    KeyTiming.sample.resize = KeyTiming.ms(resizeStart)
    let showStart = KeyTiming.now()
    appear()
    above = target.minY > anchor.minY
    let turned = !fresh && old.raw == f.raw
      && (old.visibleStart != f.visibleStart || old.visibleRows.count != f.visibleRows.count)
    if fresh { strip.playAppear(above: above) }
    if turned { strip.playTurn(back: f.page < old.page) }
    charm.show(Look.current.charm, on: panel, frame: target, above: above)
    charm.react(fresh ? .appear : turned ? .turn : .key)
    KeyTiming.sample.order = KeyTiming.ms(showStart)
  }
}

extension CandidatePanel {
  func snapshot(to path: String) throws {
    guard let bitmap = strip.snapshot() else {
      throw CocoaError(.fileWriteUnknown)
    }
    try bitmap.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    print(path, strip.bounds.size, strip.cells.count)
  }
  private func click(_ rect: NSRect) {
    let p = strip.convert(NSPoint(x: rect.midX, y: rect.midY), to: nil)
    guard
      let event = NSEvent.mouseEvent(
        with: .leftMouseDown, location: p, modifierFlags: [], timestamp: 0,
        windowNumber: panel.windowNumber, context: nil, eventNumber: 0, clickCount: 1, pressure: 1)
    else { smokeFailure("test click unavailable") }
    strip.mouseDown(with: event)
  }
  func checkPaging() {
    smokeCheck(strip.cells.count == 9 && strip.arrows.count == 1)
    click(strip.arrows[0])
    smokeCheck(strip.state.page == 1 && strip.arrows.count == 2 && strip.cells.count == 45)
    click(strip.arrows[0])
    smokeCheck(strip.state.page == 0 && !strip.state.expanded && strip.cells.count == 9)
  }
  func clickCandidate(_ index: Int) {
    smokeCheck(strip.cells.indices.contains(index))
    click(strip.cells[index])
  }
  func checkVisibleWidths() {
    let f = strip.state
    smokeCheck(strip.cells.count == f.visible.count)
    for (i, entry) in f.visible.enumerated() {
      let room = strip.cells[i].width - 24
      let actual = (entry.text as NSString).size(withAttributes: [.font: Frame.font]).width
      smokeCheck(room >= actual, "insufficient width for " + entry.text)
    }
  }
  static func checkLayout() {
    let strip = StripView()
    for text in ["汉", "渲染", "候选长度", "我们明天再去吧", "A股", "nViM", "𠀀"] {
      let reference = ceil((text as NSString).size(withAttributes: [.font: Frame.font]).width) + 36
      smokeCheck(Frame.cellWidth(Entry(text: text, engineIndex: 0)) == reference, "width " + text)
    }
    for (word, count) in [("字", 9), ("自适应", 6), ("候选长度", 5)] {
      let pool = (0..<60).map { Entry(text: word, engineIndex: $0) }
      var row = Frame()
      row.fit(pool)
      smokeCheck(row.ranges.first?.count == count, "unexpected column count for " + word)
      smokeCheck(row.widths.count == count, "measured hidden rows")
      row.display(pool, target: 0, column: 0, top: 0, expanded: false)
      let size = strip.layout(row, 1120)
      smokeCheck(size.width == 644 && strip.cells.count == count)
      row.display(pool, target: 1, column: 0, top: 0, expanded: true)
      smokeCheck(strip.layout(row, 1120).width == size.width)
      smokeCheck(row.items[0].engineIndex == count && row.visible[row.rowOffset] == row.items[0])
    }
    let words = ["一条比较长的候选短语"] + Array(repeating: "甲", count: 8)
    let pool = words.map { Entry(text: $0, engineIndex: -1) }
    var frame = Frame()
    frame.fit(pool)
    frame.display(pool, target: 0, column: 0, top: 0, expanded: false)
    let wide = strip.layout(frame, 1120)
    smokeCheck(
      strip.cells.count >= 2 && strip.cells[0].width > strip.cells[1].width * 2 && wide.width < 1120
    )
    let narrow = strip.layout(frame, 600)
    smokeCheck(
      strip.cells.count >= 2 && narrow.width <= 600 && strip.cells[0].width > strip.cells[1].width)
    let few = Array(pool.suffix(2))
    frame.fit(few)
    frame.display(few, target: 0, column: 0, top: 0, expanded: false)
    let short = strip.layout(frame, 1120)
    smokeCheck(short.width < narrow.width && strip.arrows.isEmpty)
  }
}

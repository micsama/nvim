import AppKit

// A nonactivating panel keeps the text insertion point in the host.
private final class StripView: NSView {
  var select: ((Int) -> Void)?
  var turn: ((Bool) -> Void)?
  var arrows: [NSRect] = []
  var skin = Skin.examples[0]
  var state = Frame()
  var cells: [NSRect] = []
  let font = Frame.font
  private var delta: CGFloat = 0
  private var hover: Int? { didSet { if oldValue != hover { needsDisplay = true } } }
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
  func layout(_ state: Frame, _ width: CGFloat) -> NSSize {
    if self.state.raw != state.raw { delta = 0 }
    hover = nil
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
    needsDisplay = true
    return NSSize(width: x + 5, height: height)
  }
  override func draw(_ dirtyRect: NSRect) {
    guard let ctx = NSGraphicsContext.current?.cgContext else { return }
    let start = KeyTiming.now()
    defer { KeyTiming.onDraw?(KeyTiming.ms(start)) }
    pill(ctx, bounds, 12, skin.border)
    pill(ctx, bounds.insetBy(dx: 0.8, dy: 0.8), 11.5, skin.bg)
    let items = state.visible
    if state.expanded, cells.indices.contains(state.rowOffset) {
      let first = cells[state.rowOffset]
      ctx.saveGState()
      ctx.setAlpha(0.085)
      pill(
        ctx,
        NSRect(
          x: first.minX, y: first.minY, width: cells[state.rowOffset + state.items.count - 1].maxX - first.minX,
          height: 36), 8, skin.selection)
      ctx.restoreGState()
    }
    for (i, cell) in cells.enumerated() {
      let focused = state.rowOffset + state.active == i
      let column = i - state.rowOffset
      let numbered = state.items.indices.contains(column)
      if hover == i && !focused {
        ctx.saveGState()
        ctx.setAlpha(0.12)
        pill(ctx, cell, 9, skin.selection)
        ctx.restoreGState()
      }
      if focused { pill(ctx, cell, 9, skin.selection) }
      if numbered {
        ctx.saveGState()
        if focused { ctx.setAlpha(0.88) }
        label(
          ctx, String(column + 1), cell.minX + 9, cell.minY + 13, 11.5,
          focused ? skin.active : skin.muted)
        ctx.restoreGState()
      }
      let c = NSColor(cgColor: rgb(focused ? skin.active : skin.text)) ?? .labelColor
      let face = !items[i].isSymbol ? font : (NerdSymbols.font ?? font)
      let symbol = items[i].isSymbol
      let textWidth = max(1, state.widths[state.visibleStart + i] - 36)
      let scale = min(1, max(0, cell.width - 24) / textWidth)
      guard scale > 0 else { continue }
      ctx.saveGState()
      ctx.translateBy(x: cell.minX + 22, y: cell.midY)
      ctx.scaleBy(x: scale, y: scale)
      (items[i].text as NSString).draw(at: NSPoint(x: 0, y: symbol ? -16 : -14),
                                      withAttributes: [.font: face, .foregroundColor: c])
      ctx.restoreGState()
    }
    if let first = arrows.first {
      pill(
        ctx, NSRect(x: first.minX - 3, y: 10, width: 1, height: bounds.height - 20), 0.5,
        skin.border)
    }
    for (i, arrow) in arrows.enumerated() {
      let up = state.expanded && i == 0
      let x = arrow.midX
      let y = arrow.midY
      let d: CGFloat = up ? 2.2 : -2.2
      ctx.saveGState()
      ctx.setAlpha(up || state.hasNext ? 1 : 0.25)
      let glyph: Unicode.Scalar = up ? "\u{f077}" : "\u{f078}"
      if let face = NerdSymbols.font, face.coveredCharacterSet.contains(glyph) {
        let attrs: [NSAttributedString.Key: Any] = [
          .font: NSFontManager.shared.convert(face, toSize: 14),
          .foregroundColor: NSColor(cgColor: rgb(skin.muted)) ?? .secondaryLabelColor,
        ]
        let icon = String(glyph) as NSString
        let size = icon.size(withAttributes: attrs)
        icon.draw(at: NSPoint(x: x - size.width / 2, y: y - size.height / 2), withAttributes: attrs)
        ctx.restoreGState()
        continue
      }
      ctx.setStrokeColor(rgb(skin.muted))
      ctx.setLineWidth(1.8)
      ctx.setLineCap(.round)
      ctx.setLineJoin(.round)
      ctx.move(to: CGPoint(x: x - 4.4, y: y - d))
      ctx.addLine(to: CGPoint(x: x, y: y + d))
      ctx.addLine(to: CGPoint(x: x + 4.4, y: y - d))
      ctx.strokePath()
      ctx.restoreGState()
    }
  }
}

final class CandidatePanel {
  private let panel = NSPanel(
    contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered,
    defer: true)
  private let strip = StripView()
  private var screens: [(area: NSRect, safe: NSRect)] = []
  @objc private func resetScreens() { screens.removeAll() }
  init() {
    NotificationCenter.default.addObserver(
      self, selector: #selector(resetScreens),
      name: NSApplication.didChangeScreenParametersNotification, object: nil)
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.hasShadow = true
    panel.level = .popUpMenu
    panel.hidesOnDeactivate = false
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
    panel.contentView = strip
    panel.isReleasedWhenClosed = false
  }
  func hide() {
    panel.orderOut(nil)
    strip.select = nil
    strip.turn = nil
  }
  func show(
    _ f: Frame, at anchor: NSRect, skin: Skin, turn: @escaping (Bool) -> Void,
    select: @escaping (Int) -> Void
  ) {
    let finding = KeyTiming.now()
    if screens.isEmpty {
      screens = NSScreen.screens.map { ($0.frame, $0.visibleFrame.insetBy(dx: 6, dy: 6)) }
    }
    guard let safe = (screens.first { $0.area.contains(anchor.origin) } ?? screens.first)?.safe
    else { return }
    strip.skin = skin
    strip.select = select
    strip.turn = turn
    KeyTiming.sample.screen = KeyTiming.ms(finding)
    let layoutStart = KeyTiming.now()
    let size = strip.layout(f, min(safe.width, 1120))
    var pos = CGPoint(x: anchor.minX, y: anchor.minY - size.height - 4)
    if pos.y < safe.minY { pos.y = anchor.maxY + 4 }
    pos.x = min(max(pos.x, safe.minX), safe.maxX - size.width)
    pos.y = min(max(pos.y, safe.minY), safe.maxY - size.height)
    var target = NSRect(origin: CGPoint(x: pos.x.rounded(), y: pos.y.rounded()), size: size)
    KeyTiming.sample.layout = KeyTiming.ms(layoutStart)
    let resizeStart = KeyTiming.now()
    if KeyTiming.fixedForTest { target.size.width = min(safe.width, 1000) }
    if target != panel.frame { panel.setFrame(target, display: false) }
    KeyTiming.sample.resize = KeyTiming.ms(resizeStart)
    let showStart = KeyTiming.now()
    if !panel.isVisible { panel.orderFrontRegardless() }
    KeyTiming.sample.order = KeyTiming.ms(showStart)
  }
}

extension CandidatePanel {
  func snapshot(to path: String) throws {
    guard let bitmap = strip.bitmapImageRepForCachingDisplay(in: strip.bounds) else {
      throw CocoaError(.fileWriteUnknown)
    }
    strip.cacheDisplay(in: strip.bounds, to: bitmap)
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

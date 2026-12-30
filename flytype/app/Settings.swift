import AppKit
import Carbon

/// What the page shows about the application being typed in. The trial has no host.
struct SettingsScope {
  var host: String?
  var accent: HostTheme.Accent?
  var about: String?
}

/// Hue around the disc, saturation outwards.
private final class ColorWheel: NSView {
  var color: Int? { didSet { if oldValue != color { needsDisplay = true } } }
  var pick: ((Int) -> Void)?
  override var intrinsicContentSize: NSSize { NSSize(width: 136, height: 136) }
  override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
  override var mouseDownCanMoveWindow: Bool { false }
  private var radius: CGFloat { min(bounds.width, bounds.height) / 2 - 8 }
  private func shade(_ hue: CGFloat, _ saturation: CGFloat) -> NSColor {
    NSColor(colorSpace: .sRGB, hue: hue, saturation: saturation, brightness: 0.95, alpha: 1)
  }
  override func draw(_ dirtyRect: NSRect) {
    let mid = NSPoint(x: bounds.midX, y: bounds.midY)
    NSColor.quaternaryLabelColor.setFill()
    NSBezierPath(ovalIn: NSRect(x: mid.x, y: mid.y, width: 0, height: 0).insetBy(dx: -radius - 7, dy: -radius - 7)).fill()
    let step: CGFloat = 9
    let n = Int(radius / step)
    for row in -n...n {
      for column in -n...n {
        let x = CGFloat(column) * step, y = CGFloat(row) * step
        let distance = hypot(x, y)
        guard distance <= radius else { continue }
        shade(Self.hue(x, y), distance / radius).setFill()
        NSBezierPath(ovalIn: NSRect(x: mid.x + x - 3, y: mid.y + y - 3, width: 6, height: 6)).fill()
      }
    }
    guard let color, let c = paint(color).usingColorSpace(.sRGB) else { return }
    let a = c.hueComponent * 2 * .pi, d = c.saturationComponent * radius
    let knob = NSBezierPath(
      ovalIn: NSRect(x: mid.x + cos(a) * d - 9, y: mid.y + sin(a) * d - 9, width: 18, height: 18))
    c.setFill()
    knob.fill()
    knob.lineWidth = 3
    NSColor.white.setStroke()
    knob.stroke()
    let ring = NSBezierPath(ovalIn: knob.bounds.insetBy(dx: -1.5, dy: -1.5))
    NSColor.black.withAlphaComponent(0.25).setStroke()
    ring.stroke()
  }
  private static func hue(_ x: CGFloat, _ y: CGFloat) -> CGFloat {
    let a = atan2(y, x) / (2 * .pi)
    return a < 0 ? a + 1 : a
  }
  private func choose(_ event: NSEvent) {
    let p = convert(event.locationInWindow, from: nil)
    let x = p.x - bounds.midX, y = p.y - bounds.midY
    pick?(hex(shade(Self.hue(x, y), min(1, hypot(x, y) / radius))))
  }
  override func mouseDown(with event: NSEvent) { choose(event) }
  override func mouseDragged(with event: NSEvent) { choose(event) }
}

/// A small wallpaper with text behind the sample, so transparency is visible.
private final class SampleBack: NSView {
  var dark = false { didSet { if oldValue != dark { needsDisplay = true } } }
  override func draw(_ dirtyRect: NSRect) {
    let colors: [Int] =
      dark ? [0x1B1F3B, 0x3A2A5C, 0x14404A] : [0xDCE9FF, 0xF6E3F3, 0xFFF0DA]
    NSGradient(colors: colors.map { paint($0) })?.draw(in: bounds, angle: -25)
    let ink = NSColor(white: dark ? 1 : 0, alpha: 0.55)
    for i in 0...Int(bounds.height / 24) {
      ("落霞与孤鹜齐飞，秋水共长天一色。The quick brown fox jumps over it." as NSString).draw(
        at: NSPoint(x: 14, y: CGFloat(i) * 24 + 6),
        withAttributes: [.font: NSFont.systemFont(ofSize: 13), .foregroundColor: ink])
    }
  }
}

/// A rounded group, as in System Settings.
private final class Card: NSView {
  init(_ content: NSView) {
    super.init(frame: .zero)
    wantsLayer = true
    layer?.cornerRadius = 12
    layer?.cornerCurve = .continuous
    layer?.borderWidth = 0.5
    content.translatesAutoresizingMaskIntoConstraints = false
    addSubview(content)
    NSLayoutConstraint.activate([
      widthAnchor.constraint(equalToConstant: 372),
      content.topAnchor.constraint(equalTo: topAnchor, constant: 12),
      content.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
      content.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
      content.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -14),
    ])
  }
  required init?(coder: NSCoder) { nil }
  override var wantsUpdateLayer: Bool { true }
  override func updateLayer() {
    let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
    layer?.backgroundColor = CGColor(gray: 1, alpha: dark ? 0.07 : 0.62)
    layer?.borderColor = CGColor(gray: dark ? 1 : 0, alpha: 0.09)
  }
}

/// A switch that keeps its color here. NSSwitch turns gray in a window without focus,
/// and this panel never takes focus from the app being typed in.
private final class Toggle: NSButton {
  init() {
    super.init(frame: .zero)
    setButtonType(.pushOnPushOff)
    isBordered = false
    title = ""
    setAccessibilityRole(.checkBox)
    setContentHuggingPriority(.required, for: .horizontal)
    setContentCompressionResistancePriority(.required, for: .horizontal)
  }
  required init?(coder: NSCoder) { nil }
  override var intrinsicContentSize: NSSize { NSSize(width: 36, height: 20) }
  override var mouseDownCanMoveWindow: Bool { false }
  override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
  override func draw(_ dirtyRect: NSRect) {
    let on = state == .on
    NSGraphicsContext.current?.cgContext.setAlpha(isEnabled ? 1 : 0.4)
    (on ? NSColor.controlAccentColor : NSColor.tertiaryLabelColor).setFill()
    let bar = NSRect(x: 0, y: bounds.midY - 10, width: 36, height: 20)
    NSBezierPath(roundedRect: bar, xRadius: 10, yRadius: 10).fill()
    NSColor.white.setFill()
    NSBezierPath(ovalIn: NSRect(x: on ? 18 : 2, y: bar.minY + 2, width: 16, height: 16)).fill()
  }
}

/// A slider whose track previews what it changes.
private final class TrackSlider: NSSlider {
  var track: ((NSRect) -> Void)?
  override var intrinsicContentSize: NSSize { NSSize(width: NSView.noIntrinsicMetric, height: 22) }
  override var mouseDownCanMoveWindow: Bool { false }
  override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
  private let knob: CGFloat = 18
  override func draw(_ dirtyRect: NSRect) {
    let bar = NSRect(x: 0, y: bounds.midY - 8, width: bounds.width, height: 16)
    let shape = NSBezierPath(roundedRect: bar, xRadius: 8, yRadius: 8)
    NSGraphicsContext.saveGraphicsState()
    if !isEnabled { NSGraphicsContext.current?.cgContext.setAlpha(0.35) }
    NSGraphicsContext.saveGraphicsState()
    shape.addClip()
    NSColor.quaternaryLabelColor.setFill()
    bar.fill()
    track?(bar)
    NSGraphicsContext.restoreGraphicsState()
    NSColor.labelColor.withAlphaComponent(0.12).setStroke()
    NSBezierPath(roundedRect: bar.insetBy(dx: 0.25, dy: 0.25), xRadius: 7.75, yRadius: 7.75).stroke()
    let part = CGFloat((doubleValue - minValue) / (maxValue - minValue))
    let x = 1 + part * (bounds.width - knob - 2)
    let shadow = NSShadow()
    shadow.shadowColor = NSColor.black.withAlphaComponent(0.35)
    shadow.shadowBlurRadius = 2.5
    shadow.shadowOffset = NSSize(width: 0, height: -0.5)
    shadow.set()
    NSColor.white.setFill()
    NSBezierPath(ovalIn: NSRect(x: x, y: bounds.midY - knob / 2, width: knob, height: knob)).fill()
    NSGraphicsContext.restoreGraphicsState()
  }
  private func drag(_ event: NSEvent) {
    guard isEnabled else { return }
    let x = convert(event.locationInWindow, from: nil).x - 1 - knob / 2
    let part = min(1, max(0, Double(x / (bounds.width - knob - 2))))
    doubleValue = minValue + part * (maxValue - minValue)
    needsDisplay = true
    sendAction(action, to: target)
  }
  override func mouseDown(with event: NSEvent) { drag(event) }
  override func mouseDragged(with event: NSEvent) { drag(event) }
}

/// The settings page. It never takes focus, so the candidates of the host stay open and update live.
final class SettingsPanel: NSObject {
  static let shared = SettingsPanel()
  private let panel = NSPanel(
    contentRect: NSRect(x: 0, y: 0, width: 400, height: 640),
    styleMask: [.titled, .closable, .nonactivatingPanel, .fullSizeContentView], backing: .buffered, defer: true)
  private let wheel = ColorWheel()
  private let sample = CandidateSample()
  private let back = SampleBack()
  private let follow = Toggle()
  private let materials = NSSegmentedControl()
  private var sliders: [(slider: TrackSlider, value: NSTextField, path: WritableKeyPath<Look, Double>, unit: String)] = []
  private var built = false
  private var scope = SettingsScope()
  private let tabs = NSSegmentedControl(
    labels: ["外观", "词库与记录"], trackingMode: .selectOne, target: nil, action: nil)
  private let looks = NSStackView()
  private let general = NSStackView()
  private let hostName = NSTextField(labelWithString: "")
  private let style = NSPopUpButton()
  private let tone = NSPopUpButton()
  private let hostIcon = NSImageView()
  private lazy var hostCard = Card(row(hostIcon, hostName, style, tone))
  private let native = NSTextField(labelWithString: "由 macOS 绘制，下面的外观不生效")
  private var top: NSLayoutConstraint?
  private var tones: (near: NSColor, far: NSColor) = (.controlAccentColor, .controlAccentColor)
  private let learning = Toggle()
  private let forget = NSButton(title: "", target: nil, action: nil)
  private var latest: (keys: String, text: String)?
  private let logging = Toggle()
  private let recent = NSTextField(labelWithString: "")
  private let status = NSTextField(wrappingLabelWithString: "")
  private let about = NSTextField(wrappingLabelWithString: "")

  private static let swatches = [
    0xF24B5B, 0xF58A2E, 0xF2C230, 0x3CC46B, 0x22B8B0, 0x2C8CF4, 0x7A67F0, 0xE667B5,
  ]

  /// Switching applications while the page is open moves it to the new one.
  func follow(_ scope: SettingsScope) {
    guard built, panel.isVisible else { return }
    self.scope = scope
    sync()
  }
  func open(_ scope: SettingsScope) {
    self.scope = scope
    if !built { build() }
    tabs.isHidden = scope.about == nil
    if tabs.isHidden { tabs.selectedSegment = 0 }
    // The tabs take the place of the title.
    panel.titleVisibility = tabs.isHidden ? .visible : .hidden
    top?.constant = tabs.isHidden ? 40 : 12
    sync()
    turn(tabs)
    if !panel.isVisible { panel.center() }
    panel.orderFrontRegardless()
  }

  /// One line, with the last view against the right edge.
  private func row(_ views: NSView...) -> NSStackView {
    let line = NSStackView(views: views)
    line.spacing = 8
    line.distribution = .fill
    views.first { $0 is NSTextField }?.setContentHuggingPriority(.init(1), for: .horizontal)
    return line
  }
  private func column(_ views: [NSView], spacing: CGFloat) -> NSStackView {
    let stack = NSStackView(views: views)
    stack.orientation = .vertical
    stack.alignment = .leading
    stack.spacing = spacing
    for view in views where view is NSStackView || view is NSBox {
      view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
    }
    return stack
  }
  private func rule() -> NSBox {
    let line = NSBox()
    line.boxType = .separator
    return line
  }
  private func note(_ field: NSTextField, width: CGFloat) {
    field.font = .systemFont(ofSize: 11)
    field.textColor = .secondaryLabelColor
    field.preferredMaxLayoutWidth = width
  }
  private func slider(
    _ name: String, _ path: WritableKeyPath<Look, Double>, _ range: ClosedRange<Double>, _ unit: String,
    track: @escaping (NSRect) -> Void
  ) -> NSStackView {
    let slider = TrackSlider()
    slider.minValue = range.lowerBound
    slider.maxValue = range.upperBound
    slider.target = self
    slider.action = #selector(slide(_:))
    slider.tag = sliders.count
    slider.track = track
    slider.setAccessibilityLabel(name)
    let title = NSTextField(labelWithString: name)
    title.widthAnchor.constraint(equalToConstant: 58).isActive = true
    let value = NSTextField(labelWithString: "")
    value.font = .monospacedDigitSystemFont(ofSize: 11, weight: .regular)
    value.textColor = .secondaryLabelColor
    value.alignment = .right
    value.widthAnchor.constraint(equalToConstant: 38).isActive = true
    sliders.append((slider, value, path, unit))
    let line = NSStackView(views: [title, slider, value])
    line.spacing = 8
    return line
  }
  private func blend(_ colors: [NSColor], in bar: NSRect) { NSGradient(colors: colors)?.draw(in: bar, angle: 0) }

  private func build() {
    built = true
    panel.title = "小鹤设置"
    panel.titlebarAppearsTransparent = true
    panel.isMovableByWindowBackground = true
    panel.isFloatingPanel = true
    panel.becomesKeyOnlyIfNeeded = true
    panel.hidesOnDeactivate = false
    panel.isReleasedWhenClosed = false
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    for kind in [NSWindow.ButtonType.miniaturizeButton, .zoomButton] {
      panel.standardWindowButton(kind)?.isHidden = true
    }

    back.wantsLayer = true
    back.layer?.cornerRadius = 14
    back.layer?.cornerCurve = .continuous
    back.layer?.masksToBounds = true
    back.layer?.borderWidth = 0.5
    back.layer?.borderColor = CGColor(gray: 0.5, alpha: 0.3)
    native.font = .systemFont(ofSize: 13, weight: .medium)
    for view in [sample, native] {
      back.addSubview(view)
      view.translatesAutoresizingMaskIntoConstraints = false
      view.centerXAnchor.constraint(equalTo: back.centerXAnchor).isActive = true
      view.centerYAnchor.constraint(equalTo: back.centerYAnchor).isActive = true
    }

    hostName.font = .systemFont(ofSize: 13, weight: .medium)
    hostName.lineBreakMode = .byTruncatingTail
    hostName.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    hostIcon.widthAnchor.constraint(equalToConstant: 24).isActive = true
    hostIcon.heightAnchor.constraint(equalToConstant: 24).isActive = true
    style.addItems(withTitles: ["系统候选窗", "跟随应用"] + Skin.examples.map(\.name))
    style.target = self
    style.action = #selector(pickStyle(_:))
    style.setAccessibilityLabel("当前应用的配色")
    tone.addItems(withTitles: ["自动深浅", "浅色", "深色"])
    tone.target = self
    tone.action = #selector(pickTone(_:))
    tone.setAccessibilityLabel("当前应用的深浅")

    wheel.pick = { Look.current.custom = $0 }
    follow.target = self
    follow.action = #selector(followIcon(_:))
    follow.setAccessibilityLabel("颜色跟随应用图标")
    let dots = [0, 4].map { start in
      let line = NSStackView(
        views: Self.swatches[start..<(start + 4)].map { value in
          let b = NSButton(title: "", target: self, action: #selector(swatch(_:)))
          b.isBordered = false
          b.tag = value
          b.wantsLayer = true
          b.layer?.backgroundColor = vivid(value)
          b.layer?.cornerRadius = 13
          b.layer?.borderWidth = 1
          b.layer?.borderColor = CGColor(gray: 0.5, alpha: 0.35)
          b.setAccessibilityLabel(String(format: "颜色 %06X", value))
          b.widthAnchor.constraint(equalToConstant: 26).isActive = true
          b.heightAnchor.constraint(equalToConstant: 26).isActive = true
          return b
        })
      line.distribution = .equalSpacing
      return line
    }
    let hint = NSTextField(wrappingLabelWithString: "颜色和饱和度只用于「跟随应用」配色。")
    note(hint, width: 180)
    let side = column(
      [row(NSTextField(labelWithString: "跟随应用图标"), follow)] + dots + [hint], spacing: 12)
    side.widthAnchor.constraint(equalToConstant: 190).isActive = true
    let colors = NSStackView(views: [wheel, side])
    colors.spacing = 18
    let palette = Card(
      column(
        [
          colors, rule(),
          slider("饱和度", \.saturation, Look.saturationRange, "%") { [unowned self] bar in
            let c = tones.near.usingColorSpace(.sRGB) ?? tones.near
            blend(
              [
                NSColor(hue: c.hueComponent, saturation: 0.15, brightness: 0.75, alpha: 1),
                NSColor(hue: c.hueComponent, saturation: 1, brightness: 0.95, alpha: 1),
              ], in: bar)
          },
          slider("底色浓度", \.tint, Look.tintRange, "%") { [unowned self] bar in
            blend([tones.near.withAlphaComponent(0), tones.near.withAlphaComponent(0.8)], in: bar)
          },
          slider("颜色渐变", \.gradient, Look.gradientRange, "%") { [unowned self] bar in
            blend([tones.near, tones.far], in: bar)
          },
          slider("渐变方向", \.angle, Look.angleRange, "°") { _ in },
        ], spacing: 10))

    materials.segmentCount = Material.choices.count
    for (i, m) in Material.choices.enumerated() { materials.setLabel(m.name, forSegment: i) }
    materials.trackingMode = .selectOne
    materials.segmentDistribution = .fillEqually
    materials.target = self
    materials.action = #selector(material(_:))
    materials.setAccessibilityLabel("材质")
    let surface = Card(
      column(
        [
          NSStackView(views: [materials]),
          slider("不透明度", \.opacity, Look.opacityRange, "%") { [unowned self] bar in
            NSColor.labelColor.withAlphaComponent(0.16).setFill()
            for x in 0...Int(bar.width / 5) {
              for y in 0...3 where (x + y) % 2 == 0 {
                NSRect(x: bar.minX + CGFloat(x) * 5, y: bar.minY + CGFloat(y) * 5, width: 5, height: 5).fill()
              }
            }
            blend([tones.near.withAlphaComponent(0.05), tones.near], in: bar)
          },
          slider("文字清晰", \.clarity, Look.clarityRange, "%") { [unowned self] bar in
            blend([NSColor.labelColor.withAlphaComponent(0.05), NSColor.labelColor.withAlphaComponent(0.55)], in: bar)
          },
          slider("颗粒", \.grain, Look.grainRange, "%") { bar in
            guard let ctx = NSGraphicsContext.current?.cgContext, let noise = Wash.noise else { return }
            // Fade in from the left with a few strips. This is only a preview.
            for i in 0..<20 {
              let strip = NSRect(
                x: bar.minX + bar.width * CGFloat(i) / 20, y: bar.minY, width: bar.width / 20 + 0.5,
                height: bar.height)
              ctx.saveGState()
              ctx.clip(to: strip)
              ctx.setAlpha(CGFloat(i) / 20)
              ctx.draw(noise, in: NSRect(x: 0, y: 0, width: noise.width / 2, height: noise.height / 2))
              ctx.restoreGState()
            }
          },
          slider("颗粒粗细", \.coarse, Look.coarseRange, "×") { _ in },
        ], spacing: 10))
    materials.widthAnchor.constraint(equalToConstant: 344).isActive = true
    sliders[4].slider.toolTip = "只用于液态玻璃，越低越能看清后面的内容"

    let reset = NSButton(title: "恢复默认", target: self, action: #selector(reset(_:)))
    for view in [back, hostCard, palette, surface, reset] as [NSView] { looks.addArrangedSubview(view) }
    looks.orientation = .vertical
    looks.alignment = .centerX
    looks.spacing = 12

    for (toggle, action) in [
      (learning, #selector(toggleLearning(_:))), (logging, #selector(toggleLogging(_:))),
    ] {
      toggle.target = self
      toggle.action = action
    }
    learning.setAccessibilityLabel("学习我主动选的词")
    logging.setAccessibilityLabel("记录选词和前文")
    forget.title = "忘记"
    forget.target = self
    forget.action = #selector(forgetLatest(_:))
    let reveal = NSButton(title: "打开", target: self, action: #selector(reveal(_:)))
    note(status, width: 344)
    note(about, width: 344)
    let words = Card(
      column(
        [
          row(NSTextField(labelWithString: "学习我主动选的词"), learning), rule(), row(recent, forget),
        ], spacing: 10))
    let record = Card(
      column(
        [
          row(NSTextField(labelWithString: "记录选词和前文"), logging), rule(),
          row(NSTextField(labelWithString: "记录文件夹"), reveal),
        ], spacing: 10))
    for view in [words, record, status, about] as [NSView] { general.addArrangedSubview(view) }
    general.orientation = .vertical
    general.alignment = .centerX
    general.spacing = 12

    tabs.selectedSegment = 0
    tabs.target = self
    tabs.action = #selector(turn(_:))
    let stack = NSStackView(views: [tabs, looks, general])
    stack.orientation = .vertical
    stack.alignment = .centerX
    stack.spacing = 14
    stack.translatesAutoresizingMaskIntoConstraints = false
    let page = NSVisualEffectView()
    page.material = .sidebar
    page.state = .active
    page.addSubview(stack)
    panel.contentView = page
    let top = stack.topAnchor.constraint(equalTo: page.topAnchor, constant: 12)
    self.top = top
    NSLayoutConstraint.activate([
      top,
      stack.bottomAnchor.constraint(equalTo: page.bottomAnchor, constant: -16),
      stack.leadingAnchor.constraint(equalTo: page.leadingAnchor, constant: 16),
      stack.trailingAnchor.constraint(equalTo: page.trailingAnchor, constant: -16),
      back.widthAnchor.constraint(equalToConstant: 372),
      back.heightAnchor.constraint(equalToConstant: 104),
    ])
    for name in [Look.changed, Notification.Name("FlyFeedbackFailed")] {
      NotificationCenter.default.addObserver(self, selector: #selector(sync), name: name, object: nil)
    }
  }
  @objc private func turn(_ sender: Any) {
    looks.isHidden = tabs.selectedSegment != 0
    general.isHidden = !looks.isHidden
    syncGeneral()
    guard let content = panel.contentView else { return }
    content.layoutSubtreeIfNeeded()
    let top = panel.frame.maxY
    panel.setContentSize(content.fittingSize)
    panel.setFrameOrigin(NSPoint(x: panel.frame.minX, y: top - panel.frame.height))
  }
  private func syncGeneral() {
    let words = PersonalLexicon.live
    learning.state = words.enabled ? .on : .off
    latest = words.enabled && !IsSecureEventInputEnabled() ? words.latest.map { ($0.keys, $0.text) } : nil
    forget.isEnabled = latest != nil
    recent.stringValue = latest.map { "最近学习：" + $0.text } ?? "没有最近学习的词"
    let log = FeedbackLog.live
    logging.state = log?.enabled == true ? .on : .off
    var lines = ["内容只以明文保存在本机。"]
    if words.failed { lines.append("个人词库读写失败，已暂停。") }
    if log?.errorMessage != nil { lines.append("记录写入失败，已暂停。") }
    status.stringValue = lines.joined(separator: "\n")
    about.stringValue = scope.about ?? ""
  }

  @objc private func sync() {
    let look = Look.current
    wheel.color = look.custom
    follow.state = look.custom == nil ? .on : .off
    materials.selectedSegment = Material.choices.firstIndex(of: look.material) ?? 0
    for row in sliders {
      let v = look[keyPath: row.path]
      row.slider.doubleValue = v
      row.value.stringValue =
        row.unit == "%" ? "\(Int((v * 100).rounded()))%"
        : row.unit == "°" ? "\(Int(v.rounded()))°" : String(format: "%.1f×", v)
    }
    sliders[3].slider.isEnabled = look.gradient > 0
    sliders[4].slider.isEnabled = look.material.effective == .glass
    sliders[7].slider.isEnabled = look.grain > 0
    sliders[5].slider.isEnabled = look.material.effective != .solid
    let host = scope.host.flatMap { $0.isEmpty ? nil : $0 }
    hostCard.isHidden = scope.about == nil
    let app = host.flatMap { NSRunningApplication.runningApplications(withBundleIdentifier: $0).first }
    hostName.stringValue = app?.localizedName ?? host ?? "默认"
    hostIcon.image = app?.icon ?? NSImage(systemSymbolName: "app.dashed", accessibilityDescription: nil)
    hostName.toolTip = "右侧两项只用于这个应用"
    let chosen = scope.about == nil ? 0 : HostTheme.style(for: host)
    let shade = HostTheme.tone(for: host)
    style.selectItem(at: chosen + 1)
    tone.selectItem(at: shade.rawValue)
    tone.isEnabled = chosen == 0 && host != nil
    let skin =
      chosen > 0
      ? Skin.examples[chosen - 1]
      : HostTheme.adaptive(appearance: panel.effectiveAppearance, accent: scope.accent, tone: shade)
    sample.isHidden = chosen < 0
    native.isHidden = chosen >= 0
    back.dark = skin.dark
    native.textColor = skin.dark ? .white : .black
    sample.show(skin)
    tones = (paint(skin.selection), paint(Wash.turn(skin.selection, by: 70)))
    for row in sliders { row.slider.needsDisplay = true }
    syncGeneral()
  }
  private func hostChanged() { NotificationCenter.default.post(name: Look.changed, object: nil) }
  @objc private func pickStyle(_ sender: NSPopUpButton) {
    HostTheme.set(sender.indexOfSelectedItem - 1, for: scope.host)
    hostChanged()
  }
  @objc private func pickTone(_ sender: NSPopUpButton) {
    HostTheme.set(Tone(rawValue: sender.indexOfSelectedItem) ?? .auto, for: scope.host)
    hostChanged()
  }
  @objc private func toggleLearning(_ sender: Toggle) {
    PersonalLexicon.live.enabled = sender.state == .on
    syncGeneral()
  }
  @objc private func forgetLatest(_ sender: Any) {
    guard let latest else { return }
    PersonalLexicon.live.forget(latest.text, keys: latest.keys)
    syncGeneral()
  }
  @objc private func toggleLogging(_ sender: Toggle) {
    FeedbackLog.live?.enabled = sender.state == .on
    syncGeneral()
  }
  @objc private func reveal(_ sender: Any) {
    guard let log = FeedbackLog.live else { return }
    do {
      try log.prepare()
      NSWorkspace.shared.open(log.folder)
    } catch { NSAlert(error: error).runModal() }
  }
  @objc private func followIcon(_ sender: Toggle) {
    Look.current.custom = sender.state == .on ? nil : Self.swatches[5]
  }
  @objc private func swatch(_ sender: NSButton) { Look.current.custom = sender.tag }
  @objc private func material(_ sender: NSSegmentedControl) {
    Look.current.material = Material.choices[sender.selectedSegment]
  }
  @objc private func slide(_ sender: NSSlider) {
    Look.current[keyPath: sliders[sender.tag].path] = sender.doubleValue
  }
  @objc private func reset(_ sender: Any) { Look.current = Look() }
}

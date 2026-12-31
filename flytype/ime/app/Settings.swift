import AppKit
import Carbon

/// What the page shows about the application being typed in. The trial has no host.
struct SettingsScope {
  var accent: HostTheme.Accent?
  var about: String?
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
  private let sample = CandidateSample()
  private let back = SampleBack()
  private let palettes = NSSegmentedControl()
  private var sliders: [(slider: TrackSlider, path: WritableKeyPath<Look, Double>)] = []
  private let materials = NSSegmentedControl()
  private let motions = NSSegmentedControl()
  private let charms = NSSegmentedControl()
  private let surfaceTitle = NSTextField(labelWithString: "")
  private let motionTitle = NSTextField(labelWithString: "")
  private var built = false
  private var scope = SettingsScope()
  private let tabs = NSSegmentedControl(
    labels: ["外观", "词库与记录"], trackingMode: .selectOne, target: nil, action: nil)
  private let looks = NSStackView()
  private let general = NSStackView()
  private var top: NSLayoutConstraint?
  private var tint = NSColor.controlAccentColor
  private let learning = Toggle()
  private let forget = NSButton(title: "", target: nil, action: nil)
  private var latest: (keys: String, text: String)?
  private let logging = Toggle()
  private let recent = NSTextField(labelWithString: "")
  private let status = NSTextField(wrappingLabelWithString: "")
  private let about = NSTextField(wrappingLabelWithString: "")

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
  private func choice(_ control: NSSegmentedControl, _ labels: [String], _ name: String, _ action: Selector) {
    control.segmentCount = labels.count
    for (i, label) in labels.enumerated() { control.setLabel(label, forSegment: i) }
    control.trackingMode = .selectOne
    control.segmentDistribution = .fillProportionally
    control.target = self
    control.action = action
    control.setAccessibilityLabel(name)
  }

  private func slider(
    _ name: String, _ path: WritableKeyPath<Look, Double>, track: @escaping (NSRect) -> Void
  ) -> NSStackView {
    let slider = TrackSlider()
    slider.minValue = 0
    slider.maxValue = 1
    slider.target = self
    slider.action = #selector(slide(_:))
    slider.tag = sliders.count
    slider.track = track
    slider.setAccessibilityLabel(name)
    slider.widthAnchor.constraint(equalToConstant: 220).isActive = true
    sliders.append((slider, path))
    return row(NSTextField(labelWithString: name), slider)
  }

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
    back.addSubview(sample)
    back.addSubview(sample.charm)
    sample.translatesAutoresizingMaskIntoConstraints = false
    // Grows to the right as words change, like the real one.
    sample.leadingAnchor.constraint(equalTo: back.leadingAnchor, constant: 52).isActive = true
    sample.centerYAnchor.constraint(equalTo: back.centerYAnchor).isActive = true

    choice(palettes, Palette.allCases.map(\.name), "颜色", #selector(pickPalette(_:)))
    choice(materials, Material.choices.map(\.name), "质感", #selector(pickMaterial(_:)))
    choice(motions, Motion.allCases.map(\.name), "动效", #selector(pickMotion(_:)))
    choice(charms, CharmView.choices.map { $0.isEmpty ? "无" : $0 }, "挂件", #selector(pickCharm(_:)))
    materials.widthAnchor.constraint(equalToConstant: 344).isActive = true
    let color = Card(
      column(
        [
          row(NSTextField(labelWithString: "颜色"), palettes), rule(),
          slider("浓淡", \.depth) { [unowned self] bar in
            NSGradient(colors: [tint.withAlphaComponent(0.05), tint])?.draw(in: bar, angle: 0)
          },
        ], spacing: 10))
    let surface = Card(
      column(
        [
          surfaceTitle, NSStackView(views: [materials]), rule(),
          slider("通透", \.clear) { bar in
            let ink = NSColor.labelColor
            NSGradient(colors: [ink.withAlphaComponent(0.45), ink.withAlphaComponent(0.02)])?.draw(in: bar, angle: 0)
          },
          slider("颗粒", \.grain) { bar in
            guard let ctx = NSGraphicsContext.current?.cgContext, let noise = Wash.noise else { return }
            // Fades in from the left with a few strips. This is only a preview.
            for i in 0..<20 {
              ctx.saveGState()
              ctx.clip(to: NSRect(
                x: bar.minX + bar.width * CGFloat(i) / 20, y: bar.minY, width: bar.width / 20 + 0.5,
                height: bar.height))
              ctx.setAlpha(CGFloat(i) / 20)
              ctx.draw(noise, in: NSRect(x: 0, y: 0, width: noise.width / 2, height: noise.height / 2))
              ctx.restoreGState()
            }
          },
        ], spacing: 10))
    let motion = Card(
      column(
        [
          row(motionTitle, motions), rule(), row(NSTextField(labelWithString: "挂件"), charms),
        ], spacing: 10))
    for view in [back, color, surface, motion] as [NSView] { looks.addArrangedSubview(view) }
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
    fit()
  }
  /// Resizes to the content and keeps the top edge in place.
  private func fit() {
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
    palettes.selectedSegment = Palette.allCases.firstIndex(of: look.palette) ?? 0
    materials.selectedSegment = Material.choices.firstIndex(of: look.material) ?? 0
    motions.selectedSegment = Motion.allCases.firstIndex(of: look.motion) ?? 0
    charms.selectedSegment = CharmView.choices.firstIndex(of: look.charm) ?? 0
    surfaceTitle.stringValue = Material.allowed ? "质感" : "质感（系统已降低透明度，显示为纯色）"
    motionTitle.stringValue = Motion.allowed ? "动效" : "动效（系统已关闭）"
    let skin = HostTheme.adaptive(appearance: panel.effectiveAppearance, accent: scope.accent)
    back.dark = skin.dark
    sample.show(skin)
    tint = paint(skin.selection)
    for (slider, path) in sliders {
      slider.doubleValue = look[keyPath: path]
      slider.isEnabled = path == \.depth || Material.allowed && (path == \.grain || look.material != .solid)
      slider.needsDisplay = true
    }
    syncGeneral()
  }
  @objc private func pickPalette(_ sender: NSSegmentedControl) {
    Look.current.palette = Palette.allCases[sender.selectedSegment]
  }
  @objc private func pickMaterial(_ sender: NSSegmentedControl) {
    Look.current.material = Material.choices[sender.selectedSegment]
  }
  @objc private func pickMotion(_ sender: NSSegmentedControl) {
    Look.current.motion = Motion.allCases[sender.selectedSegment]
    sample.demo()
  }
  @objc private func pickCharm(_ sender: NSSegmentedControl) {
    Look.current.charm = CharmView.choices[sender.selectedSegment]
    sample.demo()
  }
  @objc private func slide(_ sender: NSSlider) {
    Look.current[keyPath: sliders[sender.tag].path] = sender.doubleValue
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
}

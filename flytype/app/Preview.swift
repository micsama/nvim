import AppKit

// A normal local window for trying the same engine without registering an input source.
final class TrialText: NSTextView {
  #if MIXED
  let input = CursorEngine()
  #else
  let input = CursorEngine(log: FeedbackLog.live)
  #endif
  let list = CandidatePanel()
  private let cursor = CursorContext()
  var skin = 0
  var accent: HostTheme.Accent?
  private let replacement = NSRange(location: NSNotFound, length: 0)
  // The standalone trial has no IMK deactivation callback.
  private func leavingForLatin(_ event: NSEvent) -> Bool {
    (event.type == .flagsChanged && event.keyCode == 57)
      || (event.type == .keyDown && event.modifierFlags.contains(.capsLock))
  }
  override func flagsChanged(with event: NSEvent) {
    if leavingForLatin(event) { finish() }
    super.flagsChanged(with: event)
  }
  override func keyDown(with event: NSEvent) {
    if leavingForLatin(event) { finish() }
    guard let key = token(event), let input else {
      super.keyDown(with: event)
      return
    }
    KeyTiming.sample = KeyTiming()
    let start = KeyTiming.now()
    let busy = input.frame.composing
    if !busy {
      input.setCaretPrefix(
        cursor.read(
          for: key, composing: false, secure: false, limit: input.contextLength,
          selection: { self.selectedRange() },
          substring: { range in
            var actual = range
            let result = self.attributedSubstring(forProposedRange: range, actualRange: &actual)
            return actual == range ? result : nil
          }))
    }
    let engineTime = KeyTiming.now()
    KeyTiming.sample.context = KeyTiming.ms(start)
    if busy { TypingPace.key() }
    let result = input.handle(key)
    if result.handled && !busy { TypingPace.key() }
    KeyTiming.sample.engine = KeyTiming.ms(engineTime)
    if busy || result.handled { update(result) }
    if !result.handled { super.keyDown(with: event) }
  }
  func update(_ effect: Effect) {
    guard let f = input?.frame else { return }
    let markTime = KeyTiming.now()
    if !effect.text.isEmpty {
      insertText(effect.text, replacementRange: replacement)
      KeyTiming.sample.insert = KeyTiming.ms(markTime)
    }
    if f.composing || effect.text.isEmpty {
      let preeditStart = KeyTiming.now()
      setMarkedText(
        f.marked, selectedRange: NSRange(location: f.marked.utf16.count, length: 0),
        replacementRange: replacement)
      KeyTiming.sample.preedit = KeyTiming.ms(preeditStart)
    }
    KeyTiming.sample.marked = KeyTiming.ms(markTime)
    guard !f.items.isEmpty else {
      list.hide()
      return
    }
    let locating = KeyTiming.now()
    let anchor = firstRect(forCharacterRange: markedRange(), actualRange: nil)
    KeyTiming.sample.anchor = KeyTiming.ms(locating)
    let theming = KeyTiming.now()
    let theme =
      skin == 0
      ? HostTheme.adaptive(
        appearance: effectiveAppearance,
        background: backgroundColor, accent: accent) : Skin.examples[skin - 1]
    KeyTiming.sample.theme = KeyTiming.ms(theming)
    list.show(
      f, at: anchor, skin: theme,
      turn: { [weak self] back in
        guard let self, let input = self.input else { return }
        self.update(input.handle(back ? "-" : "="))
      }
    ) { [weak self] i in
      guard let self, let input = self.input else { return }
      self.update(input.selectVisible(i))
    }
  }
  func finish() {
    if let input, input.frame.composing { update(input.handle("commit")) }
    list.hide()
  }
  override func mouseDown(with event: NSEvent) {
    finish()
    input?.leaveClient()
    super.mouseDown(with: event)
  }
}

private final class WindowBackground: NSView {
  override func draw(_ dirtyRect: NSRect) {
    NSColor.windowBackgroundColor.setFill()
    dirtyRect.fill()
  }
}

final class TrialWindow: NSObject, NSWindowDelegate {
  let window = NSWindow(
    contentRect: NSRect(x: 0, y: 0, width: 710, height: 460),
    styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
  let editor = TrialText(frame: NSRect(x: 0, y: 0, width: 646, height: 224))
  private func caption(_ text: String, y: CGFloat, size: CGFloat, bold: Bool = false) {
    let t = NSTextField(labelWithString: text)
    t.font = .systemFont(ofSize: size, weight: bold ? .semibold : .regular)
    t.textColor = bold ? .labelColor : .secondaryLabelColor
    t.frame = NSRect(x: 30, y: y, width: 652, height: size + 10)
    window.contentView?.addSubview(t)
  }
  func setup() {
    let bar = NSMenu()
    let appMenu = NSMenu()
    let first = NSMenuItem()
    bar.addItem(first)
    first.submenu = appMenu
    appMenu.addItem(
      withTitle: "退出小鹤试打", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    let edit = NSMenu(title: "编辑")
    let item = NSMenuItem()
    bar.addItem(item)
    item.submenu = edit
    for (title, action, key) in [
      ("撤销", "undo:", "z"), ("剪切", "cut:", "x"), ("拷贝", "copy:", "c"), ("粘贴", "paste:", "v"),
      ("全选", "selectAll:", "a"),
    ] {
      edit.addItem(withTitle: title, action: NSSelectorFromString(action), keyEquivalent: key)
    }
    NSApp.mainMenu = bar
    editor.allowsUndo = true
    let version =
      Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
    window.title = "小鹤实验室 · 本地试打 " + version
    window.delegate = self
    window.isReleasedWhenClosed = false
    window.center()
    window.contentView = WindowBackground(frame: NSRect(x: 0, y: 0, width: 710, height: 460))
    window.title = "小鹤前文 · " + version
    window.titlebarAppearsTransparent = true
    let emblem = NSImageView(frame: NSRect(x: 30, y: 395, width: 32, height: 32))
    emblem.image =
      NSImage(systemSymbolName: "feather", accessibilityDescription: "小鹤")
      ?? NSImage(systemSymbolName: "paperplane.fill", accessibilityDescription: "小鹤")
    emblem.contentTintColor = .controlAccentColor
    emblem.imageScaling = .scaleProportionallyUpOrDown
    window.contentView?.addSubview(emblem)
    let title = NSTextField(labelWithString: "小鹤前文")
    title.font = .systemFont(ofSize: 22, weight: .semibold)
    title.frame = NSRect(x: 70, y: 394, width: 230, height: 34)
    window.contentView?.addSubview(title)
    #if MIXED
    window.title = "小鹤 · 模型对比（数字选词）"
    title.stringValue = "小鹤 · 对比试打"
    guard editor.input?.modelCount == 3 else { smokeFailure("missing comparison checkpoint") }
    let selector = NSSegmentedControl(labels: ["当前版 778 万", "联合解码", "大型 1579 万"],
      trackingMode: .selectOne, target: self, action: #selector(changeModel(_:)))
    selector.frame = NSRect(x: 285, y: 395, width: 396, height: 32)
    selector.selectedSegment = 0
    selector.refusesFirstResponder = true
    window.contentView?.addSubview(selector)
    caption("切到 ABC 输入，按空格前可点上方按钮切换模型，同一串按键无需重打。", y: 358, size: 13)
    #else
    caption("试打时切到 ABC。在「如」或「通」后输入 go，看看首选怎么变。", y: 358, size: 13)
    let menu = NSSegmentedControl(
      labels: ["跟随应用"] + Skin.examples.map(\.name), trackingMode: .selectOne, target: self,
      action: #selector(change(_:)))
    menu.frame = NSRect(x: 385, y: 395, width: 296, height: 32)
    menu.selectedSegment = 0
    window.contentView?.addSubview(menu)
    #endif
    hosts.frame = NSRect(x: 28, y: 314, width: 260, height: 28)
    hosts.addItem(withTitle: "模拟应用")
    for app in NSWorkspace.shared.runningApplications where app.activationPolicy == .regular {
      guard let id = app.bundleIdentifier, let name = app.localizedName else { continue }
      let item = NSMenuItem(title: name, action: nil, keyEquivalent: "")
      item.representedObject = id
      let icon = app.icon?.copy() as? NSImage
      icon?.size = NSSize(width: 16, height: 16)
      item.image = icon
      hosts.menu?.addItem(item)
    }
    let settings = NSButton(
      title: "设置…", image: NSImage(systemSymbolName: "paintpalette", accessibilityDescription: nil) ?? NSImage(),
      target: self, action: #selector(openSettings(_:)))
    settings.imagePosition = .imageLeading
    settings.bezelStyle = .rounded
    settings.frame = NSRect(x: 583, y: 312, width: 100, height: 32)
    window.contentView?.addSubview(settings)
    NotificationCenter.default.addObserver(
      self, selector: #selector(lookChanged), name: Look.changed, object: nil)
    hosts.target = self
    hosts.action = #selector(changeHost(_:))
    window.contentView?.addSubview(hosts)
    let sc = NSScrollView(frame: NSRect(x: 30, y: 75, width: 650, height: 230))
    sc.hasVerticalScroller = true
    sc.borderType = .noBorder
    sc.wantsLayer = true
    sc.layer?.cornerRadius = 14
    sc.layer?.cornerCurve = .continuous
    sc.layer?.masksToBounds = true
    sc.layer?.borderColor = NSColor.gray.withAlphaComponent(0.25).cgColor
    sc.layer?.borderWidth = 1
    sc.frame = NSRect(x: 30, y: 89, width: 650, height: 213)
    editor.font = .systemFont(ofSize: 21)
    editor.isRichText = false
    editor.isAutomaticSpellingCorrectionEnabled = false
    editor.isAutomaticTextReplacementEnabled = false
    editor.isVerticallyResizable = true
    editor.autoresizingMask = [.width]
    editor.textContainer?.widthTracksTextView = true
    editor.maxSize = NSSize(width: 650, height: CGFloat.greatestFiniteMagnitude)
    editor.textContainerInset = NSSize(width: 13, height: 13)
    sc.documentView = editor
    window.contentView?.addSubview(sc)
    #if MIXED
    caption("1–9  选词      ⌥ + 数字  输入数字      空格  确认      Tab  展开      回车  原文      Esc  取消", y: 53, size: 13)
    #else
    caption(
      "空格  确认       1–9  选字       Tab  展开       ⇧Tab  上移       回车  原文       Esc  收起或取消", y: 53,
      size: 12.5)
    #endif
    let state = NSTextField(labelWithString: "记录选词和前文")
    state.font = .systemFont(ofSize: 13, weight: .medium)
    state.frame = NSRect(x: 72, y: 18, width: 116, height: 21)
    window.contentView?.addSubview(state)
    toggle.frame = NSRect(x: 28, y: 17, width: 38, height: 24)
    toggle.controlSize = .small
    toggle.state = FeedbackLog.live?.enabled == false ? .off : .on
    toggle.target = self
    toggle.action = #selector(toggleLog(_:))
    window.contentView?.addSubview(toggle)
    details.frame = NSRect(x: 190, y: 18, width: 370, height: 20)
    details.font = .systemFont(ofSize: 12)
    details.textColor = .secondaryLabelColor
    window.contentView?.addSubview(details)
    refreshStatus()
    NotificationCenter.default.addObserver(
      self, selector: #selector(refreshStatus), name: Notification.Name("FlyFeedbackFailed"),
      object: nil)
    let open = NSButton(
      title: "查看日志",
      image: NSImage(systemSymbolName: "folder", accessibilityDescription: nil) ?? NSImage(),
      target: self, action: #selector(reveal))
    open.frame = NSRect(x: 573, y: 12, width: 110, height: 32)
    open.bezelStyle = .rounded
    window.contentView?.addSubview(open)
  }
  #if MIXED
  @objc func changeModel(_ sender: NSSegmentedControl) {
    editor.input?.switchModel(sender.selectedSegment)
    window.makeFirstResponder(editor)
    if editor.input?.frame.composing == true { editor.update(Effect()) }
  }
  #endif
  private let toggle = NSSwitch()
  private let details = NSTextField(labelWithString: "")
  @objc private func refreshStatus() {
    let log = FeedbackLog.live
    toggle.state = log?.enabled == false ? .off : .on
    #if MIXED
    let message = "本机明文保存 · 按键、前文、三版候选及上屏结果"
    #else
    let message = "本机明文保存 · 最多 8 字前文"
    #endif
    details.stringValue =
      log?.errorMessage != nil
      ? "写入失败，已暂停" : toggle.state == .on ? message : "试打记录已暂停"
  }
  @objc func toggleLog(_ sender: NSSwitch) {
    FeedbackLog.live?.enabled = sender.state == .on
    refreshStatus()
    window.makeFirstResponder(editor)
  }
  @objc func reveal() {
    guard let log = FeedbackLog.live else { return }
    do {
      try log.prepare()
      NSWorkspace.shared.open(log.folder)
    } catch { NSAlert(error: error).runModal() }
  }
  func present() {
    setup()
    window.makeKeyAndOrderFront(nil)
    window.makeFirstResponder(editor)
    NSApp.activate(ignoringOtherApps: true)
  }
  @objc func change(_ sender: NSSegmentedControl) {
    editor.skin = sender.selectedSegment
    window.makeFirstResponder(editor)
    if editor.input?.frame.composing == true { editor.update(Effect()) }
  }
  private let hosts = NSPopUpButton()
  @objc func openSettings(_ sender: Any) {
    SettingsPanel.shared.open(SettingsScope(accent: editor.accent))
    window.makeFirstResponder(editor)
  }
  @objc private func lookChanged() { refresh() }
  private func refresh() {
    window.makeFirstResponder(editor)
    if editor.input?.frame.composing == true { editor.update(Effect()) }
  }
  @objc func changeHost(_ sender: NSPopUpButton) {
    editor.accent = HostTheme.accent(for: sender.selectedItem?.representedObject as? String)
    SettingsPanel.shared.follow(SettingsScope(accent: editor.accent))
    refresh()
  }
  func windowDidResignKey(_ notification: Notification) {
    editor.finish()
    editor.input?.leaveClient()
  }
  func windowWillClose(_ notification: Notification) {
    editor.list.hide()
    FeedbackLog.live?.flush()
    NSApp.terminate(nil)
  }
}

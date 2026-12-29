import AppKit
import Carbon
import InputMethodKit

@objc(FlyInputController)
final class FlyInputController: IMKInputController {
  #if CURSOR
    private lazy var engine: (any ConversionEngine)? = CursorEngine(log: FeedbackLog.live)
  #else
    private lazy var engine: (any ConversionEngine)? = FlyEngine()
  #endif
  private lazy var systemList: IMKCandidates? = {
    let panel = IMKCandidates(
      server: server(), panelType: IMKCandidatePanelType(kIMKSingleRowSteppingCandidatePanel))
    panel?.setAttributes([IMKCandidatesSendServerKeyEventFirst: true])
    return panel
  }()
  private let cursor = CursorContext()
  #if CURSOR
    private var recent = RecentCommits()
  #endif
  private var pane: CandidatePanel?
  private var host: String?
  private var accent: NSColor?
  private var currentStyle = HostTheme.style(for: nil)
  override func activateServer(_ sender: Any!) {
    super.activateServer(sender)
    let id = (sender as? IMKTextInput)?.bundleIdentifier() ?? client()?.bundleIdentifier()
    #if CURSOR
      recent = RecentCommits()
    #endif
    if id != host {
      host = id
      accent = nil
      if let id, !id.isEmpty {
        let app = NSRunningApplication.runningApplications(withBundleIdentifier: id).first
        accent = HostTheme.tint(app?.icon)
      }
    }
    currentStyle = HostTheme.style(for: host)
  }
  private var noRange: NSRange { NSRange(location: NSNotFound, length: 0) }
  #if CURSOR
    override func recognizedEvents(_ sender: Any!) -> Int {
      Int(NSEvent.EventTypeMask.keyDown.union([.flagsChanged, .leftMouseDown]).rawValue)
    }
  #endif
  override func handle(_ event: NSEvent!, client sender: Any!) -> Bool {
    if IsSecureEventInputEnabled() {
      #if CURSOR
        recent = RecentCommits()
      #endif
      engine?.leaveClient()
      hideLists()
      return false
    }
    #if CURSOR
      if let event, leavingForLatin(event) || event.type == .leftMouseDown {
        commitComposition(sender)
        recent = RecentCommits()
        return false
      }
    #endif
    guard let event, let key = token(event), let engine, let client = sender as? IMKTextInput else {
      return false
    }
    #if CURSOR
      KeyTiming.sample = KeyTiming()
      let start = KeyTiming.now()
    #endif
    let busy = engine.frame.composing
    if !busy {
      var range: NSRange?
      let text = cursor.read(
        for: key, composing: false, secure: false,
        selection: {
          let r = client.selectedRange()
          range = r
          return r
        }, substring: { client.attributedSubstring(from: $0) })
      #if CURSOR
        engine.setCaretPrefix(recent.context(text, range: range))
      #else
        engine.setCaretPrefix(text)
      #endif
    }
    #if CURSOR
      let engineTime = KeyTiming.now()
      KeyTiming.sample.context = KeyTiming.ms(start)
    #endif
    let effect = engine.handle(key)
    #if CURSOR
      KeyTiming.sample.engine = KeyTiming.ms(engineTime)
    #endif
    #if CURSOR
      if !effect.handled { recent.pass(key) }
    #endif
    if busy || effect.handled { apply(effect, to: client) }
    #if CURSOR
      if effect.handled { KeyTiming.record(start: start) }
    #endif
    return effect.handled
  }
  private func apply(_ effect: Effect, to client: IMKTextInput) {
    guard let f = engine?.frame else { return }
    #if CURSOR
      let markTime = KeyTiming.now()
    #endif
    if !effect.text.isEmpty {
      client.insertText(effect.text, replacementRange: noRange)
      #if CURSOR
        recent.note(effect.text)
      #endif
    }
    if f.composing || effect.text.isEmpty {
      client.setMarkedText(
        f.marked, selectionRange: NSRange(location: f.marked.utf16.count, length: 0),
        replacementRange: noRange)
    }
    #if CURSOR
      KeyTiming.sample.marked = KeyTiming.ms(markTime)
    #endif
    display(f, client)
  }
  private func hideLists() {
    systemList?.hide()
    pane?.hide()
  }
  private func display(_ f: Frame, _ client: IMKTextInput) {
    guard !f.items.isEmpty else {
      hideLists()
      return
    }
    if currentStyle >= 0 || f.expanded {
      #if CURSOR
        let locating = KeyTiming.now()
      #endif
      var anchor = NSRect.zero
      let attributes = client.attributes(forCharacterIndex: 0, lineHeightRectangle: &anchor)
      // Some hosts do not supply caret geometry. Use the native panel's location if available.
      if f.expanded && anchor.height <= 0, let bounds = systemList?.candidateFrame(),
        bounds.height > 0
      {
        anchor = NSRect(x: bounds.minX, y: bounds.maxY + 4, width: 1, height: 1)
      }
      #if CURSOR
        KeyTiming.sample.anchor = KeyTiming.ms(locating)
      #endif
      if anchor.height > 0 {
        systemList?.hide()
        if pane == nil { pane = CandidatePanel() }
        #if CURSOR
          let theming = KeyTiming.now()
        #endif
        let skin =
          currentStyle > 0
          ? Skin.examples[currentStyle - 1]
          : HostTheme.adaptive(
            appearance: NSApp.effectiveAppearance,
            background: attributes?[NSAttributedString.Key.backgroundColor.rawValue] as? NSColor,
            foreground: attributes?[NSAttributedString.Key.foregroundColor.rawValue] as? NSColor,
            accent: accent)
        #if CURSOR
          KeyTiming.sample.theme = KeyTiming.ms(theming)
        #endif
        pane?.show(
          f, at: anchor, skin: skin,
          turn: { [weak self] back in
            guard let self, let engine = self.engine, let c = self.client() else { return }
            self.apply(engine.handle(back ? "-" : "="), to: c)
          }
        ) { [weak self] position in
          self?.choose(position, visible: true)
        }
        return
      }
    }
    pane?.hide()
    systemList?.update()
    systemList?.show(kIMKLocateCandidatesBelowHint)
    if let list = systemList, f.items.indices.contains(f.active) {
      _ = list.selectCandidate(withIdentifier: list.candidateIdentifier(atLineNumber: f.active))
    }
  }
  override func candidates(_ sender: Any!) -> [Any]! {
    engine?.frame.items.map { $0.text } ?? []
  }
  private func choose(_ i: Int, visible: Bool = false) {
    guard !IsSecureEventInputEnabled(), let engine, let client = client() else { return }
    apply(visible ? engine.selectVisible(i) : engine.select(i), to: client)
  }
  override func candidateSelected(_ value: NSAttributedString!) {
    if let value, let i = engine?.frame.items.firstIndex(where: { $0.text == value.string }) {
      choose(i)
    }
  }
  override func commitComposition(_ sender: Any!) {
    guard let engine, engine.frame.composing else { return }
    guard !IsSecureEventInputEnabled(), let c = (sender as? IMKTextInput) ?? client() else {
      engine.leaveClient()
      hideLists()
      return
    }
    let e = engine.handle("return")
    apply(e, to: c)
  }
  override func deactivateServer(_ sender: Any!) {
    commitComposition(sender)
    #if CURSOR
      recent = RecentCommits()
    #endif
    engine?.leaveClient()
    hideLists()
    super.deactivateServer(sender)
  }
  override func inputControllerWillClose() {
    hideLists()
    engine = nil
    super.inputControllerWillClose()
  }
  private func style(_ n: Int) {
    HostTheme.set(n, for: host)
    currentStyle = n
    if let f = engine?.frame, let c = client() { display(f, c) }
  }
  @objc func nativeStyle(_ sender: Any) { style(-1) }
  @objc func autoStyle(_ sender: Any) { style(0) }
  @objc func blueStyle(_ sender: Any) { style(1) }
  @objc func greenStyle(_ sender: Any) { style(2) }
  @objc func darkStyle(_ sender: Any) { style(3) }
  #if CURSOR
    @objc func toggleFeedback(_ sender: Any) { FeedbackLog.live?.enabled.toggle() }
    @objc func showFeedback(_ sender: Any) {
      guard let log = FeedbackLog.live else { return }
      do {
        try log.prepare()
        NSWorkspace.shared.open(log.folder)
      } catch { NSAlert(error: error).runModal() }
    }
  #else
    @objc func toggleLearning(_ sender: Any) {
      RimeRuntime.preferences.enabled.toggle()
      UserDefaults.standard.set(!RimeRuntime.preferences.enabled, forKey: "pauseLearning")
    }
    @objc func eraseLearning(_ sender: Any) {
      let alert = NSAlert()
      alert.messageText = "清除本机选词记忆？"
      alert.informativeText = "只删除小鹤实验室记录的选词偏好。基础词典和领域词表不受影响。"
      alert.addButton(withTitle: "取消")
      alert.addButton(withTitle: "清除")
      if alert.runModal() == .alertSecondButtonReturn {
        do { try RimeRuntime.preferences.forget() } catch { NSAlert(error: error).runModal() }
      }
    }
  #endif
  override func menu() -> NSMenu! {
    let menu = NSMenu()
    menu.addItem(
      withTitle: host?.isEmpty == false ? "当前应用的候选窗" : "默认候选窗", action: nil, keyEquivalent: "")
    let actions = [
      #selector(nativeStyle(_:)), #selector(autoStyle(_:)), #selector(blueStyle(_:)),
      #selector(greenStyle(_:)),
      #selector(darkStyle(_:)),
    ]
    for (i, name) in (["系统候选窗", "自动配色"] + Skin.examples.map(\.name)).enumerated() {
      let item = menu.addItem(withTitle: name, action: actions[i], keyEquivalent: "")
      item.target = self
      item.state = HostTheme.style(for: host) == i - 1 ? .on : .off
    }
    menu.addItem(.separator())
    #if CURSOR
      let version =
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
      menu.addItem(withTitle: "小鹤前文 " + version, action: nil, keyEquivalent: "")
      let toggle = menu.addItem(
        withTitle: "记录本机选词和前文", action: #selector(toggleFeedback(_:)), keyEquivalent: "")
      toggle.target = self
      toggle.state = FeedbackLog.live?.enabled == true ? .on : .off
      if FeedbackLog.live?.errorMessage != nil {
        menu.addItem(withTitle: "日志写入失败，已暂停", action: nil, keyEquivalent: "")
      }
      menu.addItem(withTitle: "打开反馈日志…", action: #selector(showFeedback(_:)), keyEquivalent: "")
        .target = self
    #else
      let toggle = menu.addItem(
        withTitle: "本机选词记忆", action: #selector(toggleLearning(_:)), keyEquivalent: "")
      toggle.target = self
      toggle.state = RimeRuntime.preferences.enabled ? .on : .off
      menu.addItem(withTitle: "清除选词记忆…", action: #selector(eraseLearning(_:)), keyEquivalent: "")
        .target = self
    #endif
    return menu
  }
}

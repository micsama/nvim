import AppKit
import Carbon
import InputMethodKit

@objc(FlyInputController)
final class FlyInputController: IMKInputController {
  private lazy var engine = CursorEngine(log: FeedbackLog.live, personal: PersonalLexicon.live)
  // IMK consults the candidate panel while routing events across client sessions.
  // Keep one panel alive for the lifetime of the server.
  private static var sharedList: IMKCandidates?
  private var systemList: IMKCandidates? {
    if let panel = Self.sharedList { return panel }
    let panel = IMKCandidates(
      server: server(), panelType: IMKCandidatePanelType(kIMKSingleRowSteppingCandidatePanel))
    panel?.setAttributes([IMKCandidatesSendServerKeyEventFirst: true])
    Self.sharedList = panel
    return panel
  }
  private let cursor = CursorContext()
  private var recent = RecentCommits()
  private var pane: CandidatePanel?
  private var host: String?
  private var accent: NSColor?
  private var currentStyle = HostTheme.style(for: nil)
  override func activateServer(_ sender: Any!) {
    super.activateServer(sender)
    let id = (sender as? IMKTextInput)?.bundleIdentifier() ?? client()?.bundleIdentifier()
    recent = RecentCommits()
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
  // Use the default IMK event mask. macOS handles Caps Lock and ends composition.
  override func handle(_ event: NSEvent!, client sender: Any!) -> Bool {
    if IsSecureEventInputEnabled() {
      recent = RecentCommits()
      engine?.leaveClient()
      hideLists()
      return false
    }
    if let event, event.type == .leftMouseDown {
      commitComposition(sender)
      recent = RecentCommits()
      return false
    }
    guard let event, let key = token(event), let engine, let client = sender as? IMKTextInput else {
      return false
    }
    KeyTiming.sample = KeyTiming()
    let start = KeyTiming.now()
    let busy = engine.frame.composing
    if !busy {
      var range: NSRange?
      let text = cursor.read(
        for: key, composing: false, secure: false, limit: engine.contextLength,
        selection: {
          let r = client.selectedRange()
          range = r
          return r
        }, substring: { client.attributedSubstring(from: $0) })
      engine.setCaretPrefix(recent.context(text, range: range))
    }
    let engineTime = KeyTiming.now()
    KeyTiming.sample.context = KeyTiming.ms(start)
    let effect = engine.handle(key)
    KeyTiming.sample.engine = KeyTiming.ms(engineTime)
    if !effect.handled { recent.pass(key) }
    if busy || effect.handled { apply(effect, to: client) }
    if effect.handled { KeyTiming.record(start: start) }
    return effect.handled
  }
  private func apply(_ effect: Effect, to client: IMKTextInput) {
    guard let engine else { return }
    let f = engine.frame
    let markTime = KeyTiming.now()
    if !effect.text.isEmpty {
      client.insertText(effect.text, replacementRange: noRange)
      KeyTiming.sample.insert = KeyTiming.ms(markTime)
      recent.note(effect.text, limit: engine.contextLength)
    }
    if f.composing || effect.text.isEmpty {
      let preeditStart = KeyTiming.now()
      client.setMarkedText(
        f.marked, selectionRange: NSRange(location: f.marked.utf16.count, length: 0),
        replacementRange: noRange)
      KeyTiming.sample.preedit = KeyTiming.ms(preeditStart)
    }
    KeyTiming.sample.marked = KeyTiming.ms(markTime)
    display(f, client)
  }
  private func hideLists() {
    Self.sharedList?.hide()
    pane?.hide()
  }
  private func display(_ f: Frame, _ client: IMKTextInput) {
    guard !f.items.isEmpty else {
      hideLists()
      return
    }
    if currentStyle >= 0 || f.expanded {
      let locating = KeyTiming.now()
      var anchor = NSRect.zero
      let attributes = client.attributes(forCharacterIndex: 0, lineHeightRectangle: &anchor)
      // Some hosts do not supply caret geometry. Use the native panel's location if available.
      if f.expanded && anchor.height <= 0, let bounds = systemList?.candidateFrame(),
        bounds.height > 0
      {
        anchor = NSRect(x: bounds.minX, y: bounds.maxY + 4, width: 1, height: 1)
      }
      KeyTiming.sample.anchor = KeyTiming.ms(locating)
      if anchor.height > 0 {
        Self.sharedList?.hide()
        if pane == nil { pane = CandidatePanel() }
        let theming = KeyTiming.now()
        let skin =
          currentStyle > 0
          ? Skin.examples[currentStyle - 1]
          : HostTheme.adaptive(
            appearance: NSApp.effectiveAppearance,
            background: attributes?[NSAttributedString.Key.backgroundColor.rawValue] as? NSColor,
            foreground: attributes?[NSAttributedString.Key.foregroundColor.rawValue] as? NSColor,
            accent: accent)
        KeyTiming.sample.theme = KeyTiming.ms(theming)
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
    let e = engine.handle("commit")
    apply(e, to: c)
  }
  override func deactivateServer(_ sender: Any!) {
    commitComposition(sender)
    recent = RecentCommits()
    engine?.leaveClient()
    hideLists()
    super.deactivateServer(sender)
  }
  override func inputControllerWillClose() {
    hideLists()
    engine?.leaveClient()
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
  @objc func toggleLearning(_ sender: Any) { PersonalLexicon.live.enabled.toggle() }
  @objc func forgetTerm(_ sender: NSMenuItem) {
    guard let pair = sender.representedObject as? [String], pair.count == 2 else { return }
    PersonalLexicon.live.forget(pair[1], keys: pair[0])
  }
  @objc func toggleFeedback(_ sender: Any) { FeedbackLog.live?.enabled.toggle() }
  @objc func showFeedback(_ sender: Any) {
    guard let log = FeedbackLog.live else { return }
    do {
      try log.prepare()
      NSWorkspace.shared.open(log.folder)
    } catch { NSAlert(error: error).runModal() }
  }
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
    let version =
      Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
    let model = engine?.currentModel ?? "未加载"
    let name: String
    switch model {
    case "lattice-gated": name = "balanced + gated"
    case "lattice-half": name = "balanced + gated（半码增强）"
    case "lattice-phrases": name = "半码增强 + 成语诗文"
    case "lattice-modern-phrases", "lattice-modern-mean-pairs-phrases": name = "现代中文 + 半码 + 成语诗文"
    case "lattice-modern-mean-pairs-common-phrases": name = "现代中文 + 半码 + 常用词 + 成语诗文"
    case "lattice-prefix": name = "balanced + gated（固定前文）"
    case "lattice-scale": name = "scale + gated（语料扩容）"
    case "lattice-library": name = "library + gated（教材与诗文）"
    default: name = model
    }
    menu.addItem(withTitle: "小鹤前文 " + version + " · " + name, action: nil, keyEquivalent: "")
    let store = PersonalLexicon.live
    let learn = menu.addItem(
      withTitle: "本机个人词库与主动选词学习", action: #selector(toggleLearning(_:)), keyEquivalent: "")
    learn.target = self
    learn.state = store.enabled ? .on : .off
    if store.failed {
      menu.addItem(withTitle: "个人词库读写失败，已暂停", action: nil, keyEquivalent: "")
    } else if store.enabled, !IsSecureEventInputEnabled(), let last = store.latest {
      let forget = menu.addItem(
        withTitle: "忘记最近学习的「" + last.text + "」", action: #selector(forgetTerm(_:)), keyEquivalent: "")
      forget.representedObject = [last.keys, last.text]
      forget.target = self
    }
    let toggle = menu.addItem(
      withTitle: "记录本机选词和前文", action: #selector(toggleFeedback(_:)), keyEquivalent: "")
    toggle.target = self
    toggle.state = FeedbackLog.live?.enabled == true ? .on : .off
    if FeedbackLog.live?.errorMessage != nil {
      menu.addItem(withTitle: "日志写入失败，已暂停", action: nil, keyEquivalent: "")
    }
    menu.addItem(withTitle: "打开反馈日志…", action: #selector(showFeedback(_:)), keyEquivalent: "")
      .target = self
    return menu
  }
}

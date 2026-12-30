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
  private var accent: HostTheme.Accent?
  private var tone = Tone.auto
  private var currentStyle = HostTheme.style(for: nil)
  override func activateServer(_ sender: Any!) {
    super.activateServer(sender)
    let id = (sender as? IMKTextInput)?.bundleIdentifier() ?? client()?.bundleIdentifier()
    recent = RecentCommits()
    if id != host {
      host = id
      accent = HostTheme.accent(for: id)
    }
    currentStyle = HostTheme.style(for: host)
    tone = HostTheme.tone(for: host)
    Look.reload()
    NotificationCenter.default.removeObserver(self, name: Look.changed, object: nil)
    NotificationCenter.default.addObserver(
      self, selector: #selector(lookChanged), name: Look.changed, object: nil)
    SettingsPanel.shared.follow(scope)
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
    if busy { TypingPace.key() }
    let effect = engine.handle(key)
    if effect.handled && !busy { TypingPace.key() }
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
      spot = nil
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
  // The host answers caret queries synchronously, and can take longer than the rest of the key.
  // The start of a composition rarely moves, so ask once and confirm after the list is on screen.
  private typealias Spot = (anchor: NSRect, attributes: [AnyHashable: Any]?)
  private var spot: Spot?
  private var asked = 0
  private func locate(_ client: IMKTextInput) -> Spot {
    var anchor = NSRect.zero
    let attributes = client.attributes(forCharacterIndex: 0, lineHeightRectangle: &anchor)
    return (anchor, attributes)
  }
  private func confirmSpot(_ client: IMKTextInput) {
    asked += 1
    let current = asked
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.02) { [weak self] in
      guard let self, self.asked == current, let old = self.spot, !IsSecureEventInputEnabled(),
        let f = self.engine?.frame, f.composing
      else { return }
      let new = self.locate(client)
      guard self.asked == current, new.anchor.height > 0, new.anchor != old.anchor else { return }
      self.spot = new
      self.display(f, client)
    }
  }
  private func hideLists() {
    spot = nil
    asked += 1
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
      let known = spot
      var (anchor, attributes) = known ?? locate(client)
      if known == nil, anchor.height > 0 { spot = (anchor, attributes) }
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
            accent: accent, tone: tone)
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
        confirmSpot(client)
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
    NotificationCenter.default.removeObserver(self, name: Look.changed, object: nil)
    commitComposition(sender)
    recent = RecentCommits()
    engine?.leaveClient()
    hideLists()
    TypingPace.rest()
    super.deactivateServer(sender)
  }
  override func inputControllerWillClose() {
    hideLists()
    engine?.leaveClient()
    super.inputControllerWillClose()
  }
  private var scope: SettingsScope {
    SettingsScope(host: host, accent: accent, about: about)
  }
  @objc func openSettings(_ sender: Any) { SettingsPanel.shared.open(scope) }
  @objc private func lookChanged() {
    currentStyle = HostTheme.style(for: host)
    tone = HostTheme.tone(for: host)
    guard let f = engine?.frame, f.composing, let c = client() else { return }
    display(f, c)
  }
  private var offered: (keys: String, text: String)?
  @objc func forgetTerm(_ sender: Any) {
    guard let offered else { return }
    PersonalLexicon.live.forget(offered.text, keys: offered.keys)
  }
  @objc func toggleFeedback(_ sender: Any) { FeedbackLog.live?.enabled.toggle() }
  // Only the everyday actions. Everything else lives on the settings page.
  override func menu() -> NSMenu! {
    let menu = NSMenu()
    let words = PersonalLexicon.live
    offered = words.enabled && !IsSecureEventInputEnabled() ? words.latest.map { ($0.keys, $0.text) } : nil
    if let offered {
      menu.addItem(
        withTitle: "忘记最近学习的「" + offered.text + "」", action: #selector(forgetTerm(_:)), keyEquivalent: "")
        .target = self
    }
    let log = menu.addItem(withTitle: "记录选词和前文", action: #selector(toggleFeedback(_:)), keyEquivalent: "")
    log.target = self
    log.state = FeedbackLog.live?.enabled == true ? .on : .off
    menu.addItem(withTitle: "设置…", action: #selector(openSettings(_:)), keyEquivalent: "").target = self
    return menu
  }
  private var about: String {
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
    return "小鹤前文 " + version + " · " + name
  }
}

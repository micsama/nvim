import AppKit
import InputMethodKit

@main struct Launcher {
  @MainActor static func main() {
    do { try run() } catch {
      FileHandle.standardError.write(Data("FlypyLab: \(error)\n".utf8))
      exit(EXIT_FAILURE)
    }
  }
  @MainActor static func run() throws {
    let demo =
      CommandLine.arguments.contains("--preview")
      || Bundle.main.bundleIdentifier == "local.flypylab.Trial"
    let check = CommandLine.arguments.contains("--smoke")
    let bundle = Bundle.main
    let folder = bundle.resourceURL!.appendingPathComponent("Rime")
    let home = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
      .appendingPathComponent("FlypyLab")
    let temp = FileManager.default.temporaryDirectory.appendingPathComponent(
      "FlypyLab-" + UUID().uuidString)
    try RimeRuntime.start(resources: folder, userDirectory: (demo || check) ? temp : home)
    if demo || check {
      RimeRuntime.preferences = Preferences(terms: RimeRuntime.preferences.terms)
    } else {
      RimeRuntime.preferences.enabled = !UserDefaults.standard.bool(forKey: "pauseLearning")
    }
    guard let probe = FlyEngine() else { throw CocoaError(.fileReadCorruptFile) }
    let app = NSApplication.shared
    if check {
      smokeCheck(NSClassFromString("FlyInputController") == FlyInputController.self)
      for c in "nihcuijp" { _ = probe.handle(String(c)) }
      smokeCheck(probe.handle("space").text == "你好世界")
      let window = TrialWindow()
      let edit = window.editor
      window.setup()
      window.window.makeFirstResponder(edit)
      guard let e = edit.input else { smokeFailure("Missing engine") }
      for c in "jihllmjibj" { _ = e.handle(String(c)) }
      edit.update(e.handle("space"))
      smokeCheck(edit.string == "饥荒联机版")
      func press(_ key: String, _ code: UInt16 = 0) {
        guard
          let event = NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0,
            windowNumber: window.window.windowNumber, context: nil, characters: key,
            charactersIgnoringModifiers: key, isARepeat: false, keyCode: code)
        else { smokeFailure("could not create test event") }
        edit.keyDown(with: event)
      }
      for key in "nihc" { press(String(key)) }
      smokeCheck(edit.hasMarkedText() && edit.string.hasSuffix("nihc"))
      press(" ", 49)
      smokeCheck(!edit.hasMarkedText() && edit.string == "饥荒联机版你好")
      for key in "test" { press(String(key)) }
      press("", 53)
      smokeCheck(edit.string == "饥荒联机版你好")
      // Exercise actual AppKit marked ranges across partial selection, pagination
      // and cancellation with surrounding text, including a UTF-16 surrogate pair.
      let cursor = CursorContext()
      for (busy, secure) in [(true, false), (false, true)] {
        let snapshot = cursor.read(
          for: "a", composing: busy, secure: secure,
          selection: { smokeFailure("unexpected selection") },
          substring: { _ in smokeFailure("unexpected host access") })
        smokeCheck(snapshot == (secure ? "" : nil))
      }
      for range in [
        NSRange(location: NSNotFound, length: 0), NSRange(location: 0, length: 0),
        NSRange(location: 4, length: 2),
      ] {
        let result = cursor.read(
          for: "a", composing: false, secure: false, selection: { range },
          substring: { _ in smokeFailure("unexpected text") })
        smokeCheck(result == (range.location == NSNotFound ? nil : ""))
      }
      for value in [nil, NSAttributedString(string: "wrong length")] {
        smokeCheck(
          cursor.read(
            for: "a", composing: false, secure: false,
            selection: { NSRange(location: 42, length: 0) },
            substring: { q in
              smokeCheck(q == NSRange(location: 2, length: 40))
              return value
            }) == nil)
      }
      for (prefix, expected) in [("如", "果"), ("通", "过")] {
        e.leaveClient()
        edit.string = "🪶此前一行\n" + prefix + "右边"
        edit.setSelectedRange(NSRange(location: edit.string.utf16.count - 2, length: 0))
        for key in "go" {
          press(String(key))
          smokeCheck(e.context == prefix && e.left.isEmpty, "caret snapshot did not match")
        }
        if RimeRuntime.scorer != nil {
          smokeCheck(
            e.frame.items.first?.text == expected,
            "synthetic context \(prefix) expected \(expected), actual \(e.frame.items.map(\.text))"
          )
        }
        press("", 53)
        smokeCheck(e.context.isEmpty && edit.string.hasSuffix("右边"))
      }
      print(
        "PASS  caret snapshot, selected range, unsupported host, secure guard, different left context"
      )
      edit.string = "你好"
      edit.setSelectedRange(NSRange(location: 2, length: 0))
      for key in "uijp" { press(String(key)) }
      smokeCheck(e.frame.items.first?.text == "世界", "shijie is uijp")
      press("", 53)
      if RimeRuntime.sentence != nil {
        edit.string = ""
        e.leaveClient()
        for c in "womfmktmzdquba" { press(String(c)) }
        smokeCheck(e.frame.items.first?.text == "我们明天再去吧", "social model candidate")
        press(" ", 49)
        smokeCheck(edit.string == "我们明天再去吧" && !edit.hasMarkedText())
        print("PASS  native parallel sentence model, automatic commit")
      }
      let prior = "📝 记录"
      edit.string = prior
      edit.setSelectedRange(NSRange(location: prior.utf16.count, length: 0))
      func expectMark(_ text: String) {
        smokeCheck(edit.hasMarkedText() && edit.string == prior + text, "Unexpected preedit")
        smokeCheck(
          edit.markedRange() == NSRange(location: prior.utf16.count, length: text.utf16.count))
      }
      func choose(_ word: String) {
        while !e.frame.items.contains(where: { $0.text == word }) {
          let page = e.frame.page
          smokeCheck(e.frame.hasNext)
          press("=")
          smokeCheck(e.frame.page == page + 1)
        }
        guard let pos = e.frame.items.firstIndex(where: { $0.text == word }) else {
          smokeFailure("candidate missing")
        }
        print("select", word, "page", e.frame.page + 1, "position", pos + 1)
        press(String(pos + 1))
      }
      e.leaveClient()
      for key in "ifyu" { press(String(key)) }
      expectMark("ifyu")
      choose("陈")
      expectMark("陈yu")
      press("=")
      expectMark("陈yu")
      press("-")
      press("", 53)
      smokeCheck(!edit.hasMarkedText() && edit.string == prior)
      for key in "ifyu" { press(String(key)) }
      choose("陈")
      expectMark("陈yu")
      choose("昱")
      smokeCheck(!edit.hasMarkedText() && edit.string == prior + "陈昱")
      for key in "ifyu" { press(String(key)) }
      smokeCheck(e.frame.items.first?.text == "陈昱")
      press("", 53)
      smokeCheck(edit.string == prior + "陈昱")
      press(",", 43)
      smokeCheck(edit.string == prior + "陈昱，" && e.left.hasSuffix("陈昱，"))
      press(" ", 49)
      smokeCheck(edit.string.hasSuffix("， ") && e.left.hasSuffix("， "))
      press("\u{7f}", 51)
      smokeCheck(edit.string.hasSuffix("昱，") && e.left.hasSuffix("昱，"))
      for c in "woheifyuiifj" { press(String(c)) }
      smokeCheck(e.frame.items.contains { $0.text == "我和陈昱吃饭" })
      press("", 53)
      print("PASS  committed punctuation, space, delete and embedded recall")
      print("PASS  inline ifyu → 陈yu → 陈昱, paging, cancellation, local recall")
      for key in "CS2jxql" { press(String(key)) }
      press(" ", 49)
      smokeCheck(edit.string.hasSuffix("CS2架枪"))
      e.leaveClient()
      edit.string = ""
      edit.setSelectedRange(NSRange(location: 0, length: 0))
      for key in "uijm" { press(String(key)) }
      smokeCheck(e.frame.items.dropFirst().first?.text == "事件", "empty document second choice")
      press("2", 19)
      smokeCheck(edit.string.hasSuffix("事件"))
      for key in "nvim" { press(String(key)) }
      press(" ", 49)
      smokeCheck(edit.string.hasSuffix("nvim"))
      edit.string = ""
      e.leaveClient()
      for c in "nihcuij" { press(String(c)) }
      smokeCheck(edit.hasMarkedText() && edit.string == "nihcuij")
      let expectedPrefix = RimeRuntime.scorer == nil ? "你好" : "你好世界"
      smokeCheck(e.frame.items.first?.text.hasPrefix(expectedPrefix) == true)
      press("p")
      press("", 51)
      smokeCheck(
        edit.string == "nihcuij" && e.frame.items.first?.text.hasPrefix(expectedPrefix) == true)
      press("p")
      press("!", 18)
      smokeCheck(edit.string == "你好世界！")
      for c in "wo" { press(String(c)) }
      press(" ", 49)
      for c in "xihr" { press(String(c)) }
      press(" ", 49)
      for c in "jihllmjibj" { press(String(c)) }
      press(".", 47)
      print("typed", edit.string)
      CandidatePanel.checkLayout()
      let suite = "local.flypylab.test." + UUID().uuidString
      guard let defaults = UserDefaults(suiteName: suite) else {
        smokeFailure("test defaults unavailable")
      }
      defer { defaults.removePersistentDomain(forName: suite) }
      HostTheme.set(2, for: "editor", defaults: defaults)
      HostTheme.set(-1, for: "mail", defaults: defaults)
      smokeCheck(HostTheme.style(for: "editor", defaults: defaults) == 2)
      smokeCheck(HostTheme.style(for: "mail", defaults: defaults) == -1)
      smokeCheck(HostTheme.style(for: "other", defaults: defaults) == -1)
      let icon = NSImage(size: NSSize(width: 24, height: 24), flipped: false) { rect in
        NSColor.systemPurple.setFill()
        rect.fill()
        return true
      }
      let purple = HostTheme.tint(icon)
      smokeCheck(purple != nil && HostTheme.tint(nil) == nil)
      guard let lightStyle = NSAppearance(named: .aqua),
        let darkStyle = NSAppearance(named: .darkAqua)
      else { smokeFailure("appearance unavailable") }
      let light = HostTheme.adaptive(
        appearance: darkStyle,
        background: .white, accent: .systemBlue)
      let dark = HostTheme.adaptive(
        appearance: lightStyle,
        background: .black, accent: purple)
      smokeCheck(light.bg != dark.bg && light.selection != dark.selection)
      e.leaveClient()
      for c in "ui" { press(String(c)) }
      edit.list.checkPaging()
      try edit.list.snapshot(to: "results/candidates.png")
      press("=", 24)
      smokeCheck(e.frame.expanded && e.frame.visible.count == 45 && e.frame.page == 1)
      try edit.list.snapshot(to: "results/expanded.png")
      press("=", 24)
      smokeCheck(edit.hasMarkedText() && e.frame.page == 2 && e.frame.marked == "ui")
      let marked = e.frame.items[5].text
      press("6", 22)
      smokeCheck(edit.string.hasSuffix(marked) && !edit.hasMarkedText(), "digit on expanded row")
      for c in "ui" { press(String(c)) }
      press("", 125)
      smokeCheck(e.frame.visible.count == 45)
      let mouseWord = e.frame.visible[38].text
      edit.list.clickCandidate(38)
      smokeCheck(edit.string.hasSuffix(mouseWord) && !edit.hasMarkedText(), "click another row")
      for c in "ui" { press(String(c)) }
      press("=", 24)
      let gridAnchor = edit.firstRect(forCharacterRange: edit.markedRange(), actualRange: nil)
      edit.list.show(e.frame, at: gridAnchor, skin: dark, turn: { _ in }, select: { _ in })
      try edit.list.snapshot(to: "results/expanded-dark.png")
      press("", 53)
      smokeCheck(!e.frame.expanded && edit.hasMarkedText() && e.frame.raw == "ui")
      print("PASS  expanded rows, numeric and mouse selection, collapse without committing")
      smokeCheck(e.frame.items.count == 9)
      let ninth = e.frame.items[8].text
      press("9", 25)
      smokeCheck(edit.string.hasSuffix(ninth))
      e.leaveClient()
      for c in "uijm" { press(String(c)) }
      let anchor = edit.firstRect(forCharacterRange: edit.markedRange(), actualRange: nil)
      edit.list.show(e.frame, at: anchor, skin: dark, turn: { _ in }, select: { _ in })
      try edit.list.snapshot(to: "results/candidates-dark.png")
      press("", 53)
      print("PASS  automatic theme, dynamic width, page buttons and key 9")
      edit.string = "你好世界！我喜欢饥荒联机版。"
      if let view = window.window.contentView,
        let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds)
      {
        view.cacheDisplay(in: view.bounds, to: rep)
        try rep.representation(using: .png, properties: [:])?.write(
          to: URL(fileURLWithPath: "results/trial.png"))
      }
      print(
        "PASS  app bundle, controller lookup, embedded Rime, AppKit marked text, cancel, key events, numeric selection, context"
      )
      return
    }
    if demo {
      app.setActivationPolicy(.regular)
      let preview = TrialWindow()
      preview.present()
      withExtendedLifetime(preview) { app.run() }
      return
    }
    guard let name = bundle.object(forInfoDictionaryKey: "InputMethodConnectionName") as? String,
      let identifier = bundle.bundleIdentifier,
      let server = IMKServer(name: name, bundleIdentifier: identifier)
    else { throw CocoaError(.executableLoad) }
    withExtendedLifetime(server) { app.run() }
  }
}

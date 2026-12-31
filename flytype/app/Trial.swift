import AppKit

@main struct CursorTrial {
  @MainActor static func main() {
    let app = NSApplication.shared
    let window = TrialWindow()
    let edit = window.editor
    guard let engine = edit.input else { smokeFailure("Missing cursor model") }
    if CommandLine.arguments.contains("--smoke") {
      CandidatePanel.checkLayout()
      window.setup()
      window.window.makeFirstResponder(edit)
      func press(_ key: String, _ code: UInt16 = 0, _ modifiers: NSEvent.ModifierFlags = []) {
        guard
          let event = NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: modifiers, timestamp: 0,
            windowNumber: window.window.windowNumber, context: nil, characters: key,
            charactersIgnoringModifiers: key, isARepeat: false, keyCode: code)
        else { smokeFailure("test event") }
        edit.keyDown(with: event)
      }
      #if MIXED
      let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
      let log = FeedbackLog(folder: folder, name: "test")
      defer { try? FileManager.default.removeItem(at: folder) }
      engine.comparisonLog = log
      guard let control = window.window.contentView?.subviews.compactMap({ $0 as? NSSegmentedControl }).first else {
        smokeFailure("model selector")
      }
      func typeMixed(_ raw: String) {
        for c in raw { press(String(c), 0, c.isNumber ? [.option] : []) }
      }
      typeMixed("woysqwen3.5-9b")
      for index in [1,2,0] {
        control.selectedSegment = index
        window.changeModel(control)
        smokeCheck(engine.frame.raw == "woysqwen3.5-9b" && edit.hasMarkedText())
        print("model",engine.currentModel,engine.frame.items[0].text)
      }
      press(" ",49)
      log.enabled = false
      for c in "nihc" { press(String(c)) }
      press(" ",49)
      log.flush()
      let lines = try! Data(contentsOf: log.file).split(separator: 10)
      let decoder = JSONDecoder()
      decoder.dateDecodingStrategy = .iso8601
      let event = try! decoder.decode(CursorEngine.Comparison.self, from: Data(lines[0]))
      smokeCheck(lines.count == 1 && event.candidates.count == 3 && event.switches.count == 4)
      smokeCheck(event.committed == "我用qwen3.5-9b" && event.keys == "woysqwen3.5-9b")
      print("PASS comparison, live switching, local log and pause")
      for model in [1,2,0] {
        control.selectedSegment = model
        window.changeModel(control)
        for n in 1...9 {
          edit.string = ""
          edit.setSelectedRange(NSRange(location: 0, length: 0))
          typeMixed("ui")
          smokeCheck(engine.frame.items.count >= n)
          let expected = engine.frame.items[n-1].text
          press(String(n))
          smokeCheck(!edit.hasMarkedText() && edit.string == expected, "number " + String(n))
        }
      }
      for raw in ["nihc","woysgithub","woysqwen3.5-9b"] {
        edit.string = ""
        edit.setSelectedRange(NSRange(location: 0, length: 0))
        typeMixed(raw)
        let expected = engine.frame.items[0].text
        press("1")
        smokeCheck(!edit.hasMarkedText() && edit.string == expected, raw)
      }
      edit.string = ""
      edit.setSelectedRange(NSRange(location: 0, length: 0))
      typeMixed("ui")
      press("", 48)
      let paged = engine.frame.items[1].text
      press("2")
      smokeCheck(edit.string == paged && !edit.hasMarkedText(), "expanded selection")
      smokeCheck(!engine.handle("1").handled)
      print("PASS 1-9 on all models, expanded page, idle digits and mixed choices")
      for (raw, expected) in [("woysGitHub","我用GitHub"),("woysQwen3.5-9B","我用Qwen3.5-9B"),
                              ("vegeAPI","这个API"),("niGitHubhc","你GitHub好"),("woys16ms","我用16ms"),
                              ("woysqwen3.5-9b","我用qwen3.5-9b"),("16gb","16gb"),
                              ("woysgithub","我用github"),("vegeapi","这个api"),
                              ("nigithubhc","你github好"),("woyspython","我用python"),
                              ("woysmacbook","我用macbook"),("nihc","你好")] {
        edit.string = ""
        edit.setSelectedRange(NSRange(location: 0, length: 0))
        typeMixed(raw)
        smokeCheck(engine.frame.items.first?.text == expected, "first candidate " + raw)
        press("x")
        press("", 51)
        press(" ", 49)
        smokeCheck(edit.string == expected, raw + " -> " + edit.string)
        print("PASS", raw, edit.string)
      }
      edit.string = ""
      edit.setSelectedRange(NSRange(location: 0, length: 0))
      for c in "nihcm" { press(String(c)) }
      smokeCheck(engine.frame.items.first?.text.allSatisfy { $0.isIdeograph } == true, "partial")
      press("", 53)
      #else
      for c in "gi" { press(String(c)) }
      smokeCheck(!engine.frame.items.contains(where: { $0.isSymbol }))
      press("t")
      if NerdSymbols.font != nil {
        smokeCheck(engine.frame.items[1].text == "\u{e702}", "git in second position")
        do { try edit.list.snapshot(to: "results/cursor-icons.png") }
        catch { smokeFailure(error.localizedDescription) }
        press("x")
        smokeCheck(!engine.frame.items.contains(where: { $0.isSymbol }))
        press("", 51)
        press("2")
        smokeCheck(edit.string == "\u{e702}", "git symbol")
        for c in "lua" { press(String(c)) }
        press("2")
        smokeCheck(edit.string.hasSuffix("\u{e620}"), "lua symbol")
        print("PASS  exact Nerd Font matches, backspace and second candidate")
      } else {
        smokeCheck(!engine.frame.items.contains(where: { $0.isSymbol }))
        press("", 53)
        print("PASS  no Nerd Font, standard arrows")
      }
      for (left, want) in [("如", "果"), ("通", "过")] {
        edit.string = "🪶" + left + "右边"
        edit.setSelectedRange(NSRange(location: 3, length: 0))
        press("g")
        smokeCheck(edit.hasMarkedText() && engine.frame.items.first != nil)
        press("o")
        smokeCheck(engine.frame.items.first?.text == want, "context " + left)
        press(" ", 49)
        smokeCheck(edit.string == "🪶" + left + want + "右边")
      }
      edit.string = ""
      edit.setSelectedRange(NSRange(location: 0, length: 0))
      // Space commits the displayed winner. Test the reference phrase separately
      // so a different homophone ranking is distinguishable from a commit bug.
      for c in "nihcuijp" { press(String(c)) }
      guard let first = engine.frame.items.first, first.engineIndex == 8 else {
        smokeFailure("missing whole candidate")
      }
      print("nihcuijp first", first.text)
      press(" ", 49)
      smokeCheck(!edit.hasMarkedText() && edit.string == first.text)
      edit.string = ""
      edit.setSelectedRange(NSRange(location: 0, length: 0))
      for c in "nihcuijp" { press(String(c)) }
      guard let world = engine.frame.items.prefix(3).firstIndex(where: { $0.text == "你好世界" }) else {
        smokeFailure("你好世界 missing from top three")
      }
      press(String(world + 1))
      press(",")
      smokeCheck(edit.string == "你好世界，", edit.string)
      for c in "ifyu" { press(String(c)) }
      guard let i = engine.frame.items.firstIndex(where: { $0.text == "陈" }) else {
        smokeFailure("first character selection")
      }
      press(String(i + 1))
      smokeCheck(edit.hasMarkedText() && edit.string.hasSuffix("陈yu"), edit.string)
      press("=")
      smokeCheck(engine.frame.expanded)
      press("", 53)
      smokeCheck(!engine.frame.expanded)
      press("", 53)
      smokeCheck(edit.string == "你好世界，", edit.string)
      for c in "nViM" { press(String(c)) }
      press("", 36)
      smokeCheck(edit.string == "你好世界，nViM")
      smokeCheck(!engine.handle("tab").handled && !engine.handle("backTab").handled)
      for c in "nViM" { press(String(c)) }
      guard
        let caps = NSEvent.keyEvent(
          with: .flagsChanged, location: .zero, modifierFlags: [.capsLock], timestamp: 0,
          windowNumber: window.window.windowNumber, context: nil, characters: "",
          charactersIgnoringModifiers: "", isARepeat: false, keyCode: 57)
      else { smokeFailure("Caps Lock event") }
      edit.flagsChanged(with: caps)
      edit.flagsChanged(with: caps)
      smokeCheck(
        edit.string == "你好世界，nViMnViM" && !edit.hasMarkedText(),
        "Caps Lock must commit exactly once")
      for c in "ui" { press(String(c)) }
      press("\t", 48)
      smokeCheck(engine.frame.expanded && engine.frame.page == 1)
      press("\t", 48)
      smokeCheck(engine.frame.page == 2)
      press("\t", 48, [.shift])
      smokeCheck(engine.frame.page == 1)
      press("\t", 48, [.shift])
      smokeCheck(!engine.frame.expanded && engine.frame.page == 0)
      press("", 53)
      print("PASS  Caps Lock literal commit, Tab expansion, next row, Shift-Tab, idle pass-through")
      edit.string = ""
      edit.setSelectedRange(NSRange(location: 0, length: 0))
      for c in "dnduvingti" { press(String(c)) }
      press("\t", 48)
      smokeCheck(engine.frame.expanded)
      edit.list.checkVisibleWidths()
      do { try edit.list.snapshot(to: "results/expanded-words.png") }
      catch { smokeFailure(error.localizedDescription) }
      guard let single = engine.frame.visible.firstIndex(where: { $0.engineIndex == 2 }) else {
        smokeFailure("missing single in expanded grid")
      }
      edit.list.clickCandidate(single)
      smokeCheck(engine.frame.raw == "duvingti" && engine.frame.expanded && engine.frame.page == 0)
      edit.list.checkVisibleWidths()
      while !engine.frame.items.contains(where: { $0.engineIndex == 2 }) && engine.frame.hasNext {
        press("\t", 48)
      }
      guard let index = engine.frame.items.firstIndex(where: { $0.engineIndex == 2 }) else {
        smokeFailure("missing second single")
      }
      press(String(index + 1))
      smokeCheck(engine.frame.raw == "vingti" && engine.frame.expanded && engine.frame.active == 0)
      edit.list.checkVisibleWidths()
      do { try edit.list.snapshot(to: "results/expanded-after-picks.png") }
      catch { smokeFailure(error.localizedDescription) }
      press("", 53)
      smokeCheck(!engine.frame.expanded && engine.frame.composing)
      press("", 53)
      smokeCheck(!engine.frame.composing)
      print("PASS  full labels and expanded mouse and number picks")
      edit.string = "我们明天"
      edit.setSelectedRange(NSRange(location: 4, length: 0))
      for c in "zdquba" { press(String(c)) }
      do {
        try edit.list.snapshot(to: "results/cursor-row.png")
        press("=")
        try edit.list.snapshot(to: "results/cursor-expanded.png")
        press("", 53)
        press("", 53)
        if let view = window.window.contentView,
          let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds)
        {
          view.cacheDisplay(in: view.bounds, to: rep)
          try rep.representation(using: .png, properties: [:])?.write(
            to: URL(fileURLWithPath: "results/cursor-trial.png"))
        }
      } catch { smokeFailure(error.localizedDescription) }
      for mode in [0, 1, 2] {
        let fixed = mode == 1
        let paced = mode == 2
        KeyTiming.fixedForTest = fixed
        var timings: [KeyTiming] = []
        var draws: [Double] = []
        if paced { KeyTiming.onDraw = { draws.append($0) } }
        for i in 0..<(paced ? 12 : 40) {
          autoreleasepool {
            let prefix = i % 2 == 0 ? "我们明天" : ""
            edit.string = prefix
            edit.setSelectedRange(NSRange(location: prefix.utf16.count, length: 0))
            for key in "womfmktmzdquba" {
              if paced { RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.05)) }
              let start = DispatchTime.now().uptimeNanoseconds
              press(String(key))
              KeyTiming.sample.total = KeyTiming.ms(start)
              timings.append(KeyTiming.sample)
            }
            press("", 53)
          }
        }
        print(
          "AppKit, 50ms gap", paced, "fixed width", fixed, "keys", timings.count, "p50/p95/p99 ms",
          KeyTiming.summary(timings))
        KeyTiming.onDraw = nil
        if paced && !draws.isEmpty {
          draws.sort()
          print("draw callbacks", draws.count, "p50/p95/p99 ms",
                [50, 95, 99].map { draws[draws.count * $0 / 100] })
        }
        let slow = timings.enumerated().filter { $0.element.total >= 8 }
        if !slow.isEmpty {
          print(
            "slow by position",
            Dictionary(grouping: slow, by: { $0.offset % 14 }).mapValues { $0.count })
          print("slow breakdown", KeyTiming.summary(slow.map { $0.element }))
        }
      }
      print(
        "PASS  AppKit caret, half syllable, commit, punctuation, partial choice, expand, cancel, literal"
      )
      #endif
      return
    }
    app.setActivationPolicy(.regular)
    window.present()
    withExtendedLifetime(window) { app.run() }
    FeedbackLog.live?.flush()
  }
}

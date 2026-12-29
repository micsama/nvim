import Foundation

private struct Reverse: PageRanking {
  func order(keys: String, entries: [Entry]) -> [Int] { entries.map(\.engineIndex).reversed() }
}
@main struct EngineChecks {
  static func main() throws {
    let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
    let path =
      CommandLine.arguments.count > 1
      ? URL(fileURLWithPath: CommandLine.arguments[1])
      : root.appendingPathComponent("build/compiled")
    let testUser = root.appendingPathComponent("build/test-" + UUID().uuidString)
    try RimeRuntime.start(resources: path, userDirectory: testUser)
    let prefs = RimeRuntime.preferences
    let e = FlyEngine()!
    var count = 0
    func check(_ ok: Bool, _ label: String) {
      if !ok {
        print("FAIL", label, e.frame)
        exit(1)
      }
      count += 1
    }
    func type(_ keys: String, _ session: FlyEngine) -> String {
      session.clear()
      var out = ""
      for key in keys { out += session.handle(String(key)).text }
      return out
    }
    let readings = try JSONDecoder().decode(
      [String: String].self,
      from: Data(contentsOf: root.appendingPathComponent("build/readings.json")))
    var unique = Set<Character>()
    var pairs = 0
    var misses = 0
    var pages = 0
    for key in readings.keys.sorted() {
      let expected = Set(readings[key]!)
      unique.formUnion(expected)
      pairs += expected.count
      _ = type(key, e)
      var seen = Set<String>()
      while true {
        pages += 1
        let f = e.frame
        check(
          f.visible.count <= 45 && f.visible.indices.contains(f.rowOffset + f.active)
            && f.visible.dropFirst(f.rowOffset).prefix(9).elementsEqual(f.items),
          "grid active row " + key)
        if f.page > 0 { check(f.expanded && f.marked == key, "expanded preedit " + key) }
        for item in e.frame.items {
          check(seen.insert(item.text).inserted, "duplicate on " + key)
        }
        guard e.frame.hasNext else { break }
        let current = e.frame.page
        _ = e.handle("=")
        check(e.frame.page == current + 1 && e.frame.page < 1000, "page advance " + key)
      }
      let missing = expected.filter { !seen.contains(String($0)) }
      if !missing.isEmpty {
        print("unreachable", key, missing.count, String(missing.prefix(6)))
        misses += missing.count
      }
    }
    print(
      "coverage", unique.count, "characters", readings.count, "codes", pairs,
      "pairs", pages, "pages", misses, "missing")
    check(misses == 0, "single-character coverage")
    e.leaveClient()
    let neural = RimeRuntime.scorer != nil
    // A half syllable at the end must not cause an earlier n/m to consume one key.
    for (input, expected) in [
      ("nihcuijp", ["你", "你", "你好", "你好", "你好", "你好", neural ? "你好世界" : "你好", "你好世界"]),
      ("mktm", ["", "", "明天", "明天"]),
      ("nimf", ["你", "你", "你们", "你们"]),
    ] {
      e.clear()
      for (key, prefix) in zip(input, expected) {
        let effect = e.handle(String(key))
        let first = e.frame.items.first?.text ?? ""
        print("prefix", e.frame.raw, first)
        check(
          effect.text.isEmpty && !first.isEmpty && first.hasPrefix(prefix), "prefix " + e.frame.raw)
        check(
          !["嗯", "唔", "呣", "呒", "嘸"].contains(String(first.prefix(1))), "nasal split " + e.frame.raw
        )
      }
    }
    _ = type("nihcuijp", e)
    _ = e.handle("backspace")
    check(
      e.frame.raw == "nihcuij"
        && e.frame.items.first?.text.hasPrefix(neural ? "你好世界" : "你好") == true,
      "backspace to incomplete jie")
    _ = e.handle("m")
    check(e.frame.items.first?.text == "你好时间", "final key still disambiguates")
    _ = type("nihcuij", e)
    check(e.handle("space").text.hasPrefix(neural ? "你好世界" : "你好"), "accept completion")
    _ = type("woxihrn", e)
    check(e.frame.items.first?.text == "我喜欢你", "trailing n is a partial initial")
    e.leaveClient()
    let fallback = FlyEngine(scorer: nil)!
    _ = type("nihcuij", fallback)
    check(fallback.frame.items.first?.text.hasPrefix("你好") == true, "aligned without ML")
    for cmd in [
      "nvim", "Nvim", "nVim", "neovim", "git", "macos", "macOS", "python", "GitHub", "zzzzzzq",
    ] {
      _ = type(cmd, e)
      check(!e.frame.items.contains(where: { $0.text == "Neovim" }), "no abbreviation expansion")
      check(e.handle("return").text == cmd, "literal return " + cmd)
    }
    for cmd in ["nvim", "Nvim", "macos", "github", "python", "GitHub"] {
      _ = type(cmd, e)
      check(e.handle("space").text == cmd, "literal space " + cmd)
    }
    if let scorer = RimeRuntime.scorer {
      let candidates = ["时间", "世界", "实际", "事件", "实践"]
      let expected: [Float] = [5.80895, 6.77576, 5.60861, 7.43624, 4.34250]
      let values = scorer.scores("你好", candidates) ?? []
      check(
        values.count == 5 && zip(values, expected).allSatisfy { abs($0 - $1) < 0.001 },
        "encoder vs NumPy")
      check(
        scorer.best("现在的", candidates) == 0 && scorer.best("你好", candidates) == 1,
        "same keys, different context")
      for (prior, word, expected) in [("ru", "如", "果"), ("ts", "通", "过")] {
        e.leaveClient()
        _ = type(prior, e)
        let previous = e.select(e.frame.items.firstIndex(where: { $0.text == word })!).text
        _ = type("go", e)
        print("neural", previous, e.frame.items.map(\.text))
        check(e.handle("space").text == expected, "contextual go after " + previous)
      }
    }
    e.leaveClient()
    let cases = [
      "ah": "昂", "en": "嗯", "eg": "鞥", "nihc": "你好", "uurufa": "输入法", "vsgo": "中国",
      "nihcuijp": "你好世界",
      "woxihrni": "我喜欢你", "macOS": "macOS", "ui": "是", "vsgorf": "中国人", "xnheulpb": "小鹤双拼",
      "jihllmjibj": "饥荒联机版",
      "ujgldj": "闪光弹", "nvim": "nvim", "mgyjrjln": "梦魇燃料", "jmjx": "建家", "iaJM": "插件",
      "moyu": "摸鱼", "hjmagslc": "汗马功劳", "uzvuddtu": "守株待兔",
      "yijmuldn": "一箭双雕", "kevzqqjm": "刻舟求剑", "didi": "弟弟",
      "hzhz": "吼吼", "kybh": "捆绑",
    ]
    for (keys, text) in cases.sorted(by: { $0.key < $1.key }) {
      e.leaveClient()
      let prefix = type(keys, e)
      let result = prefix + e.handle("space").text
      print(keys, result)
      check(result == text, keys + " expected " + text)
      check(!e.frame.composing, "empty after commit")
    }
    e.leaveClient()
    _ = type("jxql", e)
    check(
      e.frame.items.first?.text == "加强" && e.frame.items.contains(where: { $0.text == "架枪" }),
      "guard common Chinese")
    check(type("cs2", e) == "cs2", "CS2")
    _ = type("jxql", e)
    check(e.handle("space").text == "架枪", "CS context")
    e.leaveClient()
    _ = type("jxql", e)
    check(e.frame.items.first?.text == "加强", "reset on change of client")
    _ = type("jihl", e)
    check(e.handle("space").text == "饥荒", "game topic")
    _ = type("vurf", e)
    check(e.handle("space").text == "猪人", "game-specific homophone")
    _ = type("Neovim", e)
    check(e.handle("space").text == "Neovim", "development topic")
    _ = type("yibu", e)
    check(e.handle("space").text == "异步", "development-specific homophone")
    check(type("ak47", e) == "ak47", "multi-digit term")
    _ = type("abcXYZ", e)
    check(e.handle("return").text == "abcXYZ", "preserve case")
    _ = type("nihc", e)
    check(e.handle(",").text == "你好，", "punctuation")
    _ = type("nihcd", e)
    _ = e.handle("backspace")
    check(e.frame.raw == "nihc", "delete")
    _ = e.handle("escape")
    check(!e.handle(" ").handled && e.frame.items.isEmpty, "escape and space")
    e.leaveClient()
    _ = type("ui", e)
    check(e.frame.items.contains(where: { $0.text == "ui" }), "ambiguous UI")
    let pageOne = e.frame.items
    check(pageOne.count == 9, "nine options")
    _ = e.handle("=")
    check(e.frame.page == 1, "next page")
    let grid = e.frame.visible
    check(
      grid.count == 45 && grid.prefix(9).elementsEqual(pageOne), "first row preserved on expansion")
    _ = e.handle("right")
    _ = e.handle("down")
    check(e.frame.page == 2 && e.frame.active == 1 && e.frame.grid == grid, "move down by column")
    _ = e.handle("up")
    _ = e.handle("pageDown")
    check(e.frame.page == 6 && e.frame.firstRow == 5, "jump down a full grid")
    _ = e.handle("pageUp")
    check(e.frame.page == 1 && e.frame.grid == grid, "restore grid")
    _ = e.handle("escape")
    check(!e.frame.expanded && e.frame.items == pageOne && e.frame.marked == "ui", "collapse only")
    _ = e.handle("=")
    let pageTwo = e.frame.items
    print("ui pages", pageOne.map(\.text), pageTwo.map(\.text))
    check(pageTwo.first?.engineIndex == 8 && pageTwo.last?.engineIndex == 16, "overlay overflow")
    _ = e.handle("=")
    check(e.frame.items.first?.engineIndex == 17, "third page")
    _ = e.handle("-")
    check(e.frame.items == pageTwo, "back to page 2")
    check(e.handle("9").text == pageTwo[8].text, "absolute selection")
    e.leaveClient()
    _ = type("ui", e)
    _ = e.handle("=")
    _ = e.handle("-")
    check(
      e.frame.page == 0 && e.frame.items[0] == pageOne[0]
        && e.frame.items[1].text == pageTwo[8].text, "previous page with soft single recall")
    let clicked = FlyEngine(preferences: Preferences(terms: prefs.terms))!
    _ = type("ui", clicked)
    _ = clicked.handle("=")
    check(
      clicked.selectVisible(37).text == grid[37].text && !clicked.frame.composing,
      "click outside active row")
    _ = type("ui", clicked)
    _ = clicked.handle("=")
    _ = clicked.handle("j")
    check(!clicked.frame.expanded && clicked.frame.marked == "uij", "new typing closes grid")
    _ = clicked.handle("=")
    _ = clicked.handle("backspace")
    check(!clicked.frame.expanded && clicked.frame.raw == "ui", "backspace closes grid")
    let other = FlyEngine()!
    _ = type("nihc", other)
    check(e.frame.raw == "ui" && other.frame.raw == "nihc", "independent sessions")
    let reversed = FlyEngine(ranker: Reverse())!
    _ = type("ni", reversed)
    let top = reversed.frame.items.first!
    check(
      top.engineIndex == 8 && reversed.handle("space").text == top.text,
      "model reorder retains Rime IDs")
    _ = type("nihcuijp", e)
    let first = e.frame.items.firstIndex(where: { $0.text == "你好" })!
    let piece = e.select(first)
    print("partial", piece.text, e.frame.marked, e.frame.items.map(\.text))
    check(e.frame.composing, "partial still composing")
    check(piece.text + e.handle("space").text == "你好世界", "partial then commit")
    e.leaveClient()
    _ = type("uijm", e)
    let chosen = e.frame.items[1].text
    print("preference", e.frame.items.map(\.text), chosen)
    check(chosen.count == 2 && e.handle("2").text == chosen, "explicit selection")
    _ = type("uijm", other)
    check(other.frame.items[0].text == chosen, "new first choice")
    // Compose a new expression piece by piece. No dictionary or explicit alias.
    e.leaveClient()
    _ = type("hajitu", e)
    var composed = ""
    for piece in ["哈", "基", "兔"] {
      for _ in 0..<12 {
        if e.frame.items.contains(where: { $0.text == piece }) || !e.frame.hasNext { break }
        _ = e.handle("=")
      }
      guard let i = e.frame.items.firstIndex(where: { $0.text == piece }) else {
        check(false, "missing " + piece)
        return
      }
      composed += e.select(i).text
    }
    check(composed == "哈基兔", "new phrase assembled")
    e.leaveClient()
    _ = type("hajitu", e)
    print("learned", e.frame.items.map(\.text))
    check(e.handle("space").text == composed, "new phrase recall")
    // Verify an extension character can be selected halfway through a name
    // on a later page and the original keys still identify the finished word.
    e.leaveClient()
    _ = type("diyu", e)
    for part in ["𬱖", "昱"] {
      while !e.frame.items.contains(where: { $0.text == part }) && e.frame.hasNext {
        _ = e.handle("=")
      }
      guard let i = e.frame.items.firstIndex(where: { $0.text == part }) else {
        check(false, "missing deep choice " + part)
        return
      }
      print("name selection", part, "page", e.frame.page + 1)
      let effect = e.select(i)
      if part == "𬱖" {
        check(effect.text.isEmpty && e.frame.marked == "𬱖yu", "non-BMP preedit")
      } else {
        check(effect.text == "𬱖昱" && !e.frame.composing, "non-BMP commit")
      }
    }
    check(prefs.preferred("diyu") == "𬱖昱", "extension choice recall")
    prefs.flush()
    let file = testUser.appendingPathComponent("choices.json")
    let reopened = Preferences(terms: prefs.terms, file: file)
    check(reopened.preferred("uijm") == chosen, "disk reload")
    check(reopened.preferred("hajitu") == "哈基兔", "new phrase reload")
    reopened.enabled = false
    check(reopened.preferred("uijm") == nil, "pause")
    reopened.learn("niha", "你好")
    reopened.enabled = true
    check(reopened.preferred("niha") == nil, "no learning while paused")
    reopened.learn("unknown", "something-private")
    check(reopened.preferred("unknown") == nil, "literal excluded")
    try reopened.forget()
    check(!FileManager.default.fileExists(atPath: file.path), "delete")
    let clean = FlyEngine(preferences: Preferences(terms: prefs.terms))!
    let fresh = Preferences(terms: prefs.terms)
    let flow = FlyEngine(preferences: fresh)!
    _ = type("nihc", flow)
    check(flow.handle("space").text == "你好" && flow.handle(",").text == "，", "comma after commit")
    check(!flow.handle(" ").handled && flow.left == "你好， ", "pass space without losing context")
    check(!flow.handle("backspace").handled && flow.left == "你好，", "undo one space")
    check(!flow.handle("backspace").handled && flow.left == "你好", "undo one punctuation")
    _ = flow.handle("left")
    check(flow.left.isEmpty && !flow.handle(",").handled, "cursor move invalidates inferred text")
    _ = type("nvim", flow)
    check(flow.handle(".").text == "nvim.", "identifier keeps ASCII punctuation")
    _ = type("GitHub", flow)
    check(
      flow.handle("return").text == "GitHub" && !flow.handle(",").handled, "ASCII after literal")
    flow.leaveClient()
    _ = type("yu", flow)
    let ordinary = flow.frame.items[0].text
    while !flow.frame.items.contains(where: { $0.text == "昱" }) && flow.frame.hasNext {
      _ = flow.handle("=")
    }
    check(
      flow.select(flow.frame.items.firstIndex(where: { $0.text == "昱" })!).text == "昱",
      "select rare single")
    flow.leaveClient()
    _ = type("yu", flow)
    check(
      flow.frame.items[0].text == ordinary && flow.frame.items[1].text == "昱", "soft single recall")
    fresh.learn("ifyu", "陈昱")
    check(
      fresh.leads("ifyu") && !fresh.leads("ifyu", now: Date().addingTimeInterval(90000)),
      "one-day lead")
    fresh.learn("ifyu", "陈昱")
    check(fresh.leads("ifyu", now: Date().addingTimeInterval(90000)), "repeat extends lead")
    for (raw, target) in [("ifyujbtm", "陈昱今天"), ("woheifyu", "我和陈昱"), ("woheifyuiifj", "我和陈昱吃饭")] {
      flow.leaveClient()
      _ = type(raw, flow)
      print("embedded", raw, flow.frame.items.map(\.text))
      check(flow.frame.items.contains(where: { $0.text == target }), "embedded " + target)
    }
    fresh.enabled = false
    check(
      fresh.embedded("woheifyu", in: "我和陈与", readings: RimeRuntime.readings) == nil,
      "pause embedded")
    fresh.enabled = true
    fresh.learn("ifyu", "错误")
    check(
      fresh.embedded("woheifyu", in: "我和陈与", readings: RimeRuntime.readings) == nil,
      "reject invalid alignment")
    if let sentence = RimeRuntime.sentence {
      let probe = FlyEngine(
        preferences: Preferences(terms: prefs.terms), sentence: nil, scorer: nil)!
      var costs = [Double]()
      for _ in 0..<40 {
        _ = type("womfmktmzdqub", clean)
        Thread.sleep(forTimeInterval: 0.075)
        let start = DispatchTime.now().uptimeNanoseconds
        _ = clean.handle("a")
        costs.append(Double(DispatchTime.now().uptimeNanoseconds - start) / 1e6)
      }
      _ = type("womfmktmzdquba", probe)
      let seed = probe.frame.items.first?.text ?? ""
      check(
        clean.frame.items.first?.text == "我们明天再去吧"
          && clean.frame.items.contains(where: { $0.text == seed }),
        "whole sentence and preserved original")
      check(sentence.candidates("womfmktmzdqub", seed: seed) == nil, "incomplete final key")
      check(clean.handle("2").text == seed, "original Rime ID after sentence insertion")
      costs.sort()
      print("Paced complete sentence final key 75ms gap P50 P95 ms", costs[20], costs[38])
    }
    var timings: [Double] = []
    for _ in 0..<25 {
      for keys in cases.keys.sorted() {
        clean.clear()
        for c in keys {
          let key = String(c)
          let start = DispatchTime.now().uptimeNanoseconds
          _ = clean.handle(key)
          timings.append(Double(DispatchTime.now().uptimeNanoseconds - start) / 1e6)
        }
      }
    }
    timings.sort()
    if neural {
      var measured = [Double]()
      for _ in 0..<80 {
        _ = type("nihcui", clean)
        Thread.sleep(forTimeInterval: 0.075)
        let start = DispatchTime.now().uptimeNanoseconds
        _ = clean.handle("j")
        measured.append(Double(DispatchTime.now().uptimeNanoseconds - start) / 1e6)
        check(clean.frame.items.first?.text == "你好世界", "paced completion")
      }
      measured.sort()
      print(
        "Paced 7th key, 75 ms gap, engine only, P50 P95 P99 ms",
        [50, 95, 99].map { measured[measured.count * $0 / 100] })
    }
    print(
      "PASS", count, "checks. Engine only", timings.count, "key updates. P50, P95, P99 ms",
      [50, 95, 99].map { timings[timings.count * $0 / 100] })
  }
}

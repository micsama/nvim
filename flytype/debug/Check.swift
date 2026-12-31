import Foundation

@main struct CursorChecks {
  static func main() throws {
    let root = URL(fileURLWithPath: CommandLine.arguments[1])
    #if SEARCH_TRACE
    if CommandLine.arguments.contains("--paths") {
      struct Trace: Encodable {
        let branches: [String: String]
        let finals: [String]
      }
      let model = try CursorModel(at: root)
      model.branches = [:]
      while let line = readLine() {
        let fields = line.components(separatedBy: "\t")
        guard fields.count == 2 else { smokeFailure("expected context and keys") }
        let result = model.decode(fields[1], left: fields[0])
        let trace = Trace(branches: model.branches!, finals: result.sentences.map(\.text))
        print(String(decoding: try JSONEncoder().encode(trace), as: UTF8.self))
      }
      return
    }
    #endif
    if CommandLine.arguments.contains("--identifier-hits") {
      let model = try CursorModel(at: root)
      while let raw = readLine() {
        print(model.identifierHint(Array(raw.lowercased().utf8))?.offset ?? -1)
      }
      return
    }
    if CommandLine.arguments.contains("--memory") {
      // Isolated replay. The live lexicon and feedback log are never opened.
      let model = try CursorModel(at: root)
      guard model.checkpoint.hasPrefix("transduce-phrases") else { smokeFailure("need phrase weights") }
      let store = PersonalLexicon(folder: nil)
      while let line = readLine() {
        let fields = line.components(separatedBy: "\t")
        guard fields.count == 4 else { smokeFailure("expected term keys, term, context, input") }
        let (code, word, left, raw) = (fields[0],fields[1],fields[2],fields[3])
        func replay() -> [String] {
          model.decode(raw, left: left, personal: store.bonuses(raw), store: store).sentences.map(\.text)
        }
        let base = replay()
        guard let change = store.learn(word, keys: code) else { smokeFailure("illegal term") }
        let once = replay()
        store.undo(change)
        smokeCheck(replay() == base, "undo retained personal evidence")
        for _ in 0..<8 { store.learn(word, keys: code) }
        let repeated = replay()
        store.enabled = false
        smokeCheck(replay() == base, "disabled store changed candidates")
        store.enabled = true
        store.forget(word, keys: code)
        smokeCheck(replay() == base, "forgotten word changed candidates")
        let rows = ["base": base, "once": once, "repeated": repeated]
        print(String(decoding: try JSONEncoder().encode(rows), as: UTF8.self))
      }
      return
    }
    let scores = CommandLine.arguments.contains("--scores")
    let edits = CommandLine.arguments.contains("--edits")
    if scores || edits || CommandLine.arguments.contains("--decode") {
      // Batch evaluation of complete key strings, skipping per-keystroke UI work.
      let model = try CursorModel(at: root)
      let encoder = JSONEncoder()
      while let line = readLine() {
        let fields = line.components(separatedBy: "\t")
        guard fields.count == 2 else { smokeFailure("expected context and keys") }
        if edits {
          let alt = model.suggestedEdit(fields[1], left: fields[0])
          let pair = alt.map { [$0.correctedKeys!, $0.text] } ?? []
          print(String(decoding: try encoder.encode(pair), as: UTF8.self))
          continue
        }
        let result = model.decode(fields[1], left: fields[0])
        let candidates = result.sentences.isEmpty ? result.first : result.sentences
        if scores {
          var scored = candidates
          let prefixes = result.leading.filter { $0.score?.boundary != nil }
          scored.insert(contentsOf: prefixes, at: min(1, scored.count))
          let values = scored.compactMap { item in
            item.score.map { FeedbackLog.ScoredChoice(text: item.text, score: $0) }
          }
          print(String(decoding: try encoder.encode(values), as: UTF8.self))
        } else {
          print(String(decoding: try encoder.encode(candidates.prefix(3).map(\.text)), as: UTF8.self))
        }
      }
      return
    }
    guard let engine = CursorEngine(root: root) else { smokeFailure("model load") }
    if CommandLine.arguments.contains("--predict") {
      // Local replay uses the same first row as the IME, without a feedback writer.
      while let line = readLine() {
        let fields = line.components(separatedBy: "\t")
        guard fields.count == 2 else { smokeFailure("expected context and keys") }
        engine.clear()
        engine.setCaretPrefix(fields[0])
        for c in fields[1] { _ = engine.handle(String(c)) }
        let words = engine.frame.items.prefix(3).map(\.text)
        print(String(decoding: try JSONEncoder().encode(words), as: UTF8.self))
      }
      return
    }
    var readings = try JSONDecoder().decode(
      [String: String].self, from: Data(contentsOf: root.appendingPathComponent("readings.json")))
    for (alias, code) in Xiaohe.aliases {
      guard let expected = readings[code] else { smokeFailure("missing zero initial " + code) }
      readings[alias] = expected
    }
    var pairs = 0
    for (key, chars) in readings {
      engine.clear()
      for c in key { _ = engine.handle(String(c)) }
      var actual = Set<String>()
      while true {
        for entry in engine.frame.items where entry.text != key { actual.insert(entry.text) }
        if !engine.frame.hasNext { break }
        _ = engine.handle("=")
      }
      smokeCheck(actual.isSuperset(of: Set(chars.map(String.init))), "missing character " + key)
      smokeCheck(engine.handle("return").text == key, "literal keys changed")
      pairs += chars.count
    }
    print("PASS  codes", readings.count, "pairs", pairs)
    let memory = PersonalLexicon(folder: nil)
    memory.learn("解耦", keys: "jpoz")
    smokeCheck(memory.bonuses("jpou")["解耦"] != nil && memory.bonuses("jpo")["解耦"] != nil)
    _ = memory.learnWord("oz")
    smokeCheck(memory.word("oz") == "oz" && memory.word("ou") == nil)
    print("PASS  zero initials, literal keys and shared personal terms")
    if !CommandLine.arguments.contains("--parity") {
      checkFixedContext(engine)
      checkOrder(engine)
      checkRows(engine)
      try checkFeedback(root)
      try checkPersonal(root)
    }
    // Report coverage without making known ranking failures a build failure.
    for (keys, expected, context) in [
      ("xrrj", "渲染", "候选窗"), ("hcui", "耗时", "渲染"), ("yzhx", "优化", "模型"),
    ] {
      for left in ["", context] {
        engine.clear()
        engine.setCaretPrefix(left)
        for c in keys { _ = engine.handle(String(c)) }
        let first = engine.frame.items.first?.text ?? "-"
        var rank = 0
        while true {
          let row = engine.frame
          if let index = row.items.firstIndex(where: { $0.text == expected }) {
            rank = row.rowStart + index + 1
            break
          }
          if !row.hasNext { break }
          _ = engine.handle("=")
        }
        print("case", left + "|" + keys, "first", first, expected, rank > 0 ? String(rank) : "missing")
      }
    }
    var times: [Double] = []
    var parity = 0
    var total = 0
    var hits: [String: Int] = [:]
    var top3: [String: Int] = [:]
    var visible3: [String: Int] = [:]
    while let line = readLine() {
      let v = line.components(separatedBy: "\t")
      guard v.count == 5 else { smokeFailure("replay input") }
      engine.clear()
      engine.setCaretPrefix(v[1])
      for c in v[2] {
        let start = DispatchTime.now().uptimeNanoseconds
        _ = engine.handle(String(c))
        times.append(Double(DispatchTime.now().uptimeNanoseconds - start) * 1e-6)
      }
      let word = engine.frame.items.first?.text ?? ""
      if word == v[3] { parity += 1 }
      if engine.frame.items.prefix(3).contains(where: { $0.text == v[4] }) {
        visible3[v[0], default: 0] += 1
      }
      if engine.frame.items.count < 3 && engine.frame.hasNext { _ = engine.handle("tab") }
      if engine.frame.visible.prefix(3).contains(where: { $0.text == v[4] }) {
        top3[v[0], default: 0] += 1
      }
      if word == v[4] { hits[v[0], default: 0] += 1 }
      total += 1
    }
    if total == 0 { return }
    times.sort()
    print("Top3 correct", top3, "first row", visible3)
    print("Top1 agreement", parity, "/", total, "correct", hits)
    print(
      "Engine only, continuous replay, keys", times.count, "p50 p95 p99 ms",
      [50, 95, 99].map { times[times.count * $0 / 100] })
    smokeCheck(parity == total, "first candidate differs from reference")
  }

  static func checkOrder(_ e: CursorEngine) {
    // Only long alternatives that overflow the first row move behind single characters.
    let long = String(repeating: "今天", count: 9)
    let first = Entry(text: long, engineIndex: 36)
    let next = Entry(text: "今添" + String(long.dropFirst(2)), engineIndex: 36)
    let prefix = Entry(text: "今天", engineIndex: 4)
    let singles = ["今", "进", "近", "金"].map { Entry(text: $0, engineIndex: 2) }
    let original = [first, next, prefix] + singles
    let adjusted = CursorEngine.fitLeading(original, keyCount: 36)
    smokeCheck(adjusted == [first, prefix] + singles.prefix(3) + [next, singles[3]])
    // Short alternatives keep their existing order.
    for (left, keys) in [("", "uixn"), ("", "nihcma"), ("今天", "wom"), ("这种东西", "djfjuejidcle")] {
      e.clear()
      e.setCaretPrefix(left)
      for key in keys { _ = e.handle(String(key)) }
      var row = e.frame.items
      print("row", keys, row.map(\.text))
      while e.frame.hasNext {
        _ = e.handle("=")
        row += e.frame.items
      }
      let sizes = row.map(\.text.count)
      smokeCheck(sizes == sizes.sorted(by: >) && sizes.filter { $0 > 1 }.count <= 3)
      smokeCheck(!row.contains { $0.text == keys }, "typed letters take a candidate slot")
    }
    e.clear()
    for key in "uixn" { _ = e.handle(String(key)) }
    smokeCheck(e.handle("return").text == "uixn")
    print("PASS  longest first, no letters, Return commits the letters")
  }

  static func checkRows(_ e: CursorEngine) {
    e.clear()
    for key in "dnduvingti" { _ = e.handle(String(key)) }
    let first = e.frame.items
    _ = e.handle("tab")
    smokeCheck(e.frame.expanded && e.frame.rowStart == first.count)
    let next = e.frame.items[0]
    _ = e.handle("left")
    smokeCheck(e.frame.items == first && e.frame.active == first.count - 1)
    _ = e.handle("right")
    smokeCheck(e.frame.items[e.frame.active] == next)
    _ = e.handle("pageDown")
    smokeCheck(e.frame.firstRow > 0 && e.frame.visible[e.frame.rowOffset] == e.frame.items[0])
    _ = e.handle("pageUp")
    smokeCheck(e.frame.items[0] == next)
    e.clear()
    print("PASS  expansion, horizontal navigation and paging across variable rows")
  }

  static func checkFixedContext(_ e: CursorEngine) {
    func compose(_ left: String, _ keys: String, _ picks: String) -> [Entry] {
      e.clear()
      e.setCaretPrefix(left)
      for key in keys { _ = e.handle(String(key)) }
      for ch in picks {
        while !e.frame.items.contains(where: { $0.text == String(ch) }) && e.frame.hasNext {
          _ = e.handle("=")
        }
        guard let i = e.frame.items.firstIndex(where: { $0.text == String(ch) }) else {
          smokeFailure("missing partial pick " + String(ch))
        }
        _ = e.select(i)
      }
      smokeCheck(e.frame.marked == picks + "wom" && !e.frame.items.isEmpty)
      return e.frame.items
    }
    let expected = compose("今天", "wom", "")
    for separator in [" ", "，", "。", "  "] {
      smokeCheck(compose("前一句" + separator + "今天", "wom", "") == expected)
      smokeCheck(compose("前一句" + separator, "wom", "") == compose("", "wom", ""))
    }
    smokeCheck(compose("", "jbtmwom", "今天") == expected)
    smokeCheck(compose("今", "tmwom", "天") == expected)
    e.clear()
    print("PASS  caret, selected and mixed prefixes give the same candidates")
  }
  static func checkWords(_ e: CursorEngine, _ store: PersonalLexicon, folder: URL,
                         type: (String, String) -> Void) throws {
    func row(_ keys: String, left: String = "") -> [String] {
      type(keys, left)
      return e.frame.items.map(\.text)
    }
    func enter(_ keys: String) {
      type(keys, "")
      smokeCheck(e.handle("return").text == keys, "Return changed the letters")
    }
    // Letters that cannot be read as Chinese: the word takes their place.
    smokeCheck(row("github").first == "github")
    smokeCheck(!CursorEngine.proseHost("com.mitchellh.ghostty") && !CursorEngine.proseHost("com.neovide.neovide"))
    smokeCheck(row("macbookpro", left: "我用").first == "MacBook Pro")
    smokeCheck(e.handle("return").text == "macbookpro")
    smokeCheck(row("macbookpro", left: "我用").first == "macbookpro")
    store.forget("macbookpro", keys: "macbookpro")
    enter("GitHub")
    smokeCheck(row("gitHub", left: "我用").first == "gitHub")
    smokeCheck(row("github").first == "GitHub" && row("github").filter { $0.lowercased() == "github" }.count == 1)
    smokeCheck(e.handle("space").text == "GitHub")
    // Letters that also read as Chinese: every Chinese candidate keeps its order.
    for keys in ["code", "vue", "me"] {
      let before = row(keys)
      enter(keys)
      let after = row(keys)
      print("word", keys, after.prefix(5))
      // Learning preserves the model's winner, including an existing English first choice.
      let slot = before.first == keys ? 0 : 1
      smokeCheck(after.first == before.first && after.indices.contains(slot) && after[slot] == keys,
                 "learning changed the winner or displaced the literal")
      smokeCheck(after.filter { $0 == keys }.count == 1)
      smokeCheck(before.filter { $0 != keys }.starts(with: after.filter { $0 != keys }))
      smokeCheck(store.bonuses(keys).isEmpty, "word reached the decoder")
      smokeCheck(e.select(slot).text == keys)
      type("", "")
    }
    // After a chosen part, only the remaining letters are the word.
    type("wogithub", "")
    guard let us = e.frame.items.firstIndex(where: { $0.text == "我" }) else {
      smokeFailure("no character before a word")
    }
    smokeCheck(e.select(us).text.isEmpty && e.frame.items[0].text == "GitHub")
    smokeCheck(e.handle("space").text == "我GitHub")
    // Immediate Backspace withdraws it. Other endings teach nothing.
    enter("docker")
    _ = e.handle("backspace")
    smokeCheck(store.word("docker") == nil)
    type("docker", "")
    _ = e.handle("commit")
    enter("x")
    smokeCheck(store.word("docker") == nil && store.word("x") == nil)
    store.enabled = false
    enter("docker")
    smokeCheck(store.word("github") == nil)
    store.enabled = true
    smokeCheck(store.word("docker") == nil && store.word("github") == "GitHub")
    store.flush()
    smokeCheck(PersonalLexicon(folder: folder).word("github") == "GitHub")
    for word in ["GitHub", "code", "vue", "me"] { store.forget(word, keys: word.lowercased()) }
    smokeCheck(store.latest == nil)
    print("PASS  Return teaches words, Chinese order, partial choice, undo, focus change and pause")
  }

  static func checkPersonal(_ root: URL) throws {
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    let log = FeedbackLog(folder: dir, name: "fixture")
    let store = PersonalLexicon(folder: dir)
    defer {
      log.flush()
      store.flush()
      try? FileManager.default.removeItem(at: dir)
    }
    guard let e = CursorEngine(root: root, log: log, personal: store) else { smokeFailure("fixture") }
    func type(_ keys: String, left: String = "") {
      e.clear()
      e.setCaretPrefix(left)
      for c in keys { _ = e.handle(String(c)) }
    }
    @discardableResult func pick(_ word: String) -> String {
      while !e.frame.items.contains(where: { $0.text == word }) && e.frame.hasNext {
        _ = e.handle("=")
      }
      guard let index = e.frame.items.firstIndex(where: { $0.text == word }) else {
        smokeFailure("could not find " + word)
      }
      return e.select(index).text
    }
    type("nihc")
    _ = e.handle("space")
    type("nihc")
    _ = e.handle(",")
    type("nihc")
    smokeCheck(e.handle("commit").text == "nihc")
    type("ifyuts")
    pick("陈")
    _ = e.handle("backspace")
    _ = e.handle("escape")
    smokeCheck(store.latest == nil, "learned from default, literal or cancelled input")

    try checkWords(e, store, folder: dir, type: type)

    // Prefix selection must replay the same suffix as a new composition.
    type("nihcuijp")
    let original = e.frame.items
    guard let prefix = original.firstIndex(where: { $0.text == "你好" && $0.engineIndex == 4 })
    else { smokeFailure("missing shared prefix") }
    smokeCheck(original[prefix].score?.boundary != nil)
    smokeCheck(e.select(prefix).text.isEmpty && e.frame.raw == "uijp")
    let rest = e.frame.items
    _ = e.handle("backspace")
    smokeCheck(e.frame.raw == "nihcuijp" && e.frame.items.count == original.count)
    // Cached and freshly batched Accelerate projections can differ by a few ULPs.
    for (a, b) in zip(e.frame.items, original) {
      smokeCheck(a.text == b.text && a.engineIndex == b.engineIndex &&
                 a.isSymbol == b.isSymbol && a.isWord == b.isWord)
      smokeCheck((a.score == nil) == (b.score == nil))
      if let x = a.score, let y = b.score {
        smokeCheck(abs(x.final-y.final) < 0.0001 && abs(x.base-y.base) < 0.0001)
        smokeCheck(x.personal == y.personal && x.personalOnly == y.personalOnly)
        smokeCheck((x.boundary == nil) == (y.boundary == nil))
        if let s = x.boundary, let t = y.boundary {
          smokeCheck(abs(s.mass-t.mass) < 0.0001)
          if let full = s.full {
            smokeCheck(s.mass >= full && abs(full-(t.full ?? -1)) < 0.0001)
          } else {
            smokeCheck(abs((s.next ?? -1)-(t.next ?? -2)) < 0.0001)
          }
        }
      }
    }
    type("uijp", left: "你好")
    smokeCheck(e.frame.items.map(\.text) == rest.map(\.text), "context changes suffix text")
    smokeCheck(e.frame.items.map(\.engineIndex) == rest.map(\.engineIndex), "context changes key span")
    for (a, b) in zip(e.frame.items, rest) {
      // Accelerate can round a dot product differently across beam batch sizes.
      smokeCheck(abs((a.score?.final ?? 0) - (b.score?.final ?? 0)) < 0.0001, "cached path score")
    }
    type("nihcuijp")
    _ = e.selectVisible(prefix)
    smokeCheck(e.handle("space").text == "你好" + rest[0].text)
    smokeCheck(store.bonuses("nihcuijp").isEmpty)
    _ = e.handle("backspace")
    smokeCheck(store.latest == nil)

    for (keys, word) in [("ifyuts", "陈雨桐"), ("jikyjnpo", "饥困交迫"), ("wwfftspw", "微分同胚")] {
      type(keys)
      var committed = ""
      for ch in word { committed = pick(String(ch)) }
      smokeCheck(committed == word)
      smokeCheck(store.bonuses(keys)[word] != nil && store.bonuses(String(keys.dropLast()))[word] != nil)
      type(keys)
      let row = e.frame.items.map(\.text)
      print("personal", keys, row.prefix(5))
      smokeCheck(row.filter { $0 == word }.count == 1, "learned word missing or duplicated")
    }
    type("woysgithubkdfa")
    smokeCheck(e.handle("space").text == "我用GitHub开发", "mixed output")
    type("cuda")
    smokeCheck(e.frame.items.prefix(2).map(\.text) == ["粗大", "cuda"])
    type("cuda", left: "PyTorch启用")
    smokeCheck(e.handle("space").text == "CUDA")
    type("cuda", left: "这根管子很")
    smokeCheck(e.handle("space").text == "粗大")
    smokeCheck(store.word("cuda") == nil, "default must not teach Latin spellings")
    // Far beyond the 24 syllables seen in training.
    let long = String(repeating: "jbtmtmqihfhc", count: 10)
    type(long)
    smokeCheck(e.frame.items[0].text == String(repeating: "今天天气很好", count: 10), "long input")
    smokeCheck(e.frame.items[0].engineIndex == long.count && e.handle("escape").text.isEmpty)
    store.enabled = false
    type("ifyuts")
    pick("陈")
    pick("雨")
    pick("桐")
    smokeCheck(store.bonuses("ifyuts").isEmpty)
    store.enabled = true
    let before = store.bonuses("ifyuts")["陈雨桐"]!
    smokeCheck(abs(before - 2.1) < 0.001)
    store.flush()
    let saved = PersonalLexicon(folder: dir)
    smokeCheck(saved.bonuses("ifyuts")["陈雨桐"] != nil && !saved.failed)
    smokeCheck(saved.bonuses("ifyuts", at: Date().addingTimeInterval(86400 * 90))["陈雨桐"]! < before)
    let attrs = try FileManager.default.attributesOfItem(atPath: dir.appendingPathComponent("terms.json").path)
    smokeCheck((attrs[.posixPermissions] as? NSNumber)?.intValue == 0o600)
    log.flush()
    let decoder = JSONDecoder()
    decoder.dateDecodingStrategy = .iso8601
    let events = try Data(contentsOf: log.file).split(separator: 10).map {
      try decoder.decode(FeedbackLog.Event.self, from: Data($0))
    }
    smokeCheck(events.contains { $0.signal == "segmented" && $0.picks?.count == 4 })
    smokeCheck(events.first?.signal == "default" && events.first?.picks?.first?.scores?.first?.score.raw != nil)
    smokeCheck(events.contains { $0.signal == "prefix" && $0.picks?.first?.selectedScore?.boundary != nil })
    log.enabled = false
    type("uixn")
    _ = e.handle("right")
    smokeCheck(e.frame.items[e.frame.active].text.count == 2, "needs a second whole word")
    _ = e.handle("space")
    smokeCheck(!store.bonuses("uixn").isEmpty)
    _ = e.handle("backspace")
    smokeCheck(store.bonuses("uixn").isEmpty)
    store.forget("陈雨桐", keys: "ifyuts")
    smokeCheck(store.bonuses("ifyuts").isEmpty)
    print("PASS  personal learning, segmentation, scores, decay, undo, privacy and reload")
  }

  static func checkFeedback(_ root: URL) throws {
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent(
      "cursor-test-" + UUID().uuidString)
    let log = FeedbackLog(folder: dir, name: "fixture")
    defer { try? FileManager.default.removeItem(at: dir) }
    guard let e = CursorEngine(root: root, log: log) else { smokeFailure("load fixture") }
    func type(_ s: String) { for c in s { _ = e.handle(String(c)) } }
    var recent = RecentCommits()
    recent.note("常用", limit: e.contextLength)
    smokeCheck(recent.context(nil, range: nil) == "常用")
    recent.pass("backspace")
    smokeCheck(recent.context("", range: NSRange(location: 0, length: 0)) == "常")
    smokeCheck(recent.context("新", range: NSRange(location: 1, length: 0)) == "新")
    recent.note("常用", limit: e.contextLength)
    smokeCheck(recent.context("", range: NSRange(location: 0, length: 0)) == "")
    e.setCaretPrefix("新的一天。查看")
    type("rivx")
    _ = e.handle("backspace")
    type("i")
    guard let idx = e.frame.items.firstIndex(where: { $0.text == "日志" }) else {
      smokeFailure("short candidate missing")
    }
    smokeCheck(e.select(idx).text == "日志")
    _ = e.handle("backspace")
    type("abc")
    _ = e.handle("return")
    type("ni")
    _ = e.handle("escape")
    log.enabled = false
    type("ni")
    _ = e.handle("space")
    log.enabled = true
    e.setCaretPrefix("明天我们要一起出来玩")
    type("ifyu")
    func pickChen() {
      while !e.frame.items.contains(where: { $0.text == "陈" }) && e.frame.hasNext {
        _ = e.handle("=")
      }
      guard let index = e.frame.items.firstIndex(where: { $0.text == "陈" }) else {
        smokeFailure("segment missing")
      }
      _ = e.select(index)
    }
    pickChen()
    smokeCheck(e.frame.marked == "陈yu")
    _ = e.handle("backspace")
    smokeCheck(e.frame.marked == "ifyu" && e.frame.raw == "ifyu")
    _ = e.handle("backspace")
    smokeCheck(e.frame.marked == "ify")
    type("u")
    pickChen()
    _ = e.handle("=")
    let rank = e.frame.rowStart + 1
    _ = e.selectVisible(rank - 1)
    type("nihc")
    _ = e.handle(",")
    log.flush()
    let decoder = JSONDecoder()
    decoder.dateDecodingStrategy = .iso8601
    let events = try Data(contentsOf: log.file).split(separator: 10).map {
      try decoder.decode(FeedbackLog.Event.self, from: Data($0))
    }
    let checkpoint = try CursorModel(at: root).checkpoint
    smokeCheck(events.allSatisfy { $0.model == checkpoint })
    smokeCheck(events.count == 4, "feedback event count")
    smokeCheck(
      events[0].picks?.first?.left == "查看" && events[0].picks?.first?.keys == "rivi"
        && events[0].edits == 1)
    smokeCheck(events[1].id == events[0].id && events[1].action == "backspace")
    smokeCheck(
      events[2].picks?.count == 2 && events[2].picks?.first?.left.count == 8
        && events[2].picks?.last?.rank == rank)
    smokeCheck(events[3].action == "punctuation")
    print(
      "PASS  short words, session context, model prefix, pause, cancel, literal, partial picks, immediate delete and punctuation"
    )
  }
}

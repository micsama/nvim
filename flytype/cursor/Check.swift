import Foundation

@main struct CursorChecks {
  static func main() throws {
    let root = URL(fileURLWithPath: CommandLine.arguments[1])
    let scores = CommandLine.arguments.contains("--scores")
    if scores || CommandLine.arguments.contains("--decode") {
      // Batch evaluation of complete key strings, skipping per-keystroke UI work.
      let model = try CursorModel(at: root)
      let encoder = JSONEncoder()
      while let line = readLine() {
        let fields = line.components(separatedBy: "\t")
        guard fields.count == 2 else { smokeFailure("expected context and keys") }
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
    let readings = try JSONDecoder().decode(
      [String: String].self, from: Data(contentsOf: root.appendingPathComponent("readings.json")))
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
      pairs += chars.count
    }
    print("PASS  codes", readings.count, "pairs", pairs)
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
    // Longest first. Once single characters start, nothing longer may follow.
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
    enter("GitHub")
    smokeCheck(row("github").first == "GitHub" && row("github").filter { $0.lowercased() == "github" }.count == 1)
    smokeCheck(e.handle("space").text == "GitHub")
    // Letters that also read as Chinese: every Chinese candidate keeps its order.
    for keys in ["code", "vue", "me"] {
      let before = row(keys)
      enter(keys)
      let after = row(keys)
      print("word", keys, after.prefix(5))
      smokeCheck(after[1] == keys && after.first == before.first, "word took over Chinese")
      smokeCheck(before.starts(with: after.filter { $0 != keys }))
      smokeCheck(store.bonuses(keys).isEmpty, "word reached the decoder")
      smokeCheck(e.select(1).text == keys)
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

    if e.currentModel.hasSuffix("-phrases") {
      for keys in ["dsxihcwuhjyi", "dsxihcwuhjy"] {
        type(keys, left: "这些")
        let row = e.frame.items
        guard let at = row.firstIndex(where: { $0.text == "东西" }), at > 0,
              let full = row[0].score, let part = row[at].score,
              let boundary = part.boundary else { smokeFailure("missing reliable prefix") }
        smokeCheck(row[at].engineIndex == 4)
        smokeCheck(boundary.mass - boundary.next >= 0.10 && part.final <= full.final)
        smokeCheck(e.handle("space").text == row[0].text, "prefix took over Space")
        type(keys, left: "这些")
        smokeCheck(e.select(at).text.isEmpty)
        let tail = String(keys.dropFirst(4))
        smokeCheck(e.frame.raw == tail && e.frame.marked == "东西" + tail)
        let rest = e.frame.items
        _ = e.handle("backspace")
        smokeCheck(e.frame.raw == keys && e.frame.items == row)
        type(tail, left: "这些东西")
        smokeCheck(e.frame.items == rest, "prefix and caret disagree")
        type(keys, left: "这些")
        _ = e.selectVisible(at)
        smokeCheck(e.handle("space").text == "东西" + rest[0].text)
        smokeCheck(store.bonuses(keys).isEmpty, "learned unconfirmed suffix")
        _ = e.handle("backspace")
        smokeCheck(store.latest == nil)
      }
      for keys in ["djfjuejidcle", "djfjuejidcl"] {
        type(keys, left: "这种东西")
        let row = e.frame.items
        let words = row.filter { $0.text.count > 1 && $0.text != keys }
        smokeCheck(words.count <= 3 && words.filter { $0.engineIndex == keys.count }.count <= 2)
        smokeCheck(row.contains { $0.text == "但" }, "first character needs expansion")
        print("row", keys, row.map(\.text))
      }
      print("PASS  prefix mass, full and half suffix, Space, click, undo and fixed context")
    }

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
    if e.currentModel.hasSuffix("-phrases") {
      type("yiuiernn")
      guard let phrase = e.frame.items.first, let score = phrase.score else {
        smokeFailure("missing phrase score")
      }
      smokeCheck(score.raw != nil && score.phrase > 0 && score.personal == 0)
      _ = e.select(0)
      type("yiuiernn")
      let matches = e.frame.items.filter { $0.text == phrase.text }
      smokeCheck(matches.count == 1 && matches[0].score?.raw == score.raw)
      smokeCheck(matches[0].score?.phrase == score.phrase && matches[0].score!.personal > 0)
      type("libd")
      smokeCheck(e.frame.items[1].text == "李白")
      let raw = e.frame.items[1].score?.raw
      smokeCheck(e.selectVisible(1).text == "李白")
      type("libd")
      smokeCheck(e.frame.items.first?.text == "礼拜", "one choice pinned")
      smokeCheck(raw != nil && e.frame.items[1].score?.raw == raw)
      type("libd", left: "唐代诗人")
      smokeCheck(e.frame.items.first?.text == "李白", "small margin")
      type("libd")
      pick("李白")
      type("libd")
      smokeCheck(e.frame.items.first?.text == "李白", "repeat choice")
      let bonus = store.bonuses("libd")["李白"]!
      _ = e.handle("space")
      smokeCheck(abs(store.bonuses("libd")["李白"]! - bonus) < 0.001)
      type("libd", left: "下个")
      smokeCheck(e.frame.items.first?.text == "礼拜", "large margin")
      type("libd")
      pick("李白")
      _ = e.handle("backspace")
      smokeCheck(abs(store.bonuses("libd")["李白"]! - bonus) < 0.001, "undo latest boost")
    }
    // Among near homophones, dictionary words come before chance pairs.
    type("uixn")
    let row = e.frame.items.map(\.text)
    smokeCheck(row.first == "失效" && row.contains("时效"), "common words")
    smokeCheck(e.frame.items[0].score!.common > 0 && e.handle("escape").text.isEmpty)
    // Sentences that differ only at the end leave room for their shared prefix.
    type("fuhcvuyi")
    smokeCheck(e.frame.items.prefix(3).map(\.text).last == "符号", "shared prefix")
    smokeCheck(e.handle("escape").text.isEmpty)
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
    if e.currentModel.hasSuffix("-phrases") {
      smokeCheck(events.contains { $0.signal == "prefix" && $0.picks?.first?.selectedScore?.boundary != nil })
      smokeCheck(events.contains { event in
        guard let p = event.picks?.first, p.text == "李白" else { return false }
        return p.beforePersonal?.first == "礼拜" && p.top.first == "李白"
          && p.selectedScore?.raw != nil && (p.selectedScore?.personal ?? 0) > 0
      }, "original and personalized results must both be recorded")
    }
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

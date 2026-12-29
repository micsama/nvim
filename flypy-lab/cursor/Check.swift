import Foundation

@main struct CursorChecks {
  static func main() throws {
    let root = URL(fileURLWithPath: CommandLine.arguments[1])
    guard let engine = CursorEngine(root: root) else { smokeFailure("model load") }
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
    if !CommandLine.arguments.contains("--parity") { try checkFeedback(root) }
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
            rank = row.page * row.columns + index + 1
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
    let rank = e.frame.columns + 1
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

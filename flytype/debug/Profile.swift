import Foundation

/// Opt-in only. Measures the production engine without host IPC, rendering or feedback.
@main struct JointProfile {
  static var sample = JointProfile()
  var hint = 0.0, encoder = 0.0, history = 0.0, joint = 0.0, total = 0.0
  var requested = 0, reused = 0, older = 0, textSteps = 0, skippable = 0
  var other: Double { total - hint - encoder - history - joint }

  static func main() {
    let root = URL(fileURLWithPath: CommandLine.arguments[1])
    guard let engine = CursorEngine(root: root) else { smokeFailure("missing resources") }
    let group = [("", "womfmktmzdquba"), ("我们明天", "womfmktmzdquba"),
                 ("", "woysgithubkdfa"), ("今天", "jbtmtmqihfhcwomfmkyiqiquisfanjba")]
    for (_, raw) in group {
      engine.clear()
      for key in raw { _ = engine.handle(String(key)) }
    }
    for gap in [0, 50] {
      var rows: [[JointProfile]] = [[], []]
      for _ in 0..<5 {
        for (left, raw) in group {
          engine.clear()
          engine.setCaretPrefix(left)
          for (offset, key) in raw.enumerated() {
            if gap > 0 { Thread.sleep(forTimeInterval: Double(gap)/1000) }
            sample = JointProfile()
            let start = KeyTiming.now()
            if offset > 0 { TypingPace.key() }
            _ = engine.handle(String(key))
            if offset == 0 { TypingPace.key() }
            sample.total = KeyTiming.ms(start)
            rows[offset < 14 ? 0 : 1].append(sample)
          }
        }
      }
      TypingPace.rest()
      let columns: [(String, KeyPath<Self, Double>)] = [
        ("total", \.total), ("encoder", \.encoder), ("history", \.history),
        ("joint", \.joint), ("hints", \.hint), ("other", \.other)]
      for (i, part) in rows.enumerated() {
        print("gap", gap, i == 0 ? "1-14" : "15+", "n", part.count, "mean/p50/p95 ms")
        for (name, key) in columns {
          let v = part.map { $0[keyPath: key] }.sorted()
          print(name, [v.reduce(0,+)/Double(v.count), v[v.count/2], v[v.count*95/100]]
            .map { ($0*1000).rounded()/1000 })
        }
        func sum(_ key: KeyPath<Self, Int>) -> Int { part.reduce(0) { $0 + $1[keyPath: key] } }
        print("history paths", sum(\.requested), "reused", sum(\.reused), "older", sum(\.older),
              "nonempty steps", sum(\.textSteps), "skippable", sum(\.skippable))
      }
    }
  }
}

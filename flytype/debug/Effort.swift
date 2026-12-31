import Foundation

/// Replay full and final-initial Chinese input without live feedback or personal terms.
/// Each tab, number and space costs one action. Choose the longest correct prefix
/// on the first row that contains any, then continue with the remaining keys.
@main struct Effort {
  static func main() {
    let root = URL(fileURLWithPath: CommandLine.arguments[1])
    let trajectory = CommandLine.arguments.contains("--trajectory")
    guard let engine = CursorEngine(root: root) else { smokeFailure("model load") }
    while let line = readLine() {
      let fields = line.components(separatedBy: "\t")
      guard fields.count >= 3 else { smokeFailure("expected context, keys and accepted outputs") }
      engine.clear()
      engine.setCaretPrefix(fields[0])
      let raw = fields[1]
      let answers = Set(fields.dropFirst(2))
      // Compare completed syllables and the actual stopping point only.
      // A flip from a wrong interpretation to a correct one is not a regression.
      var previous = 0, best = 0, regressions = 0, firstLossAtStop = 0
      for (i, key) in raw.enumerated() {
        _ = engine.handle(String(key))
        if trajectory && (i % 2 == 1 || i + 1 == raw.count) {
          let top = engine.frame.items.first?.text ?? ""
          let correct = answers.map { top.commonPrefix(with: $0).count }.max() ?? 0
          if correct < previous {
            if regressions == 0 && i + 1 == raw.count { firstLossAtStop = 1 }
            regressions += 1
          }
          best = max(best, correct)
          previous = correct
        }
      }
      let first = engine.frame.items.first.map { answers.contains($0.text) } ?? false
      var chosen = "", tabs = 0, picks = 0, committed = ""
      while engine.frame.composing {
        let row = engine.frame.items
        let matches = row.indices.filter { i in
          let item = row[i]
          return item.engineIndex > 0 && !item.text.isEmpty &&
            answers.contains { $0.hasPrefix(chosen + item.text) }
        }
        if let i = matches.max(by: { row[$0].engineIndex < row[$1].engineIndex }) {
          chosen += row[i].text
          committed = engine.handle(i == engine.frame.active ? "space" : String(i + 1)).text
          picks += 1
        } else if engine.frame.hasNext {
          _ = engine.handle("tab")
          tabs += 1
        } else { break }
      }
      var row = [raw.count, committed.count, first ? 1 : 0, picks, tabs, answers.contains(committed) ? 1 : 0]
      // Measure recovery before any manual pick. A restored prefix may still
      // be followed by an incorrect suffix.
      if trajectory { row += [regressions, best - previous, firstLossAtStop] }
      print(row.map(String.init).joined(separator: " "))
    }
  }
}

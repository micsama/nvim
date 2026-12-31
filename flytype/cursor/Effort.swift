import Foundation

/// Replay full and final-initial Chinese input without live feedback or personal terms.
/// Each tab, number and space costs one action. Choose the longest correct prefix
/// on the first row that contains any, then continue with the remaining keys.
@main struct Effort {
  static func main() {
    let root = URL(fileURLWithPath: CommandLine.arguments[1])
    guard let engine = CursorEngine(root: root) else { smokeFailure("model load") }
    while let line = readLine() {
      let fields = line.components(separatedBy: "\t")
      guard fields.count >= 3 else { smokeFailure("expected context, keys and accepted outputs") }
      engine.clear()
      engine.setCaretPrefix(fields[0])
      let raw = fields[1]
      for key in raw { _ = engine.handle(String(key)) }
      let answers = Set(fields.dropFirst(2))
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
      print(raw.count, committed.count, first ? 1 : 0, picks, tabs, answers.contains(committed) ? 1 : 0)
    }
  }
}

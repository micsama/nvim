import Foundation

@main struct SentenceProbe {
  static func main() throws {
    let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
    try RimeRuntime.start(
      resources: root.appendingPathComponent("build/compiled"),
      userDirectory: root.appendingPathComponent("build/probe-" + UUID().uuidString))
    guard let scorer = RimeRuntime.scorer else { fatalError("Missing BypBERT") }
    let base = FlyEngine(sentence: nil, scorer: nil)!
    let current = FlyEngine(scorer: scorer)!
    while let line = readLine() {
      let fields = line.split(separator: "\t")
      let keys = fields[1]
      var pages: [String] = []
      for engine in [base, current] {
        engine.leaveClient()
        for c in keys { precondition(engine.handle(String(c)).text.isEmpty) }
        pages.append(engine.frame.items.map(\.text).joined(separator: ","))
      }
      print(line, pages[0], pages[1], separator: "\t")
    }
  }
}

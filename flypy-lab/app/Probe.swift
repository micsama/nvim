import Foundation

@main struct Probe {
  static func main() throws {
    let path = URL(fileURLWithPath: CommandLine.arguments[1])
    try RimeRuntime.start(
      resources: path,
      userDirectory: path.deletingLastPathComponent()
        .appendingPathComponent("probe-" + UUID().uuidString))
    let base = FlyEngine(scorer: nil)!
    let split = FlyEngine()!
    let live = FlyEngine()!
    func enter(_ keys: String, _ e: FlyEngine) {
      for c in keys { _ = e.handle(String(c)) }
    }
    while let line = readLine() {
      let parts = line.split(separator: "\t").map(String.init)
      let keys = parts[1]
      base.leaveClient()
      enter(keys, base)
      let options = base.frame.items.map(\.text)
      let joined = options.first ?? "-"
      var separate = "-"
      var current = options
      if keys.count == 4 && RimeRuntime.scorer != nil {
        live.leaveClient()
        enter(keys, live)
        current = live.frame.items.map(\.text)
        split.leaveClient()
        enter(String(keys.prefix(2)), split)
        let prefix = split.handle("space").text
        enter(String(keys.suffix(2)), split)
        if prefix.count == 1, let end = split.frame.items.first?.text, end.count == 1 {
          separate = prefix + end
        }
      }
      print(
        line, joined, separate, options.joined(separator: ","), current.joined(separator: ","),
        separator: "\t")
    }
  }
}

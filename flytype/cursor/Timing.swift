import Foundation

/// Cost of synchronous work only. Never retain characters or timestamps.
struct KeyTiming: Codable {
  var anchor = 0.0, screen = 0.0, theme = 0.0
  var context = 0.0, engine = 0.0, marked = 0.0, layout = 0.0, resize = 0.0, order = 0.0,
    total = 0.0
  // measure is part of engine. insert and preedit are parts of marked.
  var measure = 0.0, insert = 0.0, preedit = 0.0
  static var onDraw: ((Double) -> Void)?
  static var sample = KeyTiming()
  static var fixedForTest = false
  static func now() -> UInt64 { DispatchTime.now().uptimeNanoseconds }
  static func ms(_ since: UInt64) -> Double { Double(now() - since) * 1e-6 }
  private static var live: [KeyTiming] = []
  static func record(start: UInt64) {
    guard let log = FeedbackLog.live, log.enabled else {
      live.removeAll()
      return
    }
    sample.total = ms(start)
    live.append(sample)
    if live.count == 128 {
      log.timing(live)
      live.removeAll(keepingCapacity: true)
    }
  }
  static func summary(_ rows: [KeyTiming]) -> [String: [Double]] {
    var result: [String: [Double]] = [:]
    for (name, k) in [
      ("anchor", \Self.anchor), ("screen", \Self.screen), ("theme", \Self.theme),
      ("total", \Self.total), ("context", \Self.context), ("engine", \Self.engine),
      ("marked", \Self.marked), ("layout", \Self.layout), ("resize", \Self.resize),
      ("order", \Self.order), ("measure", \Self.measure),
      ("insert", \Self.insert), ("preedit", \Self.preedit),
    ] {
      let t = rows.map { $0[keyPath: k] }.sorted()
      result[name] = [50, 95, 99].map { (t[t.count * $0 / 100] * 1000).rounded() / 1000 }
    }
    return result
  }
}

/// Between keys the cores clock down, and the next key then takes several times longer.
/// Hold the clock only during active typing, and never in Low Power Mode.
enum TypingPace {
  static let hold: UInt64 = 600_000_000
  static func key() {
    guard !ProcessInfo.processInfo.isLowPowerModeEnabled else { return }
    keep_warm(hold)
  }
  static func rest() { keep_warm(0) }
}

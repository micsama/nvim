import Foundation

/// An entry consumes either the whole active span or one syllable.
final class CursorEngine: ConversionEngine {
  private let model: CursorModel
  private let feedback: FeedbackSession?
  private static let shared = Bundle.main.resourceURL.flatMap { try? CursorModel(at: $0) }
  private var prefix = ""
  private var chosen = ""
  private var pending = ""
  private var pool: [Entry] = []
  private(set) var frame = Frame()

  init?(root: URL? = nil, log: FeedbackLog? = nil) {
    let net = root.map { try? CursorModel(at: $0) } ?? Self.shared
    guard let net else { return nil }
    feedback = log.map(FeedbackSession.init)
    model = net
  }
  func setCaretPrefix(_ text: String?) {
    if !frame.composing { prefix = text ?? "" }
  }
  func clear() {
    feedback?.reset()
    resetFrame()
  }
  private func resetFrame() {
    prefix = ""
    chosen = ""
    pending = ""
    pool = []
    frame = Frame()
  }
  func leaveClient() { clear() }
  private func commit(_ text: String) -> Effect {
    clear()
    return Effect(text: text)
  }
  private func show(_ page: Int, column: Int = 0, expanded: Bool = true) {
    let row = max(0, page)
    let top = min(row, max(frame.firstRow, row + 1 - Frame.rows))
    frame.display(pool, target: row, column: column, top: top, expanded: expanded)
  }
  private func refresh() -> Effect {
    if pending.isEmpty { return commit(chosen) }
    frame = Frame(raw: pending, marked: chosen + pending)
    let keys = pending.lowercased()
    let (sentences, first) = model.decode(keys, left: prefix + chosen)
    let complete = sentences.map { Entry(text: $0, engineIndex: pending.count) }
    pool = Array(complete.prefix(5))
    let code = String(keys.prefix(2))
    var seen = Set(first)
    for text in first {
      pool.append(Entry(text: text, engineIndex: code.count))
    }
    // Keep the first four individual characters accessible even for ambiguous words.
    pool.insert(contentsOf: complete.dropFirst(5), at: min(9, pool.count))
    if let chars = model.readings[code] {
      for ch in chars where seen.insert(String(ch)).inserted {
        pool.append(Entry(text: String(ch), engineIndex: 2))
      }
    }
    let raw = Entry(text: pending, engineIndex: pending.count)
    pool.insert(
      raw,
      at: sentences.isEmpty && pending.count > 2 ? 0 : min(complete.count > 3 ? 9 : 8, pool.count))
    let measureStart = KeyTiming.now()
    frame.fit(pool)
    KeyTiming.sample.measure = KeyTiming.ms(measureStart)
    show(0, expanded: false)
    return Effect()
  }
  private func choose(_ entry: Entry, rank: Int, action: String) -> Effect {
    feedback?.pick(
      context: model.modelContext(prefix + chosen), keys: pending, entry: entry, rank: rank,
      pool: pool)
    chosen += entry.text
    pending.removeFirst(entry.engineIndex)
    if pending.isEmpty {
      let text = chosen
      feedback?.finish(text, action: action)
      resetFrame()
      return Effect(text: text)
    }
    return refresh()
  }
  func select(_ position: Int) -> Effect {
    frame.items.indices.contains(position)
      ? choose(
        frame.items[position], rank: frame.page * frame.columns + position + 1, action: "select")
      : Effect()
  }
  func selectVisible(_ position: Int) -> Effect {
    frame.visible.indices.contains(position)
      ? choose(
        frame.visible[position], rank: frame.firstRow * frame.columns + position + 1,
        action: "click") : Effect()
  }
  private let punctuation = [",": "，", ".": "。", "?": "？", "!": "！", ";": "；", ":": "："]
  func handle(_ key: String) -> Effect {
    if key.utf8.count == 1, key.first?.isLetter == true {
      if !frame.composing { feedback?.begin() }
      pending += key
      return refresh()
    }
    if let symbol = punctuation[key] {
      if !frame.composing {
        return prefix.last?.isIdeograph == true ? commit(symbol) : .pass
      }
      let pick = frame.items[frame.active]
      let text = chosen + pick.text + pending.dropFirst(pick.engineIndex)
      feedback?.pick(
        context: model.modelContext(prefix + chosen), keys: pending, entry: pick,
        rank: frame.page * frame.columns + frame.active + 1, pool: pool)
      feedback?.finish(text, action: "punctuation")
      resetFrame()
      return Effect(text: text + (text.last?.isIdeograph == true ? symbol : key))
    }
    if key == "backspace" { feedback?.erase(composing: frame.composing) }
    guard frame.composing else {
      feedback?.reset()
      return .pass
    }
    switch key {
    case "escape":
      if frame.expanded { show(0, expanded: false) } else { clear() }
    case "return": return commit(frame.marked)
    case "backspace":
      pending.removeLast()
      return refresh()
    case " ", "space":
      return choose(
        frame.items[frame.active], rank: frame.page * frame.columns + frame.active + 1,
        action: "space")
    case "tab": return handle("=")
    case "backTab": return handle("-")
    case "=", "-", "up", "down", "pageUp", "pageDown":
      let back = ["-", "up", "pageUp"].contains(key)
      let step = frame.expanded && key.hasPrefix("page") ? Frame.rows : 1
      let row = frame.page + (back ? -step : step)
      if back && row <= 0 && key != "up" {
        show(0, expanded: false)
      } else if back ? frame.page > 0 : frame.hasNext {
        show(row, column: key == "up" || key == "down" ? frame.active : 0)
      }
    case "left", "right":
      let idx = frame.page * frame.columns + frame.active + (key == "left" ? -1 : 1)
      if pool.indices.contains(idx) {
        show(
          idx / frame.columns, column: idx % frame.columns,
          expanded: frame.expanded || idx >= frame.columns)
      }
    default:
      if let n = Int(key), (1...frame.items.count).contains(n) { return select(n - 1) }
      if let n = Int(key), (1...Frame.maxColumns).contains(n) { return Effect() }
      let text = frame.marked
      clear()
      return Effect(handled: false, text: text)
    }
    return Effect()
  }
}
extension Character {
  var isIdeograph: Bool { unicodeScalars.first?.properties.isUnifiedIdeograph == true }
}

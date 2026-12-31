import Foundation

enum Xiaohe {
  static let aliases = ["ad": "ai", "aj": "an", "ac": "ao", "ew": "ei", "ef": "en", "oz": "ou"]

  /// The caller supplies a possible Chinese span. Literal output uses the original keys.
  static func hanKeys(_ raw: String) -> String {
    var bytes = Array(raw.utf8)
    for i in stride(from: 0, to: bytes.count - 1, by: 2) {
      guard bytes[i] == UInt8(ascii: "a") || bytes[i] == UInt8(ascii: "e") || bytes[i] == UInt8(ascii: "o") else { continue }
      let code = String(decoding: bytes[i...i+1], as: UTF8.self)
      if let final = aliases[code]?.utf8.last { bytes[i+1] = final }
    }
    return String(decoding: bytes, as: UTF8.self)
  }
}

/// Each candidate consumes its own span of the pending keys.
final class CursorEngine: ConversionEngine {
  private var model: CursorModel
  var currentModel: String { model.checkpoint }
  var contextLength: Int { model.contextLength }
  private let feedback: FeedbackSession?
  private let personal: PersonalLexicon?
  private static let shared = Bundle.main.resourceURL.flatMap { try? CursorModel(at: $0) }
  #if MIXED
  private let script = Bundle.main.resourceURL.flatMap { try? ScriptModel(at: $0) }
  private lazy var models: [CursorModel] = {
    guard let root = Bundle.main.resourceURL else { return [] }
    return [model] + ["gated","balanced-large"].compactMap {
      try? CursorModel(at: root.appendingPathComponent($0))
    }
  }()
  var comparisonLog = FeedbackLog.live
  private var switches: [String] = []
  private var logRevision: Int?
  var modelCount: Int { models.count }

  func switchModel(_ index: Int) {
    model = models[index]
    if frame.composing {
      switches.append(model.checkpoint)
      _ = refresh()
    }
  }

  struct Comparison: Codable {
    let id: UUID
    let time: Date
    let left, keys, model, action, committed: String
    let switches: [String]
    let candidates: [String:[String]]
    let rank: Int
  }

  private func record(_ text: String, action: String, rank: Int) {
    guard let log = comparisonLog, log.enabled, log.revision == logRevision else { return }
    let keys = chosenKeys + pending
    let outputs = Dictionary(uniqueKeysWithValues: models.map { net in
      let entries = candidates(keys, left: prefix, model: net, whole: true)
      return (net.checkpoint, entries.prefix(3).map(\.text))
    })
    log.append(Comparison(id: UUID(), time: Date(), left: String(prefix.suffix(contextLength)),
      keys: keys, model: model.checkpoint, action: action, committed: text,
      switches: switches, candidates: outputs, rank: rank))
  }
  #endif
  private var prefix = ""
  private var chosen = ""
  private var chosenKeys = ""
  private var pending = ""
  private var pool: [Entry] = []
  private(set) var frame = Frame()

  init?(root: URL? = nil, log: FeedbackLog? = nil, personal: PersonalLexicon? = nil) {
    let net = root.map { try? CursorModel(at: $0) } ?? Self.shared
    guard let net else { return nil }
    self.personal = personal
    feedback = log == nil && personal == nil ? nil
      : FeedbackSession(log, model: net.checkpoint, personal: personal)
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
    #if !MIXED
    model.reset()
    #endif
    #if MIXED
    switches = []
    logRevision = nil
    #endif
    prefix = ""
    chosen = ""
    chosenKeys = ""
    pending = ""
    pool = []
    frame = Frame()
  }
  func leaveClient() { clear() }
  private func commit(_ text: String) -> Effect {
    clear()
    return Effect(text: text)
  }
  private func commitWord(_ word: String) -> Effect {
    let text = chosen + word
    feedback?.literal(word)
    resetFrame()
    return Effect(text: text)
  }
  private func show(_ page: Int, column: Int = 0, expanded: Bool = true) {
    let row = max(0, page)
    let top = min(row, max(frame.firstRow, row + 1 - Frame.rows))
    frame.display(pool, target: row, column: column, top: top, expanded: expanded)
  }
  private func refresh(expanded: Bool = false) -> Effect {
    if pending.isEmpty { return commit(chosen) }
    frame = Frame(raw: pending, marked: chosen + pending)
    pool = candidates(pending, left: prefix + chosen, model: model, whole: chosen.isEmpty)
    let measureStart = KeyTiming.now()
    frame.fit(pool, expanded: expanded)
    KeyTiming.sample.measure = KeyTiming.ms(measureStart)
    show(0, expanded: expanded)
    return Effect()
  }
  private func candidates(_ pending: String, left: String, model: CursorModel, whole: Bool) -> [Entry] {
    let keys = pending.lowercased()
    #if MIXED
    let prediction = model.decode(pending, left: left, personal: personal?.bonuses(keys) ?? [:])
    #else
    let prediction = model.decode(pending, left: left, personal: personal?.bonuses(keys) ?? [:],
                                  store: personal)
    #endif
    let complete = prediction.sentences
    var pool = prediction.leading
    if pool.isEmpty { pool = Array(complete.prefix(3)) }
    let code = Xiaohe.hanKeys(String(keys.prefix(2)))
    var seen = Set(pool.map(\.text))
    for entry in prediction.first where seen.insert(entry.text).inserted { pool.append(entry) }
    if let chars = model.readings[code] {
      for ch in chars where seen.insert(String(ch)).inserted {
        pool.append(Entry(text: String(ch), engineIndex: code.count))
      }
    }
    if pool.isEmpty || (complete.isEmpty && pending.count > 2) {
      pool.insert(Entry(text: pending, engineIndex: pending.count), at: 0)
    }
    #if MIXED
    if let text = script?.candidate(pending, left: left, model: model) {
      let entry = Entry(text: text, engineIndex: pending.count)
      pool.removeAll { $0.text == text && $0.engineIndex == pending.count }
      pool.insert(entry, at: 0)
    }
    #endif
    // A known Latin spelling stays within reach when Chinese wins.
    // Keep the learned capitalization and avoid duplicates in either case.
    let learned = personal?.word(pending)
    var spelling = learned
    #if !MIXED
    if spelling == nil && model.knows(keys) { spelling = pending }
    #endif
    if let word = spelling {
      let first = pool[0].text.lowercased() == keys
      pool.removeAll { $0.engineIndex == pending.count && $0.text.lowercased() == keys }
      pool.insert(Entry(text: word, engineIndex: pending.count, isWord: learned != nil),
                  at: first ? 0 : min(1, pool.count))
    }
    // Preserve the icon shortcut ahead of generic dictionary completions.
    // A spelling explicitly learned with Return keeps its existing second slot.
    if whole, let icon = NerdSymbols.match(keys) {
      pool.insert(icon, at: pool.count > 1 && pool[1].isWord ? 2 : 1)
    }
    return Self.fitLeading(pool, keyCount: pending.count)
  }

  // Let a shorter prefix and the first few characters use space that a
  // second long sentence would leave empty. Keep every option selectable.
  static func fitLeading(_ pool: [Entry], keyCount: Int) -> [Entry] {
    guard let best = pool.first, best.engineIndex == keyCount, best.text.count > 2,
      best.text.allSatisfy({ $0.isIdeograph }),
      let split = pool.firstIndex(where: { $0.engineIndex == 2 && $0.text.count == 1 }),
      split > 1 else { return pool }
    var spare = Frame.rowWidth - Frame.cellWidth(best)
    var leading = [best], overflow = [Entry]()
    for entry in pool[1..<split] {
      let width = Frame.cellWidth(entry)
      if width <= spare {
        leading.append(entry)
        spare -= width
      } else {
        overflow.append(entry)
      }
    }
    guard !overflow.isEmpty else { return pool }
    let end = min(split + 3, pool.count)
    return leading + pool[split..<end] + overflow + pool[end...]
  }

  private func choose(_ entry: Entry, rank: Int, action: String) -> Effect {
    #if MIXED
    if entry.engineIndex == pending.count {
      record(chosen + entry.text, action: action, rank: rank)
    }
    #endif
    if entry.isSymbol { return commit(entry.text) }
    if entry.isWord { return commitWord(entry.text) }
    feedback?.pick(
      context: model.modelContext(prefix + chosen), keys: pending, entry: entry, rank: rank,
      pool: pool, action: action)
    chosenKeys += pending.prefix(entry.engineIndex)
    chosen += entry.text
    pending.removeFirst(entry.engineIndex)
    if pending.isEmpty {
      let text = chosen
      feedback?.finish(text, action: action)
      resetFrame()
      return Effect(text: text)
    }
    return refresh(expanded: frame.expanded)
  }
  func select(_ position: Int) -> Effect {
    frame.items.indices.contains(position)
      ? choose(
        frame.items[position], rank: frame.rowStart + position + 1, action: "select")
      : Effect()
  }
  func selectVisible(_ position: Int) -> Effect {
    frame.visible.indices.contains(position)
      ? choose(
        frame.visible[position], rank: frame.visibleStart + position + 1,
        action: "click") : Effect()
  }
  private let punctuation = [",": "，", ".": "。", "?": "？", "!": "！", ";": "；", ":": "："]
  func handle(_ key: String) -> Effect {
    #if MIXED
    if !frame.composing, let log = comparisonLog {
      logRevision = log.enabled ? log.revision : nil
      switches = [model.checkpoint]
    }
    if key.hasPrefix("literal-") {
      pending += key.suffix(1)
      return refresh()
    }
    if !frame.expanded && [".", "-"].contains(key) && pending.last?.isNumber == true {
      pending += key
      return refresh()
    }
    #endif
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
        rank: frame.rowStart + frame.active + 1, pool: pool, action: "punctuation")
      #if MIXED
      record(text, action: "punctuation", rank: frame.rowStart + frame.active + 1)
      #endif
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
    case "return": return commitWord(pending)
    // Focus or input source changed. Unfinished keys are not a word.
    case "commit": return commit(frame.marked)
    case "backspace":
      if chosenKeys.isEmpty {
        pending.removeLast()
      } else {
        pending = chosenKeys + pending
        chosenKeys = ""
        chosen = ""
        feedback?.undoSelections()
      }
      return refresh()
    case " ", "space":
      return choose(
        frame.items[frame.active], rank: frame.rowStart + frame.active + 1,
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
      let next = frame.active + (key == "left" ? -1 : 1)
      if frame.items.indices.contains(next) {
        show(frame.page, column: next, expanded: frame.expanded)
      } else if next < 0 && frame.page > 0 {
        show(frame.page - 1, column: Frame.maxColumns)
      } else if next >= frame.items.count && frame.hasNext {
        show(frame.page + 1)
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

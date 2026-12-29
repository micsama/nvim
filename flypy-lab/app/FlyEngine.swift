import Foundation

// Keep all librime calls on the same thread. One session per IMK client.
struct Topics: Decodable {
  let domain: [String: String]
  let common: [String: [String]]
  var pairs: Set<String>? = nil
}
enum RimeRuntime {
  static var sentence: SentenceDecoder?
  static var scorer: ContextScorer?
  static var readings: [String: Set<Character>] = [:]
  static var topics = Topics(domain: [:], common: [:])
  static var preferences = Preferences(terms: [:])
  static func start(resources: URL, userDirectory: URL) throws {
    guard
      FileManager.default.fileExists(
        atPath: resources.appendingPathComponent("build/flylab.prism.bin").path)
    else { throw CocoaError(.fileNoSuchFile) }
    try FileManager.default.createDirectory(at: userDirectory, withIntermediateDirectories: true)
    let data = try Data(contentsOf: resources.appendingPathComponent("terms.json"))
    let terms = try JSONDecoder().decode([String: [String]].self, from: data)
    topics = try JSONDecoder().decode(
      Topics.self, from: Data(contentsOf: resources.appendingPathComponent("topics.json")))
    preferences = Preferences(
      terms: terms, file: userDirectory.appendingPathComponent("choices.json"))
    if let table = try? Data(contentsOf: resources.appendingPathComponent("readings.json")),
      let pairs = try? JSONDecoder().decode([String: String].self, from: table)
    {
      readings = pairs.mapValues { Set($0) }
    } else {
      readings = [:]
    }
    fh_start(resources.path, userDirectory.path)
    sentence = SentenceDecoder(at: resources)
    scorer = ContextScorer(at: resources)
    // Pay the first page faults and initialize BLAS before accepting keystrokes.
    _ = scorer?.scores("一", ["个", "次"])
  }
}

// A ranker receives a copy. It can only reorder existing IDs, never change their text.
protocol PageRanking {
  func order(keys: String, entries: [Entry]) -> [Int]
}

final class FlyEngine: ConversionEngine {
  private let id: UInt
  private let prefs: Preferences
  private(set) var left = ""
  private var caretPrefix: String?
  var context: String { caretPrefix ?? left }
  func setCaretPrefix(_ prefix: String?) {
    guard !frame.composing else { return }
    caretPrefix = prefix.map { String($0.suffix(20)) }
  }
  private let sentence: SentenceDecoder?
  private let scorer: ContextScorer?
  private var suffixSession: UInt = 0
  private var topic: String?
  private var remaining = 0
  private var expires: TimeInterval = 0
  func leaveClient() {
    clear()
    left = ""
    topic = nil
    remaining = 0
  }
  private func note(_ word: String) {
    if !word.isEmpty {
      // Keep context only inside this session. Never send it to Preferences.
      left = String((left + word).suffix(20))
    }
    if let category = RimeRuntime.topics.domain[word.lowercased()] {
      topic = category
      remaining = 6
      expires = ProcessInfo.processInfo.systemUptime + 120
    } else if !word.isEmpty {
      remaining = max(0, remaining - 1)
    }
  }
  private var literal = ""
  private var partial = false
  private let ranker: (any PageRanking)?
  private(set) var frame = Frame()

  init?(
    preferences: Preferences = RimeRuntime.preferences, ranker: (any PageRanking)? = nil,
    sentence: SentenceDecoder? = RimeRuntime.sentence,
    scorer: ContextScorer? = RimeRuntime.scorer
  ) {
    self.scorer = scorer
    self.sentence = sentence
    self.ranker = ranker
    self.prefs = preferences
    id = fh_open()
    guard id != 0 else { return nil }
  }
  deinit {
    fh_close(suffixSession)
    fh_close(id)
  }
  // Query the final word independently to expose alternatives hidden by sentence decoding.
  // This session never changes the primary Rime session or its selection indices.
  private func alternatives(_ keys: Substring, length: Int) -> [String] {
    if suffixSession == 0 { suffixSession = fh_open() }
    guard suffixSession != 0 else { return [] }
    fh_clear(suffixSession)
    for c in keys.utf8 { guard fh_key(suffixSession, Int32(c)) else { return [] } }
    guard let record = fh_frame(suffixSession) else { return [] }
    defer { fh_release(record) }
    return (0..<5).compactMap { fh_option(record, Int32($0)).map(String.init(cString:)) }.filter {
      $0.count == length
    }
  }

  // Competing segmentation for two fully typed syllables. Keep complete word
  // matches ahead of the neural continuation, which may be less idiomatic.
  private func addContinuation(_ entries: inout [Entry], keys: String) {
    guard let scorer, keys.utf8.count == 4, let top = entries.first?.text, top.count == 2,
      RimeRuntime.topics.pairs?.contains(top) == false
    else { return }
    let lead = String(top.prefix(1))
    let tails = alternatives(keys.suffix(2), length: 1)
    guard tails.count >= 2 else { return }
    // Add a continuation only when context actually changed the isolated prediction.
    let best = scorer.best(context + lead, tails)
    guard best > 0 else { return }
    let word = lead + tails[best]
    guard !entries.contains(where: { $0.text == word }) else { return }
    let slot = entries.firstIndex(where: { $0.text.count < 2 }) ?? entries.count
    entries.insert(Entry(text: word, engineIndex: -1), at: slot)
  }

  private func rerank(_ entries: inout [Entry], keys: String) {
    guard let scorer, let first = entries.first?.text else { return }
    let n = keys.utf8.count
    if (2...4).contains(n), !context.isEmpty, first.count == (n + 1) / 2 {
      let peers = entries.indices.prefix(5).filter { entries[$0].text.count == first.count }
      guard peers.count >= 2 else { return }
      let best = scorer.best(context, peers.map { entries[$0].text })
      if best > 0 { entries.insert(entries.remove(at: peers[best]), at: 0) }
    } else if n >= 5 && n % 2 == 1 && first.count == (n + 1) / 2 {
      // On an incomplete last syllable, compare legal completions with the same prefix.
      // Fully typed keys remain authoritative when the final letter arrives.
      let prefix = String(first.dropLast(2))
      let suffixes = alternatives(keys.suffix(3), length: 2)
      guard suffixes.count > 1, suffixes.contains(String(first.suffix(2))) else { return }
      let words = suffixes.map { prefix + $0 }
      let best = scorer.best(prefix, suffixes)
      if words[best] != first, !entries.contains(where: { $0.text == words[best] }) {
        entries.insert(Entry(text: words[best], engineIndex: -1), at: 0)
      }
    }
  }
  // Personal, literal and model results occupy real slots. Page the merged list
  // and keep absolute decoder IDs for selection, even after going backwards.
  private let pageSize = Frame.columns
  private var pool: [Entry] = []
  private var cursor = 0
  private var hasMore = false
  // Only expand on demand. Keep one extra candidate to detect the next row.
  private func fill(through end: Int) {
    guard pool.count <= end, hasMore, let list = fh_list(id, Int32(cursor)) else { return }
    defer { fh_end(list) }
    hasMore = false
    var seen = Set(pool.map(\.text))
    while let value = fh_next(list) {
      let text = String(cString: value)
      let index = cursor
      cursor += 1
      if seen.insert(text).inserted { pool.append(Entry(text: text, engineIndex: index)) }
      if pool.count > end {
        hasMore = true
        break
      }
    }
  }
  private func showPage(_ requested: Int, column: Int = 0, expanded: Bool = true, shift: Int = 0) {
    guard !pool.isEmpty else { return }
    let target = max(0, requested)
    let window = expanded ? Frame.rows : 1
    // Move the window only when the highlight crosses an edge.
    let top = min(target, max(max(0, frame.firstRow + shift), target + 1 - window))
    fill(through: (top + window) * pageSize)
    frame.display(pool, target: target, column: column, top: top, expanded: expanded, more: hasMore)
  }

  func clear() {
    caretPrefix = nil
    pool = []
    hasMore = false
    fh_clear(id)
    literal = ""
    partial = false
    frame = Frame()
  }
  private func refresh() -> Effect {
    guard let record = fh_frame(id) else { return finishLiteral() }
    defer { fh_release(record) }
    let commit = fh_commit(record).map(String.init(cString:)) ?? ""
    let raw = fh_raw(id).map(String.init(cString:)) ?? ""
    if raw.isEmpty {
      literal = ""
      partial = false
    }
    if raw != literal.lowercased() { literal = raw }
    var items: [Entry] = []
    for i in 0..<pageSize {
      guard let value = fh_option(record, Int32(i)) else { break }
      items.append(Entry(text: String(cString: value), engineIndex: i))
    }
    cursor = items.count
    if let ranker, !partial {
      let ids = ranker.order(keys: raw, entries: items)
      if ids.count == items.count && Set(ids) == Set(items.indices) {
        items = ids.map { items[$0] }
      }
    }
    if !partial && !raw.isEmpty {
      if ranker == nil {
        rerank(&items, keys: raw)
        addContinuation(&items, keys: raw)
        if literal == raw, prefs.terms[raw] == nil, let first = items.first?.text,
          let paths = sentence?.candidates(raw, seed: first)
        {
          // Never remove the original selection. Keep short idioms in front.
          let candidate = paths.joint == first ? paths.neural : paths.joint
          if candidate != first && !items.contains(where: { $0.text == candidate }) {
            let promote = paths.joint != first && first.count >= 5
            items.insert(Entry(text: candidate, engineIndex: -1), at: promote ? 0 : 1)
          }
        }
      }
      let terms = prefs.terms[raw] ?? []
      for word in terms where !word.utf8.allSatisfy({ $0 < 128 }) {
        let active =
          remaining > 0 && expires > ProcessInfo.processInfo.systemUptime
          && topic == RimeRuntime.topics.domain[word]
        let common = RimeRuntime.topics.common[raw] ?? []
        if active {
          items.removeAll { $0.text == word }
          items.insert(Entry(text: word, engineIndex: -1), at: 0)
        } else {
          // Domain terms are alternatives, never unconditional replacements.
          if items.first?.text == word,
            let j = items.firstIndex(where: { common.contains($0.text) })
          {
            items.insert(items.remove(at: j), at: 0)
          }
          if !items.contains(where: { $0.text == word }) {
            items.insert(Entry(text: word, engineIndex: -1), at: min(1, items.count))
          }
        }
      }
      // Any command/identifier can survive even when it has no dictionary entry.
      let coversInput = items.contains { $0.text.count * 2 >= raw.count }
      let knownLatin = terms.contains(raw)
      if raw.count >= 2 && (!coversInput || knownLatin || literal != raw) {
        let preferRaw = !coversInput || (knownLatin && (raw.count > 2 || literal != raw))
        items.insert(Entry(text: literal, engineIndex: -1), at: preferRaw ? 0 : min(1, items.count))
      }
      if literal == raw, let first = items.first?.text {
        let exact = prefs.preferred(raw)
        if let word = exact ?? prefs.embedded(raw, in: first, readings: RimeRuntime.readings),
          !word.utf8.allSatisfy({ $0 < 128 }), word != first
        {
          let remembered =
            items.first(where: { $0.text == word }) ?? Entry(text: word, engineIndex: -1)
          items.removeAll { $0.text == word }
          items.insert(remembered, at: exact != nil && prefs.leads(raw) ? 0 : min(1, items.count))
        }
      }
    }
    let mark = fh_mark(record).map(String.init(cString:)) ?? raw
    pool = items
    hasMore = fh_more(record)
    frame = Frame(
      raw: literal, marked: partial ? mark : literal,
      items: Array(items.prefix(pageSize)), hasNext: items.count > pageSize || hasMore)
    return Effect(text: commit)
  }
  private func finishLiteral() -> Effect {
    let text = partial ? frame.marked : literal
    clear()
    note(text)
    return Effect(text: text)
  }
  func select(_ position: Int) -> Effect {
    defer { if !frame.composing { caretPrefix = nil } }
    return pick(position, learn: true)
  }
  func selectVisible(_ position: Int) -> Effect {
    guard frame.visible.indices.contains(position) else { return Effect() }
    if frame.expanded {
      showPage(frame.firstRow + position / pageSize, column: position % pageSize)
    }
    return select(frame.expanded ? position % pageSize : position)
  }
  private func pick(_ position: Int, learn: Bool) -> Effect {
    guard frame.items.indices.contains(position) else { return Effect() }
    let choice = frame.items[position]
    let key = literal.lowercased()
    let wasPartial = partial
    let result: Effect
    if choice.engineIndex == -1 {
      clear()
      result = Effect(text: choice.text)
    } else {
      guard fh_pick(id, Int32(choice.engineIndex)) else { return Effect() }
      partial = true
      result = refresh()
    }
    note(result.text)
    if !result.text.isEmpty && (learn || wasPartial) { prefs.learn(key, result.text) }
    return result
  }
  private static let punctuation = [",": "，", ".": "。", "?": "？", "!": "！", ";": "；", ":": "："]
  private var chinesePunctuation: Bool {
    for c in context.reversed() {
      if c.isWhitespace || Self.punctuation.values.contains(String(c)) { continue }
      return c.unicodeScalars.first?.properties.isUnifiedIdeograph == true || c == "〇"
    }
    return false
  }
  func handle(_ key: String) -> Effect {
    defer { if !frame.composing { caretPrefix = nil } }
    if let last = literal.last, last.isNumber {
      if key == "backspace" {
        literal.removeLast()
        return refresh()
      }
      if key == "escape" {
        clear()
        return Effect()
      }
      if prefs.terms[literal.lowercased() + key] != nil {
        let match = literal + key
        clear()
        note(match)
        return Effect(text: match)
      }
      return Effect(handled: key == "return", text: finishLiteral().text)
    }
    if key.utf8.count == 1, let byte = key.lowercased().utf8.first, (97...122).contains(byte) {
      guard literal.count < 96 else { return Effect(handled: false, text: finishLiteral().text) }
      if fh_key(id, Int32(byte)) {
        literal += key
        return refresh()
      }
      return Effect(handled: false, text: finishLiteral().text)
    }
    guard frame.composing else {
      // Track only our commits and simple edits. Host snapshots are never appended to this history.
      if let full = Self.punctuation[key], chinesePunctuation {
        note(full)
        return Effect(text: full)
      }
      switch key {
      case " ", "space": note(" ")
      case "backspace":
        if !left.isEmpty { left.removeLast() }
        topic = nil
        remaining = 0
      default:
        if key.count == 1, let c = key.first, c.isPunctuation || c.isNumber {
          note(key)
        } else {
          leaveClient()
        }
      }
      return .pass
    }
    if key.count == 1, key.first?.isNumber == true, !partial, !frame.expanded,
      prefs.terms[literal.lowercased() + key] != nil
    {
      let match = literal + key
      clear()
      note(match)
      return Effect(text: match)
    }
    if key.count == 1, key.first?.isNumber == true, !partial, !frame.expanded,
      prefs.terms.keys.contains(where: { $0.hasPrefix(literal.lowercased() + key) })
    {
      literal += key
      frame = Frame(raw: literal, marked: literal)
      return Effect()
    }
    switch key {
    case "escape":
      if frame.expanded {
        showPage(0, expanded: false)
        return Effect()
      }
      clear()
      return Effect()
    case "return": return finishLiteral()
    case "backspace":
      if !fh_key(id, 0xff08) {
        clear()
        return Effect()
      }
      if !literal.isEmpty { literal.removeLast() }
      return refresh()
    case " ", "space":
      return frame.items.isEmpty
        ? finishLiteral() : pick(frame.active, learn: frame.page != 0 || frame.active != 0)
    case "1", "2", "3", "4", "5", "6", "7", "8", "9":
      if Int(key)! > frame.items.count { return Effect(handled: false, text: finishLiteral().text) }
      return select(Int(key)! - 1)
    case "-", "=", "up", "down", "pageUp", "pageDown":
      let back = key == "-" || key == "up" || key == "pageUp"
      let step = frame.expanded && (key == "pageUp" || key == "pageDown") ? Frame.rows : 1
      let row = frame.page + (back ? -step : step)
      if back && row <= 0 && key != "up" {
        showPage(0, expanded: false)
      } else if back ? frame.page > 0 : frame.hasNext {
        showPage(
          row, column: key == "up" || key == "down" ? frame.active : 0,
          shift: step > 1 ? (back ? -step : step) : 0)
      }
      return Effect()
    case "left", "right":
      let backwards = key == "left"
      let next = frame.active + (backwards ? -1 : 1)
      if frame.items.indices.contains(next) {
        frame.active = next
      } else if backwards ? frame.page > 0 : frame.hasNext {
        showPage(frame.page + (backwards ? -1 : 1))
        if backwards { frame.active = max(0, frame.items.count - 1) }
      }
      return Effect()
    default:
      if let full = Self.punctuation[key] {
        var e = handle("space")
        if frame.composing { e.text += finishLiteral().text }
        let p = chinesePunctuation ? full : key
        note(p)
        e.text += p
        return e
      }
      return Effect(handled: false, text: finishLiteral().text)
    }
  }
}

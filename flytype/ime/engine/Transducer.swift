import Foundation

/// One beam per consumed key offset. Only text states survive a changed key.
final class CursorModel {
  let checkpoint: String
  private let phrases: PhraseTable?
  private let readWords: Bool
  private let pathPrefix: Bool
  let contextLength = Int(JointContext) - 1
  let readings: [String: String]
  let names: [String: String]
  private let weights: Data
  private let endWeight: Float?
  private let edits: Data?
  private let neighbors: [String]
  private let ids: [Character: Int32]
  private let tokens: [String]
  private let choices: [String: [Int32]]
  private let english: [String: Float]
  private let englishParts: [String: Float]
  private let state: OpaquePointer
  private var cached: [String: Int32] = [:]
  private var occupants = [String]()
  private var nextSlot = 0
  #if JOINT_PROFILE
  // Count reappearing prefixes that have already been evicted.
  private var seenPrefixes = Set<String>()
  #endif
  private var context: [Int32] = []
  #if SEARCH_TRACE
  // Prefixes expanded in the most recent search. The model never sees labels.
  var branches: [String: String]?
  #endif

  private struct Config: Decodable {
    let model: String?
    let wordReader: Bool?
    let pathPrefix: Bool?
    let bits: Int32?
    let layers: Int32?
    let width: Int32?
    let blocks: Int32?
    let endWeight: Float?
    let neighbors: [String]?
    let tokens: [String]
    let readings: [String: String]
    let english: [String: Float]
    let englishParts: [String: Float]?
    let names: [String: String]?
  }
  struct Prediction {
    var sentences: [Entry] = []
    var first: [Entry] = []
    var leading: [Entry] = []
  }
  private struct Path {
    var text = ""
    var parent: Int32 = -1
    var token: Int32 = 0
    var score: Float = 0
    var ending: Float = 0
    var final: Float { score + ending }
  }

  init(at root: URL) throws {
    let decoder = JSONDecoder()
    let cfg = try decoder.decode(Config.self, from: Data(contentsOf: root.appendingPathComponent("joint.json")))
    checkpoint = cfg.model ?? "transduce-adapt"
    let bits = cfg.bits ?? 32, layers = cfg.layers ?? 8, width = cfg.width ?? 256, blocks = cfg.blocks ?? 4
    readWords = cfg.wordReader == true
    pathPrefix = cfg.pathPrefix == true
    if readWords {
      guard checkpoint == "transduce-phrases-context-joint-qat", width == 384, bits == 4
      else { throw CocoaError(.fileReadCorruptFile) }
    }
    phrases = checkpoint.hasPrefix("transduce-phrases")
      ? try PhraseTable(root: root, width: width, readWords: readWords) : nil
    tokens = cfg.tokens
    english = cfg.english
    englishParts = cfg.englishParts ?? [:]
    names = cfg.names ?? [:]
    endWeight = cfg.endWeight
    neighbors = cfg.neighbors ?? []
    if !neighbors.isEmpty {
      let editData = try Data(contentsOf: root.appendingPathComponent("edits.bin"), options: .mappedIfSafe)
      guard neighbors.count == 26, editData.count == key_edit_bytes() else { throw CocoaError(.fileReadCorruptFile) }
      edits = editData
    } else {
      edits = nil
    }
    let dict = Dictionary(uniqueKeysWithValues: cfg.tokens.enumerated().dropFirst(3).map {
      (Character($0.element), Int32($0.offset))
    })
    ids = dict
    var choices = cfg.readings.mapValues { [Int32(0)] + $0.compactMap { dict[$0] } }
    for (alias, code) in Xiaohe.aliases { choices[alias] = choices[code] }
    self.choices = choices
    readings = try decoder.decode([String: String].self,
      from: Data(contentsOf: root.appendingPathComponent("readings.json")))
    weights = try Data(contentsOf: root.appendingPathComponent("joint.bin"), options: .mappedIfSafe)
    let endBytes = endWeight == nil ? 0 : word_end_bytes(width)
    guard weights.count == joint_bytes(bits, layers, width, blocks) + endBytes, tokens.count == 7995,
          let buffer = joint_create(bits, layers, width, blocks)
    else { throw CocoaError(.fileReadCorruptFile) }
    state = buffer
  }

  deinit { joint_destroy(state) }

  private func clearPrefixes() {
    cached.removeAll(keepingCapacity: true)
    occupants.removeAll(keepingCapacity: true)
    nextSlot = 0
    #if JOINT_PROFILE
    seenPrefixes.removeAll(keepingCapacity: true)
    #endif
  }

  // Cache each distinct causal state once. Repeating a path on every key
  // leaves space for alternatives that disappear for several keystrokes.
  private func remember(_ text: String, node: Int32) {
    if occupants.count == Int(JointCache) {
      cached.removeValue(forKey: occupants[nextSlot])
      occupants[nextSlot] = text
    } else {
      occupants.append(text)
    }
    let slot = Int32(nextSlot)
    joint_remember(state, node, slot)
    cached[text] = slot
    nextSlot = (nextSlot + 1) % Int(JointCache)
    #if JOINT_PROFILE
    seenPrefixes.insert(text)
    #endif
  }

  func reset() {
    clearPrefixes()
    context = []
    joint_reset(state)
  }

  // Feedback retains only contiguous Chinese context, never English strings.
  func modelContext(_ left: String) -> String {
    String(left.suffix(8).reversed().prefix { $0.isIdeograph }.reversed())
  }

  func knows(_ raw: String) -> Bool { english[raw.lowercased()] != nil }

  /// An alternative spelling never replaces the result for the actual keys.
  func suggestedEdit(_ raw: String, left: String) -> Entry? {
    guard let edits, (4...48).contains(raw.utf8.count), !knows(raw) else { return nil }
    var keys = Array(raw.utf8)
    func valid(_ keys: [UInt8]) -> Bool {
      stride(from: 0, to: keys.count, by: 2).allSatisfy { i in
        choices[String(decoding: keys[i..<i+2], as: UTF8.self)] != nil
      }
    }
    let missing = keys.count % 2 == 1
    guard missing || !valid(keys) else { return nil }
    var logp: Float = 0
    let action = edits.withUnsafeBytes { Int(key_edit($0.baseAddress!, keys, Int32(keys.count), &logp)) }
    let minimum = logf(0.1)
    guard action >= 0, logp >= minimum else { return nil }
    let pos = action / 52, letter = UInt8(97 + action % 26)
    if missing {
      guard action % 52 < 26, pos >= 2, pos % 2 == 0, pos + 2 < keys.count else { return nil }
      keys.insert(letter, at: pos+1)
    } else {
      guard action % 52 >= 26, neighbors[Int(keys[pos]-97)].utf8.contains(letter) else { return nil }
      keys[pos] = letter
    }
    guard valid(keys) else { return nil }
    let fixed = String(decoding: keys, as: UTF8.self)
    guard let alt = decode(fixed, left: left, minimum: minimum - logp).sentences.first,
          let score = alt.score,
          alt.text.allSatisfy({ $0.isIdeograph }), logp + score.base >= minimum else { return nil }
    return Entry(text: alt.text, engineIndex: raw.utf8.count,
                 score: CandidateScore(raw: score.raw, base: score.base + logp), correctedKeys: fixed)
  }

  // An identifier can be two familiar components surrounded by Chinese.
  // Leave intact a known word followed by legal Chinese, including a final
  // half syllable. The model still decides when to copy or switch back.
  func identifierHint(_ raw: [UInt8]) -> (offset: Int, end: Int, frequency: Float)? {
    guard !englishParts.isEmpty, raw.count >= 6 else { return nil }
    func han(_ from: Int) -> Bool {
      for i in stride(from: from, to: raw.count, by: 2) {
        if choices[String(decoding: raw[i..<min(i+2, raw.count)], as: UTF8.self)] == nil { return false }
      }
      return true
    }
    if han(0) { return nil }
    var best: (offset: Int, end: Int, frequency: Float)?
    for start in stride(from: 0, through: raw.count-3, by: 2) {
      if start > 0 && choices[String(decoding: raw[start-2..<start], as: UTF8.self)] == nil { break }
      for end in start+3...min(start+24, raw.count) {
        let first = String(decoding: raw[start..<end], as: UTF8.self)
        if english[first] != nil && han(end) { return nil }
        guard end <= raw.count-3, let a = english[first] ?? englishParts[first] else { continue }
        // Prefer a longer identifier. Break ties by the less frequent component.
        let shortest = readWords ? end+3 : raw.count
        for stop in stride(from: min(start+24, raw.count), through: shortest, by: -1) {
          let second = String(decoding: raw[end..<stop], as: UTF8.self)
          guard let b = english[second] ?? englishParts[second], han(stop) else { continue }
          let frequency = min(a, b)
          if let hit = best, (hit.end-hit.offset, hit.frequency) >= (stop-start, frequency) { break }
          best = (start, stop, frequency)
          break
        }
      }
    }
    return best
  }

  private func hints(_ raw: [UInt8], start: Int) -> [Float] {
    var features = [Float](repeating: 0, count: 5*(start+raw.count))
    let joined = identifierHint(raw)
    for i in raw.indices {
      let end = min(raw.count, i+24)
      if end-i < 3 { break }
      for stop in stride(from: end, through: i+3, by: -1) {
        let extra = joined?.offset == i && stop == joined?.end ? joined?.frequency : nil
        guard let freq = extra ?? english[String(decoding: raw[i..<stop], as: UTF8.self)] else { continue }
        let length = Float(stop-i)/8
        for j in i..<stop {
          let p = (start+j)*5
          if length < features[p+1] || (length == features[p+1] && freq <= features[p+2]) { continue }
          features[p] = Float(j-i)/8
          features[p+1] = length
          features[p+2] = freq
          features[p+3] = j == i ? 1 : 0
          features[p+4] = j == stop-1 ? 1 : 0
        }
        break
      }
    }
    return features
  }

  func decode(_ raw: String, left: String, personal: [String: Float] = [:],
              store: PersonalLexicon? = nil, minimum: Float = -.infinity) -> Prediction {
    guard !raw.isEmpty else { return Prediction() }
    // Leave a right margin on unusually long compositions. A chunk can
    // end after a letter or a complete Han syllable, never halfway through it.
    // Public Chinese windows contain up to 24 syllables. Beyond that,
    // replay the last four syllables and condition on eight committed symbols.
    if raw.utf8.count > JointMaxKeys {
      var rest = raw, committed = ""
      var result = Prediction()
      while rest.utf8.count > JointMaxKeys {
        let part = decode(String(rest.prefix(Int(JointMaxKeys))), left: String((left+committed).suffix(8)), store: store)
        guard let best = part.sentences.first else { return Prediction() }
        if committed.isEmpty { result.first = part.first }
        var used = 0
        for c in best.text {
          used += c.isASCII ? 1 : 2
          committed.append(c)
          if used >= 40 { break }
        }
        rest.removeFirst(used)
      }
      result.sentences = decode(rest, left: String((left+committed).suffix(8)), store: store).sentences.map {
        Entry(text: committed+$0.text, engineIndex: raw.count)
      }
      result.leading = Array(result.sentences.prefix(2))
      return result
    }
    return weights.withUnsafeBytes { bytes in
      let data = bytes.baseAddress!
      let han = Xiaohe.hanKeys(raw)
      // For an alias, the first pass must still decide whether to normalize.
      let original = infer(raw, left: left, personal: personal, store: store, data: data,
                           minimum: han == raw ? minimum : -.infinity)
      // English can contain the same pairs (e.g. "readme"). Share a reading
      // only if the model resolved the entire input as Chinese.
      guard han != raw, original.sentences.first?.text.allSatisfy({ $0.isIdeograph }) == true
      else { return original }
      return infer(raw, left: left, personal: personal, store: store, data: data, minimum: minimum, spelling: han)
    }
  }

  private func infer(_ raw: String, left: String, personal: [String: Float],
                     store: PersonalLexicon?, data: UnsafeRawPointer, minimum: Float, spelling: String? = nil) -> Prediction {
    #if SEARCH_TRACE
    branches?.removeAll(keepingCapacity: true)
    #endif
    let input = Array(raw.utf8)
    // Training prefixes are contiguous text. A separator starts a new span,
    // instead of sending an unknown token and an unrelated clause to both towers.
    let span = left.unicodeScalars.suffix(contextLength).reversed().prefix {
      CharacterSet.alphanumerics.contains($0)
    }
    let prefix = span.reversed().map { ids[Character($0)] ?? 2 }
    let history: [Int32] = [1] + prefix
    let keys = raw.compactMap { ids[$0] }
    guard keys.count == input.count else { return Prediction() }
    let start = history.count
    #if JOINT_PROFILE
    let hintStart = KeyTiming.now()
    #endif
    let features = hints(Array(raw.lowercased().utf8), start: start)
    let spans = phrases?.lookup(raw, ids: ids, choices: choices, store: store)
    #if JOINT_PROFILE
    JointProfile.sample.hint += KeyTiming.ms(hintStart)
    let encodeStart = KeyTiming.now()
    #endif
    let encoded = spelling?.compactMap { ids[$0] } ?? keys
    guard joint_encode(state, data, Int32(start+keys.count), prefix + [1] + encoded, features)
    else { return Prediction() }
    #if JOINT_PROFILE
    JointProfile.sample.encoder += KeyTiming.ms(encodeStart)
    #endif
    if history != context {
      clearPrefixes()
      let parents = history.indices.map { Int32($0-1) }
      #if JOINT_PROFILE
      let prefillStart = KeyTiming.now()
      #endif
      guard joint_history(state, data, 0, Int32(start), history, parents,
                          [Int32](repeating: -1, count: start)) else { return Prediction() }
      #if JOINT_PROFILE
      JointProfile.sample.history += KeyTiming.ms(prefillStart)
      #endif
      context = history
    }
    // A full syllable often revives a path that disappeared on the first key.
    // Only the causal text state is reusable. Scores and lexical evidence change.
    var beams = [[Path]](repeating: [], count: input.count+1)
    beams[0] = [Path()]
    var result = Prediction()
    for off in input.indices {
      let at = start+off
      let end = min(off+2, input.count)
      let code = String(decoding: input[off..<end], as: UTF8.self)
      let legal = choices[code] ?? [0]
      let n = legal.count
      // A Han action can already be one key ahead of a literal path. Compare
      // both offsets before spending a text-model step on a distant alternative.
      let paths = beams[off].sorted { $0.score > $1.score }.prefix(Int(JointBeam))
      guard let current = paths.first else { continue }
      let best = beams[off+1].reduce(current.score) { max($0, $1.score) }
      // Both the remaining actions and the word end add log probabilities.
      // An edit below its acceptance threshold can never qualify later.
      let cutoff = max(best - 7, minimum)
      let live = paths.prefix { $0.score >= cutoff }
      if live.isEmpty { continue }
      let count = Int32(live.count)
      let base: Int32
      if off == 0 {
        base = Int32(start-1)
      } else {
        base = Int32(Int(JointContext) + (off-1) * Int(JointBeam))
        #if JOINT_PROFILE
        let historyStart = KeyTiming.now()
        #endif
        let reuse = live.map { cached[$0.text] ?? -1 }
        guard joint_history(state, data, base, count, live.map(\.token), live.map(\.parent), reuse)
        else { return Prediction() }
        #if JOINT_PROFILE
        let misses = zip(live, reuse).filter { $0.1 < 0 }
        let evicted = misses.filter { seenPrefixes.contains($0.0.text) }.count
        JointProfile.sample.requested += live.count
        JointProfile.sample.reused += live.count - misses.count
        JointProfile.sample.older += evicted
        if !misses.isEmpty {
          JointProfile.sample.textSteps += 1
          if misses.count == evicted { JointProfile.sample.skippable += 1 }
        }
        #endif
        // All hits have been copied into the live beam before any eviction.
        for i in reuse.indices where reuse[i] < 0 {
          remember(live[i].text, node: base + Int32(i))
        }
        #if JOINT_PROFILE
        JointProfile.sample.history += KeyTiming.ms(historyStart)
        #endif
      }
      var scores = [Float](repeating: 0, count: live.count*n)
      #if JOINT_PROFILE
      let scoreStart = KeyTiming.now()
      #endif
      guard joint_scores(state, data, Int32(at), keys[off], base, count, legal, Int32(n), &scores)
      else { return Prediction() }
      if let phrases, let spans, !spans[off].isEmpty {
        guard phrases.score(spans[off], paths: live.map(\.text), state: state, data: data,
                            at: at, offset: off, base: base, choices: n, scores: &scores) else { return Prediction() }
      }
      #if JOINT_PROFILE
      JointProfile.sample.joint += KeyTiming.ms(scoreStart)
      #endif
      for (i, path) in live.enumerated() {
        let node = base + Int32(i)
        let shift = i*n
        beams[off+1].append(Path(text: path.text+tokens[Int(keys[off])], parent: node,
                                  token: keys[off], score: path.score+scores[shift]))
        let ranked = (1..<n).sorted { scores[shift+$0] > scores[shift+$1] }
        #if SEARCH_TRACE
        branches?[path.text] = ranked.prefix(Int(JointBeam)).map { tokens[Int(legal[$0])] }.joined()
        #endif
        if off == 0 {
          result.first = ranked.map { Entry(text: tokens[Int(legal[$0])], engineIndex: end) }
        }
        for j in ranked.prefix(Int(JointBeam)) {
          beams[end].append(Path(text: path.text+tokens[Int(legal[j])], parent: node,
                                 token: legal[j], score: path.score+scores[shift+j]))
        }
      }
    }
    var finals = beams[input.count].sorted { $0.score > $1.score }.prefix(Int(JointBeam))
    if let endWeight {
      for i in finals.indices where finals[i].text.last?.isIdeograph == true {
        let path = finals[i]
        finals[i].ending = endWeight * word_end_logp(state, data, path.parent, path.token)
      }
      finals.sort { $0.final > $1.final }
    }
    result.sentences = finals.map { path in
      Entry(text: path.text, engineIndex: input.count,
            score: CandidateScore(raw: path.score, base: path.final,
                                  personal: phrases == nil ? (personal[path.text] ?? 0) : 0))
    }
    result.sentences.sort { $0.score!.precedes($1.score!) }
    result.leading = Array(result.sentences.prefix(input.count > 4 ? 2 : 3))
    // Keep a learned conversion accessible even when its path fell out of the beam.
    if let learned = personal.filter({ item in !finals.contains { $0.text == item.key } })
        .max(by: { $0.value < $1.value }) {
      result.leading.insert(Entry(text: learned.key, engineIndex: input.count,
        score: CandidateScore(raw: nil, base: finals.last!.final, personal: learned.value,
                              personalOnly: true)), at: 1)
    }
    if pathPrefix, let best = result.sentences.first, best.text.count > 2, let score = best.score?.raw {
      // Every prefix of the winner survived its own expansion. Read the
      // cumulative probabilities before later pruning erased alternatives.
      // A length-n prefix is useful when it is right but the full path is
      // wrong. It saves n-1 characters over falling back to the first one.
      var spare = Frame.rowWidth - Frame.cellWidth(best)
      for entry in result.leading.dropFirst() {
        let width = Frame.cellWidth(entry)
        if width <= spare { spare -= width }
      }
      let full = expf(score)
      var visible: Entry?, fallback: Entry?
      var visibleGain: Float = 0, gain: Float = 0
      var text = "", used = 0
      for c in best.text.dropLast() {
        text.append(c)
        used += c.isASCII ? 1 : 2
        guard text.count >= 2, !c.isASCII, used < input.count,
              let path = beams[used].first(where: { $0.text == text }) else { continue }
        let mass = expf(path.score)
        let value = (mass-full)*Float(text.count-1)
        guard value > visibleGain else { continue }
        let boundary = CandidateScore.Boundary(mass: mass, next: nil, full: full)
        let candidate = Entry(text: text, engineIndex: used,
          score: CandidateScore(raw: nil, base: path.score, boundary: boundary))
        if value > gain { fallback = candidate; gain = value }
        if Frame.cellWidth(candidate) <= spare {
          visible = candidate
          visibleGain = value
        }
      }
      if let prefix = visible ?? fallback { result.leading.append(prefix) }
    } else if let best = result.sentences.first, best.text.count > 2 {
      // A prefix must end at a real output boundary. Use agreement across
      // complete paths to select a useful cut, keeping Space on the full path.
      let top = finals.first!.final
      let total = finals.reduce(Float.zero) { $0 + expf($1.final-top) }
      var used = 0, chosen: Entry?, gain: Float = 0
      var text = ""
      for c in best.text.dropLast() {
        text.append(c)
        used += c.isASCII ? 1 : 2
        guard text.count >= 2, !c.isASCII, used < input.count else { continue }
        let mass = finals.reduce(Float.zero) { $0 + ($1.text.hasPrefix(text) ? expf($1.final-top) : 0) } / total
        let next = finals.reduce(Float.zero) { $0 + ($1.text.hasPrefix(best.text.prefix(text.count+1)) ? expf($1.final-top) : 0) } / total
        let value = (mass-next)*Float(text.count)
        if value > gain {
          gain = value
          let boundary = CandidateScore.Boundary(mass: mass, next: next, full: nil)
          chosen = Entry(text: text, engineIndex: used,
                         score: CandidateScore(raw: nil, base: top, boundary: boundary))
        }
      }
      if let chosen { result.leading.append(chosen) }
    }
    return result
  }
}

/// Only keys retrieve a term. A continuation additionally needs its own path's prefix.
private final class PhraseTable {
  struct Evidence {
    let prefix: String
    let features: [Float]
  }
  struct Matches {
    var local: [Evidence] = []
    var words: [(prefix: String, word: JointWord)] = []
    var memories: [(prefix: String, word: JointWord)] = []
    var isEmpty: Bool { local.isEmpty && words.isEmpty && memories.isEmpty }
  }
  private struct Term {
    let word: String
    let count: Int
  }
  private var groups: [String: [Term]] = [:]
  let weights: Data

  private let wordReader: Data?

  init(root: URL, width: Int32, readWords: Bool) throws {
    if readWords {
      let data = try Data(contentsOf: root.appendingPathComponent("word.bin"), options: .mappedIfSafe)
      guard data.count == word_reader_bytes() else { throw CocoaError(.fileReadCorruptFile) }
      wordReader = data
    } else {
      wordReader = nil
    }
    weights = try Data(contentsOf: root.appendingPathComponent("phrases.bin"))
    guard weights.count == phrase_bytes(width) else { throw CocoaError(.fileReadCorruptFile) }
    let data = try String(contentsOf: root.appendingPathComponent("public.tsv"), encoding: .utf8)
    for line in data.split(separator: "\n") {
      let fields = line.split(separator: "\t")
      guard fields.count == 3, let n = Int(fields[2]), n > 0,
            (2...4).contains(fields[1].count), fields[0].count == 2 * fields[1].count else {
        throw CocoaError(.fileReadCorruptFile)
      }
      let entry = Term(word: String(fields[1]), count: n)
      groups[String(fields[0]), default: []].append(entry)
      groups[String(fields[0].dropLast()), default: []].append(entry)
    }
    for key in groups.keys where groups[key]!.count > 1 {
      groups[key]!.sort { ($0.count, $0.word) > ($1.count, $1.word) }
      if groups[key]!.count > 8 { groups[key]!.removeSubrange(8...) }
    }
  }

  func lookup(_ raw: String, ids: [Character: Int32], choices: [String: [Int32]],
              store: PersonalLexicon?) -> [Matches] {
    let input = Array(raw.utf8)
    var result = [Matches](repeating: Matches(), count: input.count)
    guard input.count >= 3 else { return result }
    let personal = store?.hasTerms == true
    let now = Date()
    for start in 0...(input.count-3) {
      var wordCount = 0
      let span = Xiaohe.hanKeys(String(decoding: input[start...].prefix(personal ? 24 : 8), as: UTF8.self))
      for size in stride(from: personal ? 24 : 8, through: 4, by: -2) {
        guard start+size <= input.count+1 else { continue }
        let code = String(span.prefix(size))
        func add(_ word: String, _ count: Int, _ top: Int, _ strength: Float) {
          let n = word.count
          guard 2*n == size else { return }
          let memory = strength > 0
          if wordReader != nil && !memory && wordCount >= JointPublicWords { return }
          var slots: [Int] = [], tokens: [Int32] = []
          for (i, c) in word.enumerated() {
            let offset = start + 2*i
            let key = String(decoding: input[offset..<min(offset+2,input.count)], as: UTF8.self)
            guard let id = ids[c], let index = choices[key]?.firstIndex(of: id) else { return }
            slots.append(index)
            tokens.append(id)
          }
          if wordReader != nil && n <= 4 {
            // A confirmed spelling may also occur in the public dictionary.
            let items = groups[code]
            let known = memory ? items?.first(where: { $0.word == word })?.count : count
            let frequency = log1pf(Float(known ?? 0))/5
            let relative = known == nil ? 0 : frequency - log1pf(Float(items?.first?.count ?? top))/5
            tokens += Array(repeating: 0, count: 4-n)
            var item = JointWord(slot: 0, length: Int32(n), step: 0,
              tokens: (tokens[0], tokens[1], tokens[2], tokens[3]), frequency: frequency,
              relative: relative, strength: strength, half: code.count%2 == 1,
              final: start+code.count == input.count)
            if !memory { wordCount += 1 }
            for i in slots.indices {
              item.slot = Int32(slots[i])
              item.step = Int32(i)
              let hit = (String(word.prefix(i)), item)
              if memory { result[start+2*i].memories.append(hit) }
              else { result[start+2*i].words.append(hit) }
            }
            return
          }
          // The W2 scorer also handles personal phrases longer than four characters.
          let freq = log1pf(Float(count))/5
          for i in slots.indices {
            let f: [Float] = [Float(slots[i]), freq, freq-log1pf(Float(top))/5, strength,
                              i == 0 ? 1 : 0, i == n-1 ? 1 : 0, Float(code.count%2),
                              Float(min(n,4))/4, Float(i)/Float(n-1)]
            result[start+2*i].local.append(Evidence(prefix: String(word.prefix(i)), features: f))
          }
        }
        if size <= 8, let items = groups[code], let top = items.first {
          for term in items { add(term.word, term.count, top.count, 0) }
        }
        if personal, let store {
          for (word, value) in store.bonuses(code, at: now).sorted(by: { $0.key < $1.key }) {
            add(word, 0, 0, value / 3.2)
          }
        }
      }
    }
    return result
  }

  func score(_ matches: Matches, paths: [String], state: OpaquePointer, data: UnsafeRawPointer,
             at: Int, offset: Int, base: Int32, choices: Int, scores: inout [Float]) -> Bool {
    if !matches.local.isEmpty,
       !localScore(matches.local, paths: paths, state: state, at: at, base: base,
                   choices: choices, scores: &scores) { return false }
    guard let wordReader, !matches.words.isEmpty || !matches.memories.isEmpty else { return true }
    var items = [JointWord](repeating: JointWord(), count: paths.count*Int(JointWords))
    var active = false
    for (i, path) in paths.enumerated() {
      let start = i*Int(JointWords)
      var cursor = start
      for hit in matches.words where hit.prefix.isEmpty || path.hasSuffix(hit.prefix) {
        items[cursor] = hit.word
        cursor += 1
        if cursor == start+Int(JointPublicWords) { break }
      }
      if !matches.memories.isEmpty {
        let found = matches.memories.filter { $0.prefix.isEmpty || path.hasSuffix($0.prefix) }
        for hit in found.sorted(by: { $0.word.strength > $1.word.strength }).prefix(Int(JointMemories)) {
          items[cursor] = hit.word
          cursor += 1
        }
      }
      if cursor > start { active = true }
    }
    guard active else { return true }
    return wordReader.withUnsafeBytes {
      word_scores(state, data, $0.baseAddress!, items, Int32(at), Int32(offset), base,
                  Int32(paths.count), Int32(choices), &scores)
    }
  }

  private func localScore(_ matches: [Evidence], paths: [String], state: OpaquePointer,
                          at: Int, base: Int32, choices: Int, scores: inout [Float]) -> Bool {
    var items = [Float](repeating: 0, count: paths.count*90)
    for (i, path) in paths.enumerated() {
      let found = matches.filter { $0.prefix.isEmpty || path.hasSuffix($0.prefix) }
      let personal = found.filter { $0.features[3] > 0 }.sorted { $0.features[3] > $1.features[3] }
      let other = found.filter { $0.features[3] == 0 }
      var at = i*90
      for hit in personal.prefix(2) + other.prefix(8) {
        items.replaceSubrange(at..<at+9, with: hit.features)
        at += 9
      }
    }
    return weights.withUnsafeBytes {
      phrase_scores(state, $0.baseAddress!, Int32(at), base, Int32(paths.count), items,
                    Int32(choices), &scores)
    }
  }
}

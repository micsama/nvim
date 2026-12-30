import Foundation

// Sorted UTF-8 rows. Keep offsets only, without creating a dictionary of all
// phrases for every input session. A hit requires the complete current query.
private struct PhrasePrior {
  private let data: Data
  private let offsets: [Int]

  init(_ url: URL) throws {
    let bytes = try Data(contentsOf: url, options: .mappedIfSafe)
    guard bytes.last == 10 else { throw CocoaError(.fileReadCorruptFile) }
    var starts = [0]
    bytes.withUnsafeBytes { raw in
      for i in raw.indices where raw[i] == 10 { starts.append(i + 1) }
    }
    data = bytes
    offsets = starts
  }

  func lookup(_ keys: String) -> [String: Float] {
    guard keys.utf8.count >= 5 else { return [:] }
    let key = Array((keys + "\t").utf8)
    let line: String? = data.withUnsafeBytes { (raw: UnsafeRawBufferPointer) -> String? in
      var lo = 0, hi = offsets.count - 1
      while lo < hi {
        let mid = (lo + hi) / 2
        let row = raw[offsets[mid]..<(offsets[mid + 1] - 1)]
        if row.starts(with: key) { return String(decoding: row.dropFirst(key.count), as: UTF8.self) }
        if row.lexicographicallyPrecedes(key) { lo = mid + 1 } else { hi = mid }
      }
      return nil
    }
    guard let line else { return [:] }
    let fields = line.split(separator: "\t")
    guard fields.count.isMultiple(of: 2) else { return [:] }
    var weights: [String: Float] = [:]
    for i in stride(from: 0, to: fields.count, by: 2) {
      guard let p = Float(fields[i + 1]), (0...1).contains(p) else { return [:] }
      weights[String(fields[i])] = p
    }
    return weights
  }
}

/// Binary membership, no frequencies: the model decides how common a word is.
private struct CommonWords {
  // Up to six basic Han characters, 15 bits each.
  private struct Key: Hashable { var high: UInt64 = 0; var low: UInt64 = 0
    mutating func append(_ code: UInt64) {
      high = high << 15 | low >> 45
      low = (low << 15 | code) & (1 << 60 - 1)
    }
  }
  private var words: Set<Key> = []
  private static let longest = 6

  private static func code(_ unit: UInt16) -> UInt64? {
    (0x4E00...0x9FFF).contains(unit) ? UInt64(unit - 0x4E00) + 1 : nil
  }

  init(_ url: URL) throws {
    let text = try String(contentsOf: url, encoding: .utf8)
    var key = Key()
    for unit in text.utf16 {
      if unit == 10 {
        words.insert(key)
        key = Key()
      } else {
        guard let code = Self.code(unit) else { throw CocoaError(.fileReadCorruptFile) }
        key.append(code)
      }
    }
    guard !words.isEmpty, key == Key() else { throw CocoaError(.fileReadCorruptFile) }
  }

  /// Best segmentation without overlaps, counting the links inside words.
  func bonus(_ text: String) -> Float {
    let codes = text.utf16.map(Self.code)
    var best = [Int](repeating: 0, count: codes.count + 1)
    for start in codes.indices {
      best[start + 1] = max(best[start + 1], best[start])
      var key = Key()
      for end in start..<min(codes.count, start + Self.longest) {
        guard let code = codes[end] else { break }
        key.append(code)
        if end > start && best[start] + end - start > best[end + 1] && words.contains(key) {
          best[end + 1] = best[start] + end - start
        }
      }
    }
    return 0.6 * Float(best[codes.count])
  }
}

/// Each two-key syllable has one contiguous slice in the output projection.
/// A final initial uses the union of its slices, trained with that same mask.
final class CursorModel {
  private struct Bucket {
    let id: Int32
    let offset: Int32
    let chars: [Character]
  }
  private struct Global: Decodable {
    let width, heads, layers, ffn: Int
  }
  private struct Config: Decodable {
    let rank, topK: Int?
    let contextWeight: Float?
    let transformer: Global?
    let checkpoint: String
    let width, nclasses: Int32
    let dilation: [Int32]
    let table: [[String]]
    let initials: [String]
    let context_chars: String
  }
  private let config: Config
  var checkpoint: String { config.checkpoint }
  private let vocab: Int32
  let contextLength: Int
  private var scratch: [Float]
  private let weights: Data
  private let edges: [Float]
  private let prior: PhrasePrior?
  private let common: CommonWords?
  let readings: [String: String]
  private var table: [String: Bucket] = [:]
  private var context: [Character: Int32] = [:]
  init(at root: URL) throws {
    let decoder = JSONDecoder()
    weights = try Data(
      contentsOf: root.appendingPathComponent("syllables.bin"), options: .mappedIfSafe)
    readings = try decoder.decode(
      [String: String].self, from: Data(contentsOf: root.appendingPathComponent("readings.json")))
    let cfg = try decoder.decode(
      Config.self, from: Data(contentsOf: root.appendingPathComponent("syllables.json")))
    config = cfg
    prior = cfg.checkpoint.hasSuffix("-phrases")
      ? try PhrasePrior(root.appendingPathComponent("phrase-prior.tsv")) : nil
    common = cfg.checkpoint.contains("-common")
      ? try CommonWords(root.appendingPathComponent("common-words.txt")) : nil
    let rows = cfg.table
    let w = Int(cfg.width)
    let n = rows.count + cfg.initials.count + cfg.context_chars.count
    guard !rows.isEmpty, rows.allSatisfy({ $0.count == 2 }),
          (1...4096).contains(w), cfg.nclasses > 0, !cfg.dilation.isEmpty,
          cfg.dilation.allSatisfy({ $0 > 0 }) else { throw CocoaError(.fileReadCorruptFile) }
    var params = n*w + cfg.dilation.count*(3*w*w + 3*w) + Int(cfg.nclasses)*(w+1)
    if let g = cfg.transformer {
      let d = g.width, f = g.ffn
      guard (w...4096).contains(d), (1...16384).contains(f), g.heads > 0,
            d % g.heads == 0, (1...64).contains(g.layers) else { throw CocoaError(.fileReadCorruptFile) }
      params += 2*w*d + 3*d + w
      params += g.layers * (4*d*d + 2*d*f + 9*d + f)
    }
    guard weights.count == params * MemoryLayout<Float>.stride else {
      throw CocoaError(.fileReadCorruptFile)
    }
    if let rank = cfg.rank, let k = cfg.topK {
      let raw = try Data(contentsOf: root.appendingPathComponent("edges.bin"))
      guard rank > 0, k > 0, raw.count == (Int(cfg.nclasses)+w)*2*rank*4 else {
        throw CocoaError(.fileReadCorruptFile)
      }
      edges = raw.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
    } else { edges = [] }
    vocab = Int32(n)
    contextLength = cfg.dilation.reduce(0) { $0 + Int($1) }
    scratch = []
    var offset: Int32 = 0
    for (i, row) in rows.enumerated().dropFirst() {
      let k = row[0]
      table[k] = Bucket(id: Int32(i), offset: offset, chars: Array(row[1]))
      offset += Int32(row[1].count)
    }
    guard offset == cfg.nclasses else { throw CocoaError(.fileReadCorruptFile) }
    for (i,k) in cfg.initials.enumerated() {
      let group = rows.dropFirst().filter { $0[0].hasPrefix(k) }
      guard let key = group.first?.first, let start = table[key]?.offset else {
        throw CocoaError(.fileReadCorruptFile)
      }
      table[k] = Bucket(id: Int32(rows.count+i), offset: start, chars: group.flatMap { Array($0[1]) })
    }
    for (i,ch) in cfg.context_chars.enumerated() {
      context[ch] = Int32(rows.count + cfg.initials.count + i)
    }
  }
  func hasCode(_ code: String) -> Bool { table[code] != nil }
  func modelContext(_ left: String) -> String {
    String(left.suffix(contextLength).reversed().prefix { context[$0] != nil }.reversed())
  }
  struct Prediction {
    var sentences: [Entry] = []
    var first: [Entry] = []
    /// Sentences and prefixes shown before the single characters, longest first.
    var leading: [Entry] = []
  }

  private struct Node {
    let char: Character
    let unary: Float
    let incoming: [Float]
  }

  /// Keep an item only if it is likely to be the longest useful choice in the
  /// row. Sentences and prefixes compete by the same marginal probability.
  private func leadingChoices(_ sentences: [Entry], lattice: [[Node]]) -> [Entry] {
    guard lattice.count >= 2, let best = sentences.first, let score = best.score else { return [] }
    let n = lattice.count
    let temperature: Float = 1.5
    let threshold = min(0.25, 0.02 * Float(n))
    func logSum(_ values: [Float]) -> Float {
      let peak = values.max()!
      return peak + logf(values.reduce(Float(0)) { $0 + expf($1 - peak) })
    }
    var suffix = lattice.map { $0.map { $0.unary / temperature } }
    for i in (1..<n).reversed() {
      for j in lattice[i-1].indices {
        suffix[i-1][j] += logSum(lattice[i].indices.map { k in
          lattice[i][k].incoming[j] / temperature + suffix[i][k]
        })
      }
    }
    let partition = logSum(suffix[0])
    // Word bonuses reweight the complete paths, and so every prefix of them.
    // Paths outside this list are assumed to earn the average bonus. Giving
    // them none would overstate every prefix of a long sentence.
    let known = sentences.compactMap { entry -> (text: String, p: Float, bonus: Float)? in
      guard let s = entry.score, let raw = s.raw else { return nil }
      return (entry.text, expf(raw / temperature - partition), s.final - s.base)
    }
    let typical = known.reduce(0) { $0 + $1.p * $1.bonus } / max(known.reduce(0) { $0 + $1.p }, .leastNormalMagnitude)
    let boosts = known.map { (text: $0.text, extra: $0.p * (expf(($0.bonus - typical) / temperature) - 1)) }
    let total = boosts.reduce(1) { $0 + $1.extra }

    struct Choice { let entry: Entry; let count: Int; let p: Float }
    var choices: [Choice] = []
    // mass[i] is the probability that the first i characters are all correct.
    var mass: [Float] = [1]
    var raw: Float = 0
    var previous = 0
    var starts: [Float] = [0]
    for (i, ch) in best.text.enumerated() {
      let row = lattice[i]
      let matches = row.indices.filter { row[$0].char == ch }
      guard let j = matches.first else { break }
      let through = matches.map { k in
        suffix[i][k] + (i == 0 ? 0 : row[k].incoming[previous] / temperature)
      }
      mass.append(min(mass[i], expf(raw / temperature + logSum(through) - partition)))
      raw += row[j].unary + (i == 0 ? 0 : row[j].incoming[previous])
      starts.append(raw)
      previous = j
    }
    if !boosts.isEmpty {
      for i in mass.indices.dropFirst() {
        let head = best.text.prefix(i)
        mass[i] = min(mass[i-1], boosts.reduce(mass[i]) { $0 + ($1.text.hasPrefix(head) ? $1.extra : 0) } / total)
      }
    }
    if mass.count > 3 {
      for i in 2..<min(n, mass.count - 1) {
        let evidence = CandidateScore.Boundary(
          mass: mass[i], next: mass[i+1], weakest: nil, continuation: nil)
        let partial = CandidateScore(
          raw: starts[i], base: score.final + logf(mass[i]), boundary: evidence)
        choices.append(Choice(
          entry: Entry(text: String(best.text.prefix(i)), engineIndex: 2*i, score: partial),
          count: i, p: mass[i]))
      }
    }
    func probability(_ s: CandidateScore) -> Float {
      guard let raw = s.raw else { return 0 }
      return min(1, expf((raw + s.final - s.base - typical) / temperature - partition) / total)
    }
    for entry in sentences.dropFirst().enumerated().filter({ $0.offset < 7 || $0.element.score!.personal > 0 }).map(\.element) {
      choices.append(Choice(entry: entry, count: n, p: probability(entry.score!)))
    }
    var shown = [Choice(entry: best, count: n, p: probability(score))]
    // At most three items before the single characters. Similar sentences must
    // not crowd out the prefix they share, so leave one place to it.
    let limit = 3
    let sentenceLimit = n < 3 ? limit : 2
    // Terms the user picked before keep their place next to the first sentence.
    while shown.count < sentenceLimit,
          let i = choices.firstIndex(where: { $0.count == n && $0.entry.score!.personal > 0 }) {
      shown.append(choices.remove(at: i))
    }
    // Probability not already covered by a longer choice in the row.
    func gain(_ x: Choice) -> Float {
      guard x.count < n else { return x.p }
      let longer = shown.filter { $0.count > x.count && $0.entry.text.hasPrefix(x.entry.text) }
      return x.p - max(longer.filter { $0.count < n }.map(\.p).max() ?? 0,
                       longer.filter { $0.count == n }.reduce(0) { $0 + $1.p })
    }
    while shown.count < limit {
      var pick: (value: Float, index: Int)?
      for (i, x) in choices.enumerated() {
        if x.count == n && shown.filter({ $0.count == n }).count >= sentenceLimit { continue }
        let extra = gain(x)
        let base = shown.filter { $0.count < x.count && x.entry.text.hasPrefix($0.entry.text) }
          .map(\.count).max() ?? 1
        let value = extra * Float(x.count - base)
        if extra >= threshold && value > (pick?.value ?? 0) { pick = (value, i) }
      }
      guard let pick else { break }
      shown.append(choices.remove(at: pick.index))
      // A longer choice may leave an earlier, shorter prefix with little to add.
      shown = shown.filter { $0.count == n || gain($0) >= threshold }
    }
    let sentencesShown = shown.dropFirst().filter { $0.count == n }
    let prefixes = shown.filter { $0.count < n }.sorted { $0.count > $1.count }
    return ([shown[0]] + sentencesShown + prefixes).map(\.entry)
  }
  func decode(_ keys: String, left: String, personal: [String: Float] = [:]) -> Prediction {
    var prediction = Prediction()
    let bytes = Array(keys.lowercased().utf8)
    var buckets: [Bucket] = []
    for i in stride(from: 0, to: bytes.count, by: 2) {
      let k = String(decoding: bytes[i..<min(i + 2, bytes.count)], as: UTF8.self)
      guard let b = table[k] else { break }
      buckets.append(b)
    }
    guard !buckets.isEmpty else { return prediction }
    var ids = modelContext(left).compactMap { context[$0] }
    let prefix = ids.count
    ids += buckets.map(\.id)
    let sizes = buckets.map { Int32($0.chars.count) }
    let count = sizes.reduce(0, +)
    var logits = [Float](repeating: 0, count: Int(count))
    let g = config.transformer
    let w = Int(config.width), d = g?.width ?? 0
    let needed = ids.count * max(5*w, w+2*d+max(3*d,g?.ffn ?? 0))
    if scratch.count < needed { scratch = Array(repeating: 0, count: needed) }
    let offsets = buckets.map(\.offset)
    func encode(_ tokens: [Int32], _ length: Int, _ scores: inout [Float]) -> Bool {
      weights.withUnsafeBytes { raw in
        cursor_logits(
          raw.baseAddress, config.width, vocab, config.nclasses, config.dilation,
          Int32(config.dilation.count), Int32(d), Int32(g?.heads ?? 0),
          Int32(g?.layers ?? 0), Int32(g?.ffn ?? 0), &scratch, tokens, Int32(length),
          Int32(buckets.count), offsets, sizes, &scores, count)
      }
    }
    if prefix > 0, let weight = config.contextWeight, weight < 1 {
      // Preserve part of the context-free score in both the logits and the CRF gate.
      var base = logits
      guard encode(Array(ids.dropFirst(prefix)), 0, &base) else { return prediction }
      let hidden = Array(scratch.prefix(buckets.count * w))
      guard encode(ids, prefix, &logits) else { return prediction }
      for i in logits.indices { logits[i] = weight * logits[i] + (1 - weight) * base[i] }
      for i in hidden.indices {
        let j = prefix * w + i
        scratch[j] = weight * scratch[j] + (1 - weight) * hidden[i]
      }
    } else {
      guard encode(ids, prefix, &logits) else { return prediction }
    }
    typealias Path = (text: String, score: Float)
    var paths: [Path] = [("", 0)]
    var joint: [(id: Int, paths: [Path])] = []
    var lattice: [[Node]] = []
    var gates: [[Float]] = []
    var positions: [Int] = []
    let n = Int(config.nclasses)
    func transition(_ previous: Int, _ current: Int, _ gate: [Float]) -> Float {
      var score: Float = 0
      let rank = gate.count
      for r in gate.indices {
        score += edges[previous*rank+r]*gate[r]*edges[(n+current)*rank+r]
      }
      return score
    }
    var pos = 0
    let limit = buckets.count <= 4 ? 12 : 3
    let complete = buckets.count == (bytes.count + 1) / 2
    for (i, b) in buckets.enumerated() {
      positions.append(pos)
      var seen: Set<Character> = []
      let readings = b.chars.indices.sorted { logits[pos + $0] > logits[pos + $1] }
      let order = readings.filter {
        seen.insert(b.chars[$0]).inserted
      }
      if i == 0 {
        prediction.first = order.map { j in
          Entry(text: String(b.chars[j]), engineIndex: min(bytes.count, 2),
                score: CandidateScore(raw: logits[j], base: logits[j]))
        }
      }
      if !complete || buckets.count == 1 { return prediction }
      if let rank = config.rank, let k = config.topK {
        var gate = [Float](repeating: 0, count: rank)
        if i > 0 {
          // cursor_logits leaves the contextual states at the start of scratch.
          let h = (prefix+i)*w
          for j in 0..<w {
            let a = (2*n+j)*rank
            for r in 0..<rank {
              gate[r] += scratch[h-w+j]*edges[a+r] + scratch[h+j]*edges[a+w*rank+r]
            }
          }
          for r in 0..<rank { gate[r] = 1 + tanhf(gate[r]) }
        }
        gates.append(gate)
        // Future edges depend only on the last reading, so three paths per
        // reading suffice for the best three sentences.
        var nextJoint: [(Int, [Path])] = []
        var row: [Node] = []
        for index in readings.prefix(k) {
          let id = Int(b.offset) + index
          let char = String(b.chars[index])
          var best: [Path] = i == 0 ? [("", 0)] : []
          var incoming: [Float] = []
          for prev in joint {
            let edge = transition(prev.id, id, gate)
            incoming.append(edge)
            for path in prev.paths {
              let score = path.score + edge
              if best.count == 3 && score <= best[2].score { break }
              let slot = best.firstIndex { score > $0.score } ?? best.count
              best.insert((path.text, score), at: slot)
              if best.count > 3 { best.removeLast() }
            }
          }
          row.append(Node(char: b.chars[index], unary: logits[pos+index], incoming: incoming))
          nextJoint.append((id, best.map { ($0.text + char, $0.score + logits[pos+index]) }))
        }
        lattice.append(row)
        joint = nextJoint
        pos += b.chars.count
        continue
      }
      let options = order.prefix(limit)
      var next: [(text: String, score: Float)] = []
      for path in paths {
        for index in options {
          next.append((path.text + String(b.chars[index]), path.score + logits[pos + index]))
        }
      }
      paths = Array(next.sorted { $0.score > $1.score }.prefix(limit))
      pos += b.chars.count
    }
    // Score a supplied spelling even when beam search pruned it. Only the
    // final initial can have multiple readings of a character in one bucket.
    func scoreSpelling(_ word: String) -> Float? {
      guard word.count == buckets.count else { return nil }
      var total: Float = 0
      var previous = 0
      for (i, ch) in word.enumerated() {
        let bucket = buckets[i]
        var best: (Float, Int)?
        for j in bucket.chars.indices where bucket.chars[j] == ch {
          let id = Int(bucket.offset) + j
          let edge = i == 0 || gates.isEmpty ? 0 : transition(previous, id, gates[i])
          let score = total + edge + logits[positions[i]+j]
          if score > (best?.0 ?? -.infinity) { best = (score, id) }
        }
        guard let best else { return nil }
        (total, previous) = best
      }
      return total
    }

    let phrases = prior?.lookup(keys.lowercased()) ?? [:]
    let generated = joint.isEmpty ? paths : joint.flatMap(\.paths)
    var raw: [String: Float] = [:]
    var words: [String] = []
    for path in generated {
      if raw[path.text] == nil { words.append(path.text) }
      raw[path.text] = max(raw[path.text] ?? -.infinity, path.score)
    }
    let supplied = Set(phrases.keys).union(personal.keys).subtracting(raw.keys)
    for word in supplied.sorted() {
      raw[word] = scoreSpelling(word)
      words.append(word)
    }
    // A private suggestion must not change the baseline of other candidates.
    let best = raw.compactMap { word, value in
      supplied.contains(word) && phrases[word] == nil ? nil : value
    }.max() ?? 0
    let span: Float = prefix == 0 ? 2.4 : 4.5
    let phraseWeight: Float = bytes.count.isMultiple(of: 2) ? 2.8 : 2.3
    // Normalize gaps smoothly so a rare spelling can compete. Keep the
    // original score, including nil for characters outside the output table.
    prediction.sentences = words.map { word in
      let base = raw[word].map { value in
        let gap = value - best
        let x = gap / span
        return gap / sqrtf(1 + x*x)
      } ?? -span
      let score = CandidateScore(
        raw: raw[word], base: base, phrase: phraseWeight * (phrases[word] ?? 0),
        common: common?.bonus(word) ?? 0,
        personal: personal[word] ?? 0, personalOnly: supplied.contains(word) && phrases[word] == nil)
      return Entry(text: word, engineIndex: bytes.count, score: score)
    }
    prediction.sentences.sort { $0.score!.precedes($1.score!) }
    prediction.leading = leadingChoices(prediction.sentences, lattice: lattice)
    return prediction
  }
}

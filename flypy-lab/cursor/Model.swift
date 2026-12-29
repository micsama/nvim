import Foundation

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
  func decode(_ keys: String, left: String) -> (sentences: [String], first: [String]) {
    let bytes = Array(keys.lowercased().utf8)
    var buckets: [Bucket] = []
    for i in stride(from: 0, to: bytes.count, by: 2) {
      let k = String(decoding: bytes[i..<min(i + 2, bytes.count)], as: UTF8.self)
      guard let b = table[k], buckets.count < 24 else { break }
      buckets.append(b)
    }
    guard !buckets.isEmpty else { return ([], []) }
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
    let ok = weights.withUnsafeBytes { raw in
      cursor_logits(
        raw.baseAddress, config.width, vocab, config.nclasses, config.dilation,
        Int32(config.dilation.count), Int32(d), Int32(g?.heads ?? 0),
        Int32(g?.layers ?? 0), Int32(g?.ffn ?? 0), &scratch, ids, Int32(prefix), Int32(buckets.count), buckets.map(\.offset),
        sizes, &logits, count)
    }
    guard ok else { return ([], []) }
    typealias Path = (text: String, score: Float)
    var paths: [Path] = [("", 0)]
    var first: [String] = []
    var joint: [(id: Int, paths: [Path])] = []
    var pos = 0
    let limit = buckets.count <= 4 ? 12 : 3
    let complete = buckets.count == (bytes.count + 1) / 2
    for (i, b) in buckets.enumerated() {
      var seen: Set<Character> = []
      let readings = b.chars.indices.sorted { logits[pos + $0] > logits[pos + $1] }
      let order = readings.filter {
        seen.insert(b.chars[$0]).inserted
      }
      if i == 0 { first = order.map { String(b.chars[$0]) } }
      if !complete || buckets.count == 1 { return ([], first) }
      if let rank = config.rank, let k = config.topK {
        let n = Int(config.nclasses)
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
        // Future edges depend only on the last reading, so three paths per
        // reading suffice for the best three sentences.
        var nextJoint: [(Int, [Path])] = []
        for index in readings.prefix(k) {
          let id = Int(b.offset) + index
          let char = String(b.chars[index])
          var best: [Path] = i == 0 ? [("", 0)] : []
          for prev in joint {
            var edge: Float = 0
            for r in 0..<rank {
              edge += edges[prev.id*rank+r]*gate[r]*edges[(n+id)*rank+r]
            }
            for path in prev.paths {
              let score = path.score + edge
              if best.count == 3 && score <= best[2].score { break }
              let slot = best.firstIndex { score > $0.score } ?? best.count
              best.insert((path.text, score), at: slot)
              if best.count > 3 { best.removeLast() }
            }
          }
          nextJoint.append((id, best.map { ($0.text + char, $0.score + logits[pos+index]) }))
        }
        joint = nextJoint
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
    var sentences = paths.map(\.text)
    if !joint.isEmpty {
      var preferred: [String] = []
      let ranked = joint.flatMap(\.paths).sorted { $0.score > $1.score }
      for path in ranked where !preferred.contains(path.text) {
        preferred.append(path.text)
        if preferred.count == 3 { break }
      }
      sentences = preferred + sentences.filter { !preferred.contains($0) }
    }
    return (sentences, first)
  }
}

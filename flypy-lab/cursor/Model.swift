import Foundation

/// Each two-key syllable has one contiguous slice in the output projection.
/// A final initial uses the union of its slices, trained with that same mask.
final class CursorModel {
  private struct Bucket {
    let id: Int32
    let offset: Int32
    let chars: [Character]
  }
  private let weights: Data
  let readings: [String: String]
  private var table: [String: Bucket] = [:]
  private var context: [Character: Int32] = [:]
  init(at root: URL) throws {
    let decoder = JSONDecoder()
    weights = try Data(
      contentsOf: root.appendingPathComponent("syllables.bin"), options: .mappedIfSafe)
    readings = try decoder.decode(
      [String: String].self, from: Data(contentsOf: root.appendingPathComponent("readings.json")))
    let rows = try decoder.decode(
      [[String]].self, from: Data(contentsOf: root.appendingPathComponent("syllables.json")))
    guard rows.count == 5387, rows.allSatisfy({ $0.count == 2 }), weights.count == 1_547_257 * 4
    else { throw CocoaError(.fileReadCorruptFile) }
    var offset: Int32 = 0
    for (i, row) in rows.enumerated().dropFirst() {
      let k = row[0]
      if i < 404 {
        table[k] = Bucket(id: Int32(i), offset: offset, chars: Array(row[1]))
        offset += Int32(row[1].count)
      } else if i < 430 {
        let group = rows[1..<404].filter { $0[0].hasPrefix(k) }
        guard let key = group.first?.first, let start = table[key]?.offset else {
          throw CocoaError(.fileReadCorruptFile)
        }
        table[k] = Bucket(id: Int32(i), offset: start, chars: group.flatMap { Array($0[1]) })
      } else if let ch = k.first {
        context[ch] = Int32(i)
      }
    }
    guard offset == 5113 else { throw CocoaError(.fileReadCorruptFile) }
  }
  func modelContext(_ left: String) -> String {
    String(left.suffix(8).reversed().prefix { context[$0] != nil }.reversed())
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
    let ok = weights.withUnsafeBytes { raw in
      cursor_logits(
        raw.baseAddress, raw.count, ids, Int32(prefix), Int32(buckets.count), buckets.map(\.offset),
        sizes, &logits, count)
    }
    guard ok else { return ([], []) }
    var paths: [(text: String, score: Float)] = [("", 0)]
    var first: [String] = []
    var pos = 0
    let limit = buckets.count <= 4 ? 12 : 3
    let complete = buckets.count == (bytes.count + 1) / 2
    for (i, b) in buckets.enumerated() {
      var seen: Set<Character> = []
      let order = b.chars.indices.sorted { logits[pos + $0] > logits[pos + $1] }.filter {
        seen.insert(b.chars[$0]).inserted
      }
      if i == 0 { first = order.map { String(b.chars[$0]) } }
      if !complete || buckets.count == 1 { return ([], first) }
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
    return (paths.map(\.text), first)
  }
}

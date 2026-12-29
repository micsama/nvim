import Foundation

final class ContextScorer {
  private let model: Data
  private let vocabulary: [String: Int32]
  init?(at root: URL) {
    guard
      let data = try? Data(
        contentsOf: root.appendingPathComponent("encoder.bin"), options: .mappedIfSafe),
      data.count == 34_754_080,
      let tokens = try? Data(contentsOf: root.appendingPathComponent("tokens.json")),
      let vocab = try? JSONDecoder().decode([String: Int32].self, from: tokens)
    else { return nil }
    model = data
    vocabulary = vocab
  }
  func scores(_ left: String, _ candidates: [String]) -> [Float]? {
    guard !left.isEmpty, (2...16).contains(candidates.count),
      let width = candidates.first?.count, (1...2).contains(width),
      candidates.allSatisfy({ $0.count == width })
    else { return nil }
    let context = left.suffix(20).map { vocabulary[String($0)] ?? 100 }
    let ids = candidates.flatMap { $0.compactMap { vocabulary[String($0)] } }
    guard ids.count == width * candidates.count else { return nil }
    var result = [Float](repeating: 0, count: candidates.count)
    let ok = model.withUnsafeBytes { raw in
      fh_score(
        raw.baseAddress, raw.count, context, Int32(context.count), ids, Int32(candidates.count),
        Int32(width), &result)
    }
    return ok && result.allSatisfy({ $0.isFinite }) ? result : nil
  }

  // Rime's first match is a useful prior. Later matches need progressively stronger evidence.
  func best(_ left: String, _ words: [String]) -> Int {
    guard let values = scores(left, words) else { return 0 }
    let fused = values.enumerated().map { $0.element - log(Float(1 + $0.offset)) }
    return fused.indices.max(by: { fused[$0] < fused[$1] }) ?? 0
  }
}

// No Python or GPU initialization on the hot path.
final class SentenceDecoder {
  private struct Bucket {
    var id: Int32
    var start: Int32
    var chars: [Character]
  }
  private let weights: Data
  private var table: [UInt16: Bucket] = [:]
  private static func code(_ a: UInt8, _ b: UInt8) -> UInt16 { UInt16(a) << 8 | UInt16(b) }
  init?(at root: URL) {
    guard
      let data = try? Data(
        contentsOf: root.appendingPathComponent("syllables.bin"), options: .mappedIfSafe),
      data.count == 909433 * 4,
      let metadata = try? Data(contentsOf: root.appendingPathComponent("syllables.json")),
      let rows = try? JSONDecoder().decode([[String]].self, from: metadata), rows.count == 404,
      rows.first == ["", ""]
    else { return nil }
    weights = data
    var start: Int32 = 0
    for (i, row) in rows.enumerated().dropFirst() {
      guard row.count == 2, row[0].utf8.count == 2 else { return nil }
      let key = Array(row[0].utf8)
      table[Self.code(key[0], key[1])] = Bucket(id: Int32(i), start: start, chars: Array(row[1]))
      start += Int32(row[1].count)
    }
    guard start == 5113, table.count == 403 else { return nil }
  }
  func candidates(_ keys: String, seed: String) -> (joint: String, neural: String)? {
    let bytes = Array(keys.utf8)
    let n = bytes.count / 2
    guard (4...24).contains(n), bytes.count == n * 2, seed.count == n else { return nil }
    var buckets = [Bucket]()
    var base = [Int32]()
    for (i, ch) in seed.enumerated() {
      guard let bucket = table[Self.code(bytes[i * 2], bytes[i * 2 + 1])],
        let j = bucket.chars.firstIndex(of: ch)
      else { return nil }
      buckets.append(bucket)
      base.append(Int32(j))
    }
    var top = [Int32](repeating: 0, count: n)
    var joint = top
    let ok = weights.withUnsafeBytes { raw in
      fh_sentence(
        raw.baseAddress, raw.count, Int32(n), buckets.map(\.id), buckets.map(\.start),
        buckets.map { Int32($0.chars.count) }, base, &top, &joint)
    }
    guard ok else { return nil }
    func render(_ indices: [Int32]) -> String {
      String(zip(buckets, indices).map { $0.0.chars[Int($0.1)] })
    }
    return (render(joint), render(top))
  }
}

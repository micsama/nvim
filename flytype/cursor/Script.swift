import Foundation

/// Trial-only segmentation. Copy literal runs unchanged and decode Han runs in pairs.
final class ScriptModel {
  private struct Config: Decodable {
    let alphabet: String
    let width, heads: Int32
    let dilation: [Int32]
  }
  private let cfg: Config
  private let weights: Data
  private let ids: [UInt8: Int32]

  init(at root: URL) throws {
    let cfg = try JSONDecoder().decode(Config.self, from: Data(contentsOf: root.appendingPathComponent("script.json")))
    self.cfg = cfg
    ids = Dictionary(uniqueKeysWithValues: cfg.alphabet.utf8.enumerated().map { ($1, Int32($0)) })
    weights = try Data(contentsOf: root.appendingPathComponent("script.bin"))
    let w = Int(cfg.width)
    let extra = cfg.heads > 0 ? 4*w*w + 6*w : 0
    let count = extra + ids.count*w + cfg.dilation.count*(3*w*w + 3*w) + 4*(w+1)
    guard weights.count == count*4 else { throw CocoaError(.fileReadCorruptFile) }
  }

  func candidate(_ raw: String, left: String, model: CursorModel) -> String? {
    let bytes = Array(raw.utf8)
    let n = bytes.count
    let tokens = bytes.compactMap { ids[$0] }
    guard n > 0, n <= 64, tokens.count == n else { return nil }
    var scratch = [Float](repeating: 0, count: 5*n*Int(cfg.width))
    var logits = [Float](repeating: 0, count: 4*n)
    let ok = weights.withUnsafeBytes { data in
      script_logits(data.baseAddress, cfg.width, Int32(ids.count), cfg.heads, cfg.dilation,
        Int32(cfg.dilation.count), &scratch, tokens, Int32(n), &logits)
    }
    guard ok else { return nil }
    var score: [Float] = [0]
    var step = [Int](repeating: 1, count: n+1)
    for i in 1...n {
      score.append(score[i-1] + logits[4*i-1])
      if i == n, model.hasCode(String(decoding: bytes[i-1..<i], as: UTF8.self)) {
        let partial = score[i-1] + logits[4*i-3]
        if partial > score[i] {
          step[i] = -1
          score[i] = partial
        }
      }
      if i >= 2, model.hasCode(String(decoding: bytes[i-2..<i], as: UTF8.self)) {
        let paired = score[i-2] + logits[4*i-7] + logits[4*i-2]
        if paired > score[i] {
          step[i] = 2
          score[i] = paired
        }
      }
    }
    var spans: [(Int,Int,Int)] = []
    var end = n
    while end > 0 {
      let size = step[end] == 1 ? 1 : 2
      var start = end-abs(step[end])
      while start > 0 && step[start] == size { start -= size }
      spans.append((start,end,size))
      end = start
    }
    guard spans.contains(where: { $0.2 == 1 }) else { return nil }
    var text = ""
    for (start,end,size) in spans.reversed() {
      let part = String(decoding: bytes[start..<end], as: UTF8.self)
      if size == 1 { text += part }
      else {
        guard part.count <= 48 else { return nil }
        let prediction = model.decode(part, left: left+text)
        guard let top = prediction.sentences.first ?? prediction.first.first else { return nil }
        text += top.text
      }
    }
    return text
  }
}

import Foundation

// Only explicitly selected short vocabulary is eligible. Never persist context or raw event logs.
final class Preferences {
  struct Record: Codable {
    var text: String
    var updated: Date
    var confirmations: Int?  // nil in 0.1.3
  }
  private let file: URL?
  private let io = DispatchQueue(label: "local.flypylab.word-store", qos: .utility)
  private var saved: [String: Record] = [:]
  let terms: [String: [String]]
  var enabled = true
  init(terms: [String: [String]], file: URL? = nil) {
    self.file = file
    self.terms = terms
    if let file, let data = try? Data(contentsOf: file),
      let rows = try? JSONDecoder().decode([String: Record].self, from: data)
    {
      saved = rows.filter { $0.value.updated.timeIntervalSinceNow > -90 * 86400 }
    }
  }
  func preferred(_ key: String) -> String? {
    guard enabled, let item = saved[key], item.updated.timeIntervalSinceNow > -90 * 86400 else {
      return nil
    }
    return item.text
  }
  // Explicit short choices get a temporary lead. Single characters are too
  // ambiguous to displace the default. Older choices remain accessible.
  func leads(_ key: String, now: Date = Date()) -> Bool {
    guard enabled, let item = saved[key], item.text.count > 1 else { return false }
    let days = min(item.confirmations ?? 1, 7)
    return now.timeIntervalSince(item.updated) < Double(days) * 86400
  }
  func embedded(_ raw: String, in sentence: String, readings: [String: Set<Character>]) -> String? {
    guard enabled, !saved.isEmpty, raw.utf8.count >= 6,
      sentence.count * 2 == raw.utf8.count
    else { return nil }
    let chars = Array(sentence)
    let bytes = Array(raw.utf8)
    let codes = stride(from: 0, to: bytes.count, by: 2).map {
      String(decoding: bytes[$0..<$0 + 2], as: UTF8.self)
    }
    guard zip(codes, chars).allSatisfy({ readings[$0.0]?.contains($0.1) == true }) else {
      return nil
    }
    // At most one alternative, longest aligned match first. Never rewrite the leader.
    for n in stride(from: min(8, chars.count - 1), through: 2, by: -1) {
      for start in 0...(chars.count - n) {
        let range = start..<(start + n)
        let key = String(decoding: bytes[start * 2..<(start + n) * 2], as: UTF8.self)
        guard saved[key] != nil, let word = preferred(key), word.count == n,
          zip(codes[range], word).allSatisfy({ readings[$0.0]?.contains($0.1) == true })
        else { continue }
        if chars[range].elementsEqual(word) { return nil }
        var copy = chars
        copy.replaceSubrange(range, with: word)
        return String(copy)
      }
    }
    return nil
  }
  func learn(_ key: String, _ word: String, now: Date = Date()) {
    guard enabled, (1...8).contains(word.count), key.utf8.count <= 24 else { return }
    let known = terms[key]?.contains(word) == true && !word.utf8.allSatisfy({ $0 < 128 })
    let hanzi = word.unicodeScalars.allSatisfy {
      $0.properties.isUnifiedIdeograph || $0.value == 0x3007
    }
    guard known || (hanzi && word.count * 2 == key.count) else { return }
    let previous = saved[key]
    let repeats =
      previous?.text == word && leads(key, now: now) ? (previous?.confirmations ?? 1) : 0
    saved[key] = Record(text: word, updated: now, confirmations: min(repeats + 1, 7))
    if saved.count > 512, let oldest = saved.min(by: { $0.value.updated < $1.value.updated }) {
      saved[oldest.key] = nil
    }
    guard let file else { return }
    let rows = saved
    io.async {
      guard let encoded = try? JSONEncoder().encode(rows) else { return }
      try? encoded.write(to: file, options: .atomic)
      try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
    }
  }
  func flush() { io.sync {} }
  func forget() throws {
    saved = [:]
    if let file {
      try io.sync {
        if FileManager.default.fileExists(atPath: file.path) {
          try FileManager.default.removeItem(at: file)
        }
      }
    }
  }
}

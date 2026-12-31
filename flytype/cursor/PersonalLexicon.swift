import Foundation

/// Shared by IMK clients in this process. Only the server injects the live store.
/// No surrounding text, app identifiers or raw event history enter this file.
final class PersonalLexicon {
  static let live = PersonalLexicon(
    folder: FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
      .appendingPathComponent("FlypyLab/Personal", isDirectory: true), defaults: .standard)

  struct Term: Codable {
    let text: String
    let strength: Double
    let updated: Date

    func decayed(at now: Date) -> Double {
      strength * exp2(-max(0, now.timeIntervalSince(updated)) / (45 * 86400))
    }
  }
  struct Change {
    let keys: String
    let old: [Term]?
    let serial: Int
  }
  private let file: URL?
  private let defaults: UserDefaults?
  private let writer = DispatchQueue(label: "local.flypy.personal", qos: .utility)
  private var terms: [String: [Term]] = [:]
  var hasTerms: Bool { enabled && !failed && !terms.isEmpty }
  private var serial = 0
  private(set) var revision = 0
  private(set) var failed = false
  var enabled: Bool {
    didSet {
      revision += 1
      defaults?.set(enabled, forKey: "personalLexiconEnabled")
    }
  }

  /// A nil folder gives the trial window a session-only store.
  init(folder: URL?, defaults: UserDefaults? = nil) {
    self.defaults = defaults
    enabled = defaults?.object(forKey: "personalLexiconEnabled") as? Bool ?? true
    file = folder?.appendingPathComponent("terms.json")
    if let file, FileManager.default.fileExists(atPath: file.path) {
      do {
        let data = try Data(contentsOf: file)
        terms = try JSONDecoder().decode([String: [Term]].self, from: data)
      } catch { failed = true }
    }
  }

  func bonuses(_ keys: String, at now: Date = Date()) -> [String: Float] {
    guard enabled, !failed, !terms.isEmpty, (3...24).contains(keys.utf8.count) else { return [:] }
    let keys = Xiaohe.hanKeys(keys)
    var result: [String: Float] = [:]
    func add(_ code: String, _ weight: Double) {
      guard let rows = terms[code] else { return }
      for term in rows {
        let value = weight * Self.value(term, at: now)
        if value >= 0.05 && term.text.first?.isIdeograph == true {
          result[term.text] = max(result[term.text] ?? 0, Float(value))
        }
      }
    }
    if keys.utf8.count.isMultiple(of: 2) {
      add(keys, 1)
    } else {
      // A full reading supports its last initial, never the reverse.
      add(keys, 0.75)
      for c in "abcdefghijklmnopqrstuvwxyz" { add(keys + String(c), 0.55) }
    }
    return result
  }

  private static func value(_ term: Term, at now: Date) -> Double {
    min(3.2, 1.05 * log2(1 + term.decayed(at: now)))
  }

  /// The Latin word typed with exactly these letters, in the spelling used most.
  func word(_ keys: String, at now: Date = Date()) -> String? {
    guard enabled, !failed, let rows = terms[keys.lowercased()] else { return nil }
    return rows.filter { $0.text.first?.isASCII == true && Self.value($0, at: now) >= 0.05 }
      .max { $0.decayed(at: now) < $1.decayed(at: now) }?.text
  }

  /// Letters the user committed as they are. Case is kept, the key is lowercase.
  func learnWord(_ text: String, at now: Date = Date()) -> Change? {
    guard enabled, !failed, (2...24).contains(text.utf8.count),
      text.lowercased().utf8.allSatisfy({ (97...122).contains($0) })
    else { return nil }
    return add(text, keys: text.lowercased(), amount: 1, at: now)
  }

  @discardableResult
  func learn(_ text: String, keys: String, choices: Int = 1, at now: Date = Date()) -> Change? {
    guard enabled, !failed, (2...12).contains(text.count), text.allSatisfy({ $0.isIdeograph }),
      (keys.utf8.count + 1) / 2 == text.count, keys.utf8.allSatisfy({ (97...122).contains($0) })
    else { return nil }
    return add(text, keys: Xiaohe.hanKeys(keys), amount: Double(min(3, choices)), at: now)
  }

  private func add(_ text: String, keys: String, amount: Double, at now: Date) -> Change {
    let old = terms[keys]
    var rows = old ?? []
    let current = rows.first { $0.text == text }?.decayed(at: now) ?? 0
    rows.removeAll { $0.text == text }
    rows.append(Term(text: text, strength: min(12, current + amount), updated: now))
    terms[keys] = rows
    serial += 1
    save()
    return Change(keys: keys, old: old, serial: serial)
  }

  func undo(_ change: Change) {
    guard serial == change.serial else { return }
    terms[change.keys] = change.old
    serial += 1
    save()
  }

  var latest: (keys: String, text: String)? {
    guard !failed else { return nil }
    var newest: (String, Term)?
    for (code, rows) in terms {
      if let row = rows.last, row.updated > (newest?.1.updated ?? .distantPast) {
        newest = (code, row)
      }
    }
    return newest.map { ($0.0, $0.1.text) }
  }

  func forget(_ text: String, keys: String) {
    guard !failed, let old = terms[keys], old.contains(where: { $0.text == text }) else { return }
    let kept = old.filter { $0.text != text }
    terms[keys] = kept.isEmpty ? nil : kept
    serial += 1
    save()
  }

  private func save() {
    guard let file else { return }
    let snapshot = terms
    writer.async { [file] in
      let manager = FileManager.default
      let folder = file.deletingLastPathComponent()
      let temp = folder.appendingPathComponent(UUID().uuidString)
      do {
        try manager.createDirectory(
          at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let bytes = try JSONEncoder().encode(snapshot)
        guard manager.createFile(atPath: temp.path, contents: bytes,
                                 attributes: [.posixPermissions: 0o600]) else {
          throw CocoaError(.fileWriteUnknown)
        }
        guard rename(temp.path, file.path) == 0 else {
          try? manager.removeItem(at: temp)
          throw CocoaError(.fileWriteUnknown)
        }
      } catch {
        DispatchQueue.main.async { self.failed = true }
      }
    }
  }

  func flush() { writer.sync {} }
}

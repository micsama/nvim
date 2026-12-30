import Foundation

/// One record per confirmed Chinese conversion. Only the context actually passed to the encoder is included.
final class FeedbackLog {
  struct ScoredChoice: Codable {
    let text: String
    let score: CandidateScore
  }
  struct Pick: Codable {
    let left: String
    let keys: String
    let query: String
    let text: String
    let rank: Int
    let top: [String]
    var action: String?
    var beforePersonal: [String]?
    var scores: [ScoredChoice]?
    var selectedScore: CandidateScore?
  }
  struct Event: Codable {
    let id: UUID
    let time: Date
    let model: String
    var version: String? =
      Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
    let picks: [Pick]?
    let edits: Int?
    let action: String
    var signal: String?
  }

  static let live: FeedbackLog? = {
    guard !CommandLine.arguments.contains("--smoke") else { return nil }
    let root = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
      .appendingPathComponent("FlypyLab/Feedback", isDirectory: true)
    let name: String
    switch Bundle.main.bundleIdentifier {
    case "local.flypylab.MixedTrial": name = "comparison"
    case "local.flypylab.CursorTrial": name = "trial"
    default: name = "ime"
    }
    return FeedbackLog(
      folder: root, name: name, defaults: .standard, initial: true)
  }()
  let folder: URL
  let file: URL
  private let defaults: UserDefaults?
  private let writer = DispatchQueue(label: "local.flypy.feedback", qos: .utility)
  private(set) var revision = 0
  private(set) var errorMessage: String?
  var enabled: Bool {
    didSet {
      revision += 1
      defaults?.set(enabled, forKey: "feedbackEnabled")
      if enabled { errorMessage = nil }
    }
  }

  init(folder: URL, name: String, defaults: UserDefaults? = nil, initial: Bool = true) {
    self.folder = folder
    self.file = folder.appendingPathComponent(name + ".jsonl")
    self.defaults = defaults
    enabled = defaults?.object(forKey: "feedbackEnabled") as? Bool ?? initial
  }
  func prepare() throws {
    try FileManager.default.createDirectory(
      at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
  }
  func append<T: Encodable>(_ event: T) {
    guard enabled else { return }
    writer.async {
      do {
        try self.prepare()
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        var line = try encoder.encode(event)
        line.append(10)
        let fd = open(self.file.path, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW, 0o600)
        guard fd >= 0 else { throw CocoaError(.fileWriteUnknown) }
        let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        try file.write(contentsOf: line)
        try file.close()
      } catch {
        DispatchQueue.main.async {
          self.errorMessage = error.localizedDescription
          self.enabled = false
          NotificationCenter.default.post(name: Notification.Name("FlyFeedbackFailed"), object: nil)
        }
      }
    }
  }
  func timing(_ rows: [KeyTiming]) {
    writer.async {
      guard let bytes = try? JSONEncoder().encode(KeyTiming.summary(rows)) else { return }
      try? self.prepare()
      try? bytes.write(to: self.folder.appendingPathComponent("timing.json"), options: .atomic)
    }
  }
  func flush() { writer.sync {} }
}

/// Per client. Keep segments only until the whole choice is committed.
final class FeedbackSession {
  private let log: FeedbackLog?
  private let personal: PersonalLexicon?
  private var revision: Int?
  private var learningRevision: Int?
  private var picks: [FeedbackLog.Pick] = []
  private var edits = 0
  private var last: (id: UUID?, change: PersonalLexicon.Change?, at: TimeInterval)?
  private var skip = false
  private let model: String

  init(_ log: FeedbackLog?, model: String, personal: PersonalLexicon?) {
    self.model = model
    self.log = log
    self.personal = personal
  }
  func reset() {
    picks = []
    edits = 0
    skip = false
    last = nil
    revision = log?.revision
    learningRevision = personal?.revision
  }
  func begin() {
    reset()
    skip = log?.enabled != true && personal?.enabled != true
  }
  func undoSelections() { picks.removeAll() }
  func erase(composing: Bool) {
    if composing {
      edits += 1
      return
    }
    if let last, ProcessInfo.processInfo.systemUptime - last.at < 2 {
      if let change = last.change { personal?.undo(change) }
      if let id = last.id, let log, log.enabled, revision == log.revision {
        log.append(
          FeedbackLog.Event(
            id: id, time: Date(), model: model, picks: nil, edits: nil, action: "backspace"
          ))
      }
    }
    reset()
  }
  private var recording: Bool { log?.enabled == true && revision == log?.revision }
  func pick(context: String, keys: String, entry: Entry, rank: Int, pool: [Entry], action: String) {
    guard !skip, entry.text.allSatisfy({ $0.isIdeograph }) else {
      skip = true
      return
    }
    let top = recording ? pool.prefix(9).filter { $0.text.allSatisfy { $0.isIdeograph } } : []
    let scored = top.compactMap { item in
      item.score.map { FeedbackLog.ScoredChoice(text: item.text, score: $0) }
    }
    let baseline = recording ? pool.filter {
      $0.engineIndex == keys.count && $0.score?.personalOnly == false
    }.sorted {
      guard let a = $0.score, let b = $1.score else { return false }
      return a.precedes(b, personalized: false)
    }.prefix(3).map(\.text) : []
    picks.append(
      .init(
        left: recording ? context : "", keys: String(keys.prefix(entry.engineIndex)).lowercased(),
        query: keys.lowercased(), text: entry.text, rank: rank, top: top.map(\.text),
        action: action, beforePersonal: model.hasPrefix("transduce-phrases") ? nil : baseline,
        scores: scored, selectedScore: entry.score))
  }
  /// Letters committed unchanged teach a Latin word. They never enter the log.
  func literal(_ text: String) {
    let change = learningRevision == personal?.revision ? personal?.learnWord(text) : nil
    reset()
    last = (nil, change, ProcessInfo.processInfo.systemUptime)
  }
  func finish(_ text: String, action: String) {
    guard !skip, !picks.isEmpty, picks.map(\.text).joined() == text else {
      reset()
      return
    }
    let selections = picks.filter {
      $0.action == "select" || $0.action == "click" || $0.rank > 1
    }
    // Selecting a reliable prefix does not confirm the automatic suffix.
    let prefixOnly = !selections.isEmpty && selections.allSatisfy { $0.selectedScore?.boundary != nil }
    let signal = selections.isEmpty ? "default" : prefixOnly ? "prefix" :
      picks.count > 1 ? "segmented" : "explicit"
    var change: PersonalLexicon.Change?
    if !selections.isEmpty, learningRevision == personal?.revision {
      let learned = prefixOnly ? selections : picks
      change = personal?.learn(learned.map(\.text).joined(), keys: learned.map(\.keys).joined(),
                               choices: selections.count)
    }
    let id = recording ? UUID() : nil
    if let id {
      log?.append(FeedbackLog.Event(id: id, time: Date(), model: model, picks: picks,
                                    edits: edits, action: action, signal: signal))
    }
    reset()
    last = (id, change, ProcessInfo.processInfo.systemUptime)
  }
}

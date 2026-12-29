import AppKit

// Commit once before the operating system handles the language change.
// Some clients only deliver the first keyDown with Caps Lock already on.
func leavingForLatin(_ event: NSEvent) -> Bool {
  (event.type == .flagsChanged && event.keyCode == 57)
    || (event.type == .keyDown && event.modifierFlags.contains(.capsLock))
}

// Returning nil means the application owns the event, including its keyboard shortcuts.
func token(_ event: NSEvent) -> String? {
  guard event.type == .keyDown,
    event.modifierFlags.intersection([.command, .control, .option, .capsLock]).isEmpty
  else { return nil }
  switch event.keyCode {
  case 36, 76: return "return"
  #if CURSOR
    case 48: return event.modifierFlags.contains(.shift) ? "backTab" : "tab"
  #endif
  case 51: return "backspace"
  case 53: return "escape"
  case 123: return "left"
  case 124: return "right"
  case 125: return "down"
  case 126: return "up"
  case 116: return "pageUp"
  case 121: return "pageDown"
  default: return event.characters
  }
}

// The host owns these strings. Take one bounded snapshot per composition,
// never querying a whole document, marked text, a clipboard, or another app.
final class CursorContext {
  private var retryAt: TimeInterval = 0
  func read(
    for key: String, composing: Bool, secure: Bool, selection: () -> NSRange,
    substring: (NSRange) -> NSAttributedString?
  ) -> String? {
    guard !composing, key.utf8.count == 1, let c = key.first,
      c.isLetter || ",.?!;:".contains(c)
    else { return nil }
    if secure { return "" }
    let start = ProcessInfo.processInfo.systemUptime
    guard start >= retryAt else { return nil }
    defer {
      let end = ProcessInfo.processInfo.systemUptime
      if end - start > 0.004 { retryAt = end + 10 }
    }
    let range = selection()
    guard range.location != NSNotFound, range.location >= 0, range.length != NSNotFound else {
      return nil
    }
    guard range.location > 0, range.length == 0 else { return "" }
    let n = min(40, range.location)
    let request = NSRange(location: range.location - n, length: n)
    guard let result = substring(request), result.length == n else { return nil }
    let suffix = result.string.reversed().prefix { !$0.isNewline }.prefix(20)
    return String(suffix.reversed())
  }
}

// Failed smoke checks are ordinary command failures, not runtime traps.
func smokeFailure(_ reason: String, file: StaticString = #fileID, line: UInt = #line) -> Never {
  FileHandle.standardError.write(Data("FAIL  \(file):\(line)  \(reason)\n".utf8))
  exit(EXIT_FAILURE)
}
func smokeCheck(
  _ passed: Bool, _ reason: String = "unexpected trial state", file: StaticString = #fileID,
  line: UInt = #line
) {
  if !passed { smokeFailure(reason, file: file, line: line) }
}

// A few editors report no range (or a permanent zero). Only reuse text that
// this input session just committed. A real caret position always wins.
struct RecentCommits {
  private var text = ""
  private var sawPosition = false
  private var time: TimeInterval = 0
  mutating func context(_ value: String?, range: NSRange?) -> String? {
    if let r = range, r.location != NSNotFound && r.length != NSNotFound {
      if r.length != 0 {
        text = ""
        return ""
      }
      if r.location > 0 { sawPosition = true }
      if r.location == 0 && sawPosition {
        text = ""
        return ""
      }
    }
    if let value, !value.isEmpty {
      text = ""
      return value
    }
    guard ProcessInfo.processInfo.systemUptime - time < 15 else {
      text = ""
      return value
    }
    return text
  }
  mutating func note(_ word: String) {
    text = String((text + word).suffix(8))
    time = ProcessInfo.processInfo.systemUptime
  }
  mutating func pass(_ key: String) {
    if key == "backspace" && !text.isEmpty { text.removeLast() } else { text = "" }
  }
}

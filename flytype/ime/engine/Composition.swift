import AppKit

/// Evidence for one candidate, retained through selection and local evaluation.
struct CandidateScore: Codable, Equatable {
  struct Boundary: Codable, Equatable {
    let mass: Float
    // W2 and W4 compare adjacent prefix masses. The word trial compares
    // cumulative probability at the cut with that of the complete sentence.
    let next: Float?
    let full: Float?
  }
  let raw: Float?
  let base: Float
  let phrase: Float
  let common: Float
  let personal: Float
  let final: Float
  let personalOnly: Bool
  let boundary: Boundary?

  func precedes(_ other: Self, personalized: Bool = true) -> Bool {
    let a = personalized ? final : base + phrase + common
    let b = personalized ? other.final : other.base + other.phrase + other.common
    return a == b ? (raw ?? -.infinity) > (other.raw ?? -.infinity) : a > b
  }

  init(raw: Float?, base: Float, phrase: Float = 0, common: Float = 0, personal: Float = 0,
       personalOnly: Bool = false, boundary: Boundary? = nil) {
    self.raw = raw
    self.base = base
    self.phrase = phrase
    self.common = common
    self.personal = personal
    self.personalOnly = personalOnly
    self.boundary = boundary
    final = base + phrase + common + personal
  }
}

struct Entry: Equatable {
  let text: String
  let engineIndex: Int
  var isSymbol = false
  var isWord = false
  var score: CandidateScore?
  var correctedKeys: String?
}

struct Frame {
  var raw = ""
  var marked = ""
  var items: [Entry] = []
  var active = 0
  var page = 0
  var hasNext = false
  static let maxColumns = 9
  static let rowWidth: CGFloat = 600
  static let font = NSFont.systemFont(ofSize: 19)
  // Basic Han ideographs use a full em in the system CJK font. Measure the
  // advance once. Keep shaping mixed scripts and fallback glyphs with AppKit.
  private static let hanAdvance = ("汉" as NSString).size(withAttributes: [.font: font]).width
  static func cellWidth(_ entry: Entry) -> CGFloat {
    if entry.isSymbol, let font = NerdSymbols.font {
      return ceil((entry.text as NSString).size(withAttributes: [.font: font]).width) + 36
    }
    let units = entry.text.utf16
    if units.allSatisfy({ (0x4E00...0x9FFF).contains($0) }) {
      return ceil(hanAdvance * CGFloat(units.count)) + 36
    }
    return ceil((entry.text as NSString).size(withAttributes: [.font: font]).width) + 36
  }

  // Layout, navigation, clicks and logged ranks share the same row boundaries.
  private(set) var ranges: [Range<Int>] = []
  private(set) var widths: [CGFloat] = []
  mutating func fit(_ entries: [Entry], expanded: Bool = false) {
    ranges.removeAll(keepingCapacity: true)
    widths.removeAll(keepingCapacity: true)
    var start = 0
    var used: CGFloat = 0
    for (i, entry) in entries.enumerated() {
      let width = Self.cellWidth(entry)
      if i > start && (i - start == Self.maxColumns || used + width > Self.rowWidth) {
        ranges.append(start..<i)
        // Most keystrokes replace the pool before the user ever opens it.
        if !expanded { return }
        start = i
        used = 0
      }
      widths.append(width)
      used += width
    }
    if start < entries.count { ranges.append(start..<entries.count) }
  }
  static let rows = 5
  // items is always the row addressed by 1…9, even with a larger visible grid.
  var grid: [Entry] = []
  var firstRow = 0
  var expanded: Bool { !grid.isEmpty }
  var visible: [Entry] { expanded ? grid : items }
  var rowStart: Int { ranges[page].lowerBound }
  var visibleStart: Int { ranges[firstRow].lowerBound }
  var rowOffset: Int { rowStart - visibleStart }
  var visibleRows: ArraySlice<Range<Int>> { ranges.dropFirst(firstRow).prefix(expanded ? Self.rows : 1) }
  var composing: Bool { !raw.isEmpty }
}

struct Effect {
  var handled = true
  var text = ""
  static var pass: Effect { Effect(handled: false) }
}

protocol ConversionEngine: AnyObject {
  var frame: Frame { get }
  var contextLength: Int { get }
  func setCaretPrefix(_ prefix: String?)
  func handle(_ key: String) -> Effect
  func select(_ position: Int) -> Effect
  func selectVisible(_ position: Int) -> Effect
  func clear()
  func leaveClient()
}

extension Frame {
  mutating func display(
    _ pool: [Entry], target: Int, column: Int, top: Int, expanded: Bool, more hasMore: Bool = false
  ) {
    guard !ranges.isEmpty else { return }
    if expanded && widths.count < pool.count { fit(pool, expanded: true) }
    let window = expanded ? Self.rows : 1
    let last = ranges.count - 1
    let row = min(last, target)
    page = row
    firstRow = expanded ? min(top, max(0, last + 1 - window)) : row
    items = Array(pool[ranges[row]])
    active = min(column, items.count - 1)
    hasNext = ranges[row].upperBound < pool.count || hasMore
    grid =
      expanded && last > 0
      ? Array(pool[visibleStart..<ranges[min(last, firstRow + window - 1)].upperBound]) : []
  }

}

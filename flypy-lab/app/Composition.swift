import AppKit

struct Entry: Equatable {
  let text: String
  let engineIndex: Int
  var isSymbol = false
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

  // Freeze the stride for this candidate pool so expanding, paging and
  // selecting by number all address the same entries.
  var columns = maxColumns
  private(set) var firstWidths: [CGFloat] = []
  mutating func fit(_ entries: [Entry]) {
    columns = Self.maxColumns
    firstWidths.removeAll(keepingCapacity: true)
    var remaining = Self.rowWidth
    for (i, entry) in entries.prefix(Self.maxColumns).enumerated() {
      let width = Self.cellWidth(entry)
      remaining -= width
      if remaining < 0 {
        columns = max(1, i)
        return
      }
      firstWidths.append(width)
    }
  }
  static let rows = 5
  // items is always the row addressed by 1…9, even with a larger visible grid.
  var grid: [Entry] = []
  var firstRow = 0
  var expanded: Bool { !grid.isEmpty }
  var visible: [Entry] { expanded ? grid : items }
  var rowOffset: Int { (page - firstRow) * columns }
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
    guard !pool.isEmpty else { return }
    let pageSize = columns
    let window = expanded ? Self.rows : 1
    var top = top
    let last = (pool.count - 1) / pageSize
    let row = min(last, target)
    top = min(top, max(0, last + 1 - window))
    let start = row * pageSize
    let end = min(start + pageSize, pool.count)
    page = row
    firstRow = top
    items = Array(pool[start..<end])
    active = min(column, items.count - 1)
    hasNext = end < pool.count || hasMore
    grid =
      expanded && last > 0
      ? Array(pool[top * pageSize..<min((top + window) * pageSize, pool.count)]) : []
  }

}

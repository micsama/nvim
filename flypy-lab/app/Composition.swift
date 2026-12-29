import AppKit

struct Entry: Equatable {
  let text: String
  let engineIndex: Int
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
  static let font = NSFont.systemFont(ofSize: 18)
  static func cellWidth(_ entry: Entry) -> CGFloat {
    ceil((entry.text as NSString).size(withAttributes: [.font: font]).width) + 36
  }

  // Freeze the stride for this candidate pool so expanding, paging and
  // selecting by number all address the same entries.
  var columns = maxColumns
  static func fittingColumns(_ entries: [Entry]) -> Int {
    var remaining = rowWidth
    for (i, entry) in entries.prefix(maxColumns).enumerated() {
      remaining -= cellWidth(entry)
      if remaining < 0 { return max(1, i) }
    }
    return maxColumns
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

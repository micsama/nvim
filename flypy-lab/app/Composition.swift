import Foundation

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
  static let columns = 9
  static let rows = 5
  // items is always the row addressed by 1…9, even with a larger visible grid.
  var grid: [Entry] = []
  var firstRow = 0
  var expanded: Bool { !grid.isEmpty }
  var visible: [Entry] { expanded ? grid : items }
  var rowOffset: Int { (page - firstRow) * Self.columns }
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
    let pageSize = Self.columns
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

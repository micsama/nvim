import AppKit

// Exact ASCII aliases only. Never change the first candidate.
enum NerdSymbols {
  static let font: NSFont? = {
    if CommandLine.arguments.contains("--no-nerd-font") { return nil }
    for name in ["FiraCodeNF-Reg", "SymbolsNerdFont-Regular", "JetBrainsMonoNF-Regular",
                 "FiraCodeNerdFont-Regular", "FantasqueSansMNerdFont-Regular"] {
      if let f = NSFont(name: name, size: 16), f.coveredCharacterSet.contains("\u{e702}") {
        return f
      }
    }
    return nil
  }()
  private static let glyphs = Dictionary(uniqueKeysWithValues: [
      ("git", "\u{e702}"), ("github", "\u{f09b}"), ("lua", "\u{e620}"),
      ("nvim", "\u{e6ae}"), ("neovim", "\u{e6ae}"), ("vim", "\u{e62b}"), ("terminal", "\u{f120}"),
      ("python", "\u{e606}"), ("rust", "\u{e7a8}"), ("docker", "\u{e7b0}"),
      ("apple", "\u{f179}"), ("linux", "\u{f17c}"), ("folder", "\u{f07b}"),
      ("file", "\u{f15b}"), ("code", "\u{f121}"), ("bug", "\u{f188}"), ("star", "\u{f005}"),
  ])

  static func match(_ keys: String) -> Entry? {
    guard let glyph = glyphs[keys], let scalar = glyph.unicodeScalars.first,
      font?.coveredCharacterSet.contains(scalar) == true else { return nil }
    return Entry(text: glyph, engineIndex: keys.count, isSymbol: true)
  }
}

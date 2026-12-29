import Foundation

struct Composition: Equatable {
    let revision: UInt64
    let keys: String
    let left: String
}
struct Choice: Equatable {
    let id: Int
    let text: String
    let consumed: Int
}
protocol CandidateSource {
    func candidates(for input: Composition) -> [Choice]
}
protocol CandidateRanking {
    func order(_ choices: [Choice], for input: Composition) throws -> [Int]
}
@MainActor protocol CandidateView: AnyObject {
    func render(_ choices: [Choice], selected: Int)
}

// A minimal, independently runnable dictionary for the single-syllable experiment.
struct LocalDictionary: CandidateSource {
    let table: [String:[String]]
    init() throws {
        table = try JSONDecoder().decode([String:[String]].self,
                from: Data(contentsOf: URL(fileURLWithPath:"data/base.json")))
    }
    func candidates(for input: Composition) -> [Choice] {
        guard !input.keys.isEmpty else { return [] }
        let words = (table[input.keys.lowercased()] ?? []) + [input.keys]
        return words.enumerated().map { Choice(id:$0.offset, text:$0.element, consumed:input.keys.count) }
    }
}

// One instance per IMK session. Ranking work can run separately and return a revision.
@MainActor final class CompositionSession {
    let source: any CandidateSource
    private(set) var input = Composition(revision:0, keys:"", left:"")
    private(set) var choices = [Choice]()
    private var selected = 0
    private var locked = false
    private var view: any CandidateView
    init(_ source: any CandidateSource, view: any CandidateView) {
        self.source = source
        self.view = view
    }
    func replaceView(_ newView: any CandidateView) {
        view.render([],selected:0)
        view = newView
        view.render(choices,selected:selected)
    }
    func compose(_ keys: String, left: String) {
        input = Composition(revision: input.revision &+ 1, keys:keys, left:left)
        selected = 0
        locked = false
        choices = source.candidates(for:input)
        view.render(choices,selected:selected)
    }
    func accept(_ ids: [Int], revision: UInt64) {
        guard !locked, revision == input.revision, !choices.isEmpty,
              ids.count == choices.count, Set(ids) == Set(choices.map({$0.id})) else { return }
        let original = Dictionary(uniqueKeysWithValues: choices.map { ($0.id, $0) })
        choices = ids.compactMap { original[$0] }
        view.render(choices,selected:selected)
    }
    func highlight(_ index: Int) {
        guard choices.indices.contains(index) else { return }
        locked = true
        selected = index
        view.render(choices,selected:selected)
    }
    func commit() -> Choice? {
        guard choices.indices.contains(selected) else { return nil }
        let choice = choices[selected]
        compose(String(input.keys.dropFirst(choice.consumed)),left: input.left + choice.text)
        return choice
    }
}

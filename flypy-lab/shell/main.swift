import Foundation
import InputMethodKit
final class Probe: CandidateView {
    var current = [Choice]()
    var selected = 0
    func render(_ choices: [Choice], selected: Int) {
        current = choices
        self.selected = selected
    }
}
let a = Probe(), b = Probe()
let s = try CompositionSession(LocalDictionary(), view:a)
s.compose("go",left:"通")
let old = s.input.revision
let initial = s.choices
precondition(initial.contains(where:{$0.text=="过"}))
s.replaceView(b)
precondition(a.current.isEmpty && initial == b.current)
let reversed = s.choices.reversed().map { $0.id }
s.accept(reversed,revision:old)
precondition(s.choices.first == initial.last)
s.highlight(1)
s.accept(initial.map { $0.id },revision:old)
precondition(s.choices.first == initial.last)
s.replaceView(a)
precondition(a.selected == 1 && a.current == s.choices)
s.compose("ui",left:"这")
let newer = s.choices
s.accept(newer.reversed().map { $0.id }, revision:old)
s.accept([9999],revision:s.input.revision)
precondition(newer == s.choices)
s.compose("go",left:"通")
s.highlight(s.choices.firstIndex(where:{$0.text=="过"})!)
let chosen=s.commit()
precondition(chosen?.text=="过" && s.input.left=="通过" && s.choices.isEmpty)
s.compose("NewThing42",left:"")
let literal=s.commit()
precondition(literal?.text=="NewThing42")
print("PASS  Local candidates / swap views / reordering / lock / stale results / commit / literal fallback")

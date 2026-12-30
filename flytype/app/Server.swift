import AppKit
import InputMethodKit

@main struct Server {
  @MainActor static func main() {
    let app = NSApplication.shared
    guard NSClassFromString("FlyInputController") == FlyInputController.self,
      let id = Bundle.main.bundleIdentifier,
      let name = Bundle.main.object(forInfoDictionaryKey: "InputMethodConnectionName") as? String,
      let probe = CursorEngine()
    else { smokeFailure("Missing engine, controller or connection name") }
    for c in "nihc" { _ = probe.handle(String(c)) }
    guard !probe.frame.items.isEmpty else { smokeFailure("No candidates") }
    if CommandLine.arguments.contains("--check") {
      print("PASS  IMK bundle, controller, shared model and candidates", probe.currentModel)
      return
    }
    guard let server = IMKServer(name: name, bundleIdentifier: id) else {
      smokeFailure("Cannot connect IMKServer")
    }
    withExtendedLifetime(server) { app.run() }
    FeedbackLog.live?.flush()
    PersonalLexicon.live.flush()
  }
}

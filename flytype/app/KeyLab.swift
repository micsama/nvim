import SwiftUI
import Foundation

private struct Query: Encodable, Equatable {
  var left: String
  var raw: String
  var size: String
}
private struct Round: Decodable {
  let visible: String
  let choices: [String]
  let ms: Double
}
private struct PrefixChoice: Decodable {
  let text: String
  let rest: String
  let confidence: Double
  let longer: Double
}
private struct Response: Decodable {
  let rounds: [Round]?
  let gru: [String]?
  let gruMS: Double?
  let refined: [String]?
  let refinedMS: Double?
  let prefixes: [PrefixChoice]?
  let error: String?
}

private actor Worker {
  private let task = Process(), input = Pipe(), output = Pipe()
  private var pending = Data()
  func ask(_ q: Query) throws -> Response {
    if !task.isRunning {
      let config = Bundle.main.infoDictionary!
      task.executableURL = URL(fileURLWithPath: config["LabPython"] as! String)
      task.currentDirectoryURL = URL(fileURLWithPath: config["LabRoot"] as! String)
      task.environment = ProcessInfo.processInfo.environment.merging([
        "PYTHONPATH": config["LabModules"] as! String, "PYTHONUTF8":"1"
      ]) { _, new in new }
      task.arguments = ["-u", "-m", "general.key_trial"]
      task.standardInput = input
      task.standardOutput = output
      try task.run()
    }
    var message = try JSONEncoder().encode(q)
    message.append(10)
    try input.fileHandleForWriting.write(contentsOf: message)
    while !pending.contains(10) {
      let data = output.fileHandleForReading.availableData
      guard !data.isEmpty else { throw CocoaError(.fileReadUnknown) }
      pending.append(data)
    }
    let line = pending.prefix { $0 != 10 }
    pending.removeFirst(line.count + 1)
    return try JSONDecoder().decode(Response.self, from: line)
  }

  deinit { if task.isRunning { task.terminate() } }
}

private struct Lab: View {
  @State private var left = ""
  @State private var raw = "woysgithub"
  @State private var size = "large"
  @State private var answer: Response?
  @State private var error = ""
  @State private var worker = Worker()
  @State private var beforePick: Query?
  private var query: Query { Query(left: left, raw: raw, size: size) }

  private func candidateRow(_ title: String, _ choices: [String], _ ms: Double,
                            previous: String? = nil, visible: String? = nil) -> some View {
    VStack(alignment: .leading, spacing: 9) {
      HStack {
        Text(title).font(.headline)
        if let prev = previous, prev != choices.first {
          Label("首选变化", systemImage: "arrow.triangle.2.circlepath")
            .font(.caption.bold()).foregroundStyle(.orange)
        }
        Spacer()
        Text(String(format: "%.2f ms", ms)).monospacedDigit().foregroundStyle(.secondary)
      }
      if let visible {
        Text(visible).font(.system(size: 14, design: .monospaced)).foregroundStyle(.secondary)
      }
      ScrollView(.horizontal, showsIndicators: false) {
        HStack(spacing: 20) {
          ForEach(Array(choices.enumerated()), id: \.offset) { i, text in
            HStack(spacing: 6) {
              Text(String(i+1)).foregroundStyle(.secondary).font(.caption.monospacedDigit())
              Text(text).font(.system(size: 19, weight: i == 0 ? .semibold : .regular))
                .foregroundColor(i == 0 ? .accentColor : .primary)
            }
          }
        }.textSelection(.enabled)
      }
    }.padding(14).background(.background, in: RoundedRectangle(cornerRadius: 12))
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      HStack {
        Text("小鹤 · 逐轮试打").font(.title2.bold())
        Spacer()
        Picker("去噪模型", selection: $size) {
          Text("小 · 458 万").tag("small")
          Text("中 · 964 万").tag("medium")
          Text("大 · 1802 万").tag("large")
        }.pickerStyle(.segmented).frame(width: 338)
      }
      HStack {
        TextField("可选前文", text: $left)
        TextField("输入双拼或英文按键", text: $raw)
      }.textFieldStyle(.roundedBorder).controlSize(.large)
      HStack {
        ForEach(["woysgithub","cuda","wom","jbtmtmqihfhc"], id: \.self) { example in
          Button(example) { raw = example; beforePick = nil }
        }
        Button("前缀示例") { left = ""; raw = "woxliixihsuiicjidj"; beforePick = nil }
        Spacer()
        if let old = beforePick {
          Button("撤销选段") { left = old.left; raw = old.raw; beforePick = nil }
        }
        Button("清空") { left = ""; raw = ""; beforePick = nil }
      }
      Text("□ 待推断    · 前一字占用的第二键    耗时为本轮计算时间")
        .font(.callout).foregroundStyle(.secondary)
      if !error.isEmpty {
        Text(error).foregroundStyle(.orange)
      } else if let a = answer, let rounds = a.rounds, let gru = a.gru, let time = a.gruMS {
        ScrollView {
          VStack(spacing: 9) {
            if let choices = a.refined, let ms = a.refinedMS {
              candidateRow("并行修正 · 固定 1900 万参数 + 整词补选", choices, ms,
                previous: size == "large" ? rounds.first?.choices.first : nil)
              if let prefixes = a.prefixes, !prefixes.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                  Text("选中前缀，继续转换余键").font(.headline)
                  ForEach(prefixes, id: \.rest) { p in
                    HStack {
                      Button(p.text) {
                        beforePick = query
                        left += p.text
                        raw = p.rest
                      }.disabled(!raw.hasSuffix(p.rest))
                      Text("余键 " + p.rest).monospaced().lineLimit(1)
                      Spacer()
                      Text(String(format: "多一字  %.0f%% → %.0f%%",
                                  p.confidence * 100, p.longer * 100))
                        .monospacedDigit().foregroundStyle(.secondary)
                    }
                  }
                }.padding(12).background(.background, in: RoundedRectangle(cornerRadius: 12))
              }
            }
            ForEach(rounds.indices, id: \.self) { index in
              let r = rounds[index]
              candidateRow("去噪 第 \(index+1) 轮", r.choices, r.ms,
                previous: index == 0 ? nil : rounds[index-1].choices.first, visible: r.visible)
            }
            candidateRow("逐字生成 · GRU + 词频", gru, time)
          }
        }
        Text(String(format: "去噪三轮合计 %.2f ms    整词补选保留原候选，最多显示四项。试打不写输入记录。", rounds.reduce(0) { $0+$1.ms }))
          .font(.callout).foregroundStyle(.secondary)
      } else if !raw.isEmpty {
        ProgressView("计算候选…")
      }
      Spacer(minLength: 0)
    }
    .padding(20).frame(minWidth: 665, minHeight: 685)
    .background(Color(nsColor: .windowBackgroundColor))
    .task(id: query) {
      let q = query
      error = ""
      answer = nil
      guard !q.raw.isEmpty else { return }
      do {
        try await Task.sleep(nanoseconds: 65_000_000)
        let r = try await worker.ask(q)
        if !Task.isCancelled { answer = r; error = r.error ?? "" }
      } catch {
        if !Task.isCancelled { self.error = error.localizedDescription }
      }
    }
  }
}

private final class Delegate: NSObject, NSApplicationDelegate {
  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

@main enum KeyLabEntry {
  @MainActor static func main() {
    if CommandLine.arguments.contains("--check") {
      Task.detached {
        do {
          let worker = Worker()
          for raw in ["cuda", "woysgithub", "wom"] {
            let reply = try await worker.ask(Query(left: "", raw: raw, size: "small"))
            guard let rows = reply.rounds, rows.count == 3, reply.gru?.isEmpty == false,
                  rows.allSatisfy({ $0.visible.count == raw.count && !$0.choices.isEmpty }) else {
              throw CocoaError(.fileReadCorruptFile)
            }
            print(raw, rows.map { $0.choices[0] }, reply.refined ?? [])
          }
          let demo = Query(left: "", raw: "woxliixihsuiicjidj", size: "large")
          let result = try await worker.ask(demo)
          if result.refined != nil {
            guard let p = result.prefixes?.first, demo.raw.hasSuffix(p.rest),
                  result.refined?.first?.hasPrefix(p.text) == true,
                  p.confidence > p.longer else { throw CocoaError(.fileReadCorruptFile) }
            let next = try await worker.ask(Query(left: p.text, raw: p.rest, size: demo.size))
            guard next.refined?.isEmpty == false else { throw CocoaError(.fileReadCorruptFile) }
            print("prefix", p.text, "rest", p.rest, next.refined ?? [])
          }
          exit(0)
        } catch {
          print(error)
          exit(1)
        }
      }
      dispatchMain()
    }
    KeyLab.main()
  }
}

private struct KeyLab: App {

  @NSApplicationDelegateAdaptor(Delegate.self) private var delegate
  var body: some Scene {
    Window("小鹤 · 逐轮试打", id: "keylab") { Lab() }.defaultSize(width: 750, height: 745)
  }
}

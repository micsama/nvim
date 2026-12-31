import AppKit

@main final class Inbox: NSObject, NSApplicationDelegate {
  let window = NSWindow(
    contentRect: NSRect(x: 0, y: 0, width: 684, height: 456),
    styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
  let root = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
  var folder: URL { root.appendingPathComponent("private/投放") }
  let edit = NSTextView(frame: NSRect(x: 0, y: 0, width: 620, height: 210))
  let status = NSTextField(wrappingLabelWithString: "")
  let save = NSButton()
  let sync = NSButton()
  var process: Process?
  var lastStamp: [URL: Date]?
  @MainActor static func main() {
    let app = NSApplication.shared
    let delegate = Inbox()
    app.setActivationPolicy(.regular)
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
  }
  func applicationDidFinishLaunching(_ notification: Notification) {
    let bar = NSMenu()
    let appMenu = NSMenu()
    let editMenu = NSMenu(title: "编辑")
    for m in [appMenu, editMenu] {
      let item = NSMenuItem()
      bar.addItem(item)
      item.submenu = m
    }
    appMenu.addItem(
      withTitle: "退出小鹤语料箱", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    for (name, action, k) in [
      ("撤销", "undo:", "z"), ("剪切", "cut:", "x"), ("拷贝", "copy:", "c"), ("粘贴", "paste:", "v"),
      ("全选", "selectAll:", "a"),
    ] {
      editMenu.addItem(withTitle: name, action: NSSelectorFromString(action), keyEquivalent: k)
    }
    NSApp.mainMenu = bar
    window.title = "小鹤语料箱"
    window.center()
    window.isReleasedWhenClosed = false
    func label(_ s: String, _ y: CGFloat, _ size: CGFloat, _ strong: Bool = false) {
      let v = NSTextField(labelWithString: s)
      v.frame = NSRect(x: 26, y: y, width: 640, height: size + 13)
      v.font = .systemFont(ofSize: size, weight: strong ? .semibold : .regular)
      v.textColor = strong ? .labelColor : .secondaryLabelColor
      window.contentView?.addSubview(v)
    }
    label("添加一段日常用语", 391, 24, true)
    label("直接粘贴，按 ⌘ Return 收录。原文保存在本机，自动生成双拼训练样本。", 360, 14)
    let scroll = NSScrollView(frame: NSRect(x: 26, y: 140, width: 632, height: 208))
    scroll.borderType = .bezelBorder
    scroll.hasVerticalScroller = true
    edit.isRichText = false
    edit.allowsUndo = true
    edit.isAutomaticSpellingCorrectionEnabled = false
    edit.font = .systemFont(ofSize: 17)
    edit.textContainerInset = NSSize(width: 10, height: 10)
    edit.autoresizingMask = [.width]
    edit.isVerticallyResizable = true
    edit.maxSize = NSSize(width: 650, height: CGFloat.greatestFiniteMagnitude)
    edit.textContainer?.widthTracksTextView = true
    scroll.documentView = edit
    window.contentView?.addSubview(scroll)
    let reveal = NSButton()
    for (button, name, x, w, action) in [
      (reveal, "打开投放文件夹", 20, 140, #selector(openFolder)),
      (sync, "重新整理", 165, 108, #selector(rebuild)), (save, "收录这段文字", 511, 154, #selector(submit)),
    ] {
      button.title = name
      button.bezelStyle = .rounded
      button.frame = NSRect(x: x, y: 89, width: w, height: 36)
      button.target = self
      button.action = action
      window.contentView?.addSubview(button)
    }
    save.keyEquivalent = "\r"
    save.keyEquivalentModifierMask = [.command]
    status.frame = NSRect(x: 26, y: 40, width: 635, height: 42)
    status.font = .systemFont(ofSize: 13, weight: .medium)
    window.contentView?.addSubview(status)
    label("也可以把 TXT 或 Markdown 拖进投放文件夹，开着窗口就会自动整理。", 9, 13)
    window.makeKeyAndOrderFront(nil)
    window.makeFirstResponder(edit)
    NSApp.activate(ignoringOtherApps: true)
    poll()
    _ = Timer.scheduledTimer(
      timeInterval: 2, target: self, selector: #selector(poll), userInfo: nil, repeats: true)
    if CommandLine.arguments.contains("--check") {
      DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
        print(self.status.stringValue)
        exit(self.status.stringValue.contains("整句") ? 0 : 1)
      }
    }
  }
  @objc func poll() {
    guard process == nil else { return }
    guard
      let urls = try? FileManager.default.contentsOfDirectory(
        at: folder, includingPropertiesForKeys: [.contentModificationDateKey],
        options: .skipsHiddenFiles)
    else {
      status.stringValue = "未找到投放文件夹，请把应用放回 flytype/build 目录。"
      return
    }
    var stamp = [URL: Date]()
    for url in urls where ["txt", "md"].contains(url.pathExtension.lowercased()) {
      stamp[url] =
        (try? url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
    }
    if lastStamp != stamp {
      lastStamp = stamp
      rebuild()
    }
  }
  @objc func openFolder() { NSWorkspace.shared.open(folder) }
  @objc func rebuild() { run(nil) }
  @objc func submit() {
    guard !edit.string.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
      status.stringValue = "先粘贴一段文字。"
      return
    }
    run(edit.string)
  }
  func run(_ paste: String?) {
    guard process == nil else { return }
    let p = Process()
    p.currentDirectoryURL = root
    p.executableURL = root.appendingPathComponent(".venv/bin/python")
    p.arguments = ["-m", "training.corpus.inbox"] + (paste == nil ? [] : ["--paste"])
    let output = Pipe()
    let input = Pipe()
    p.standardOutput = output
    p.standardError = FileHandle.nullDevice
    p.standardInput = input
    process = p
    save.isEnabled = false
    sync.isEnabled = false
    edit.isEditable = paste == nil
    status.stringValue = "正在本机整理…"
    p.terminationHandler = { task in
      let text = String(data: output.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8)
      DispatchQueue.main.async {
        self.finish(task.terminationStatus == 0 ? text : nil, submitted: paste != nil)
      }
    }
    do { try p.run() } catch {
      finish(nil, submitted: false)
      return
    }
    DispatchQueue.global().async {
      if let paste { try? input.fileHandleForWriting.write(contentsOf: Data(paste.utf8)) }
      try? input.fileHandleForWriting.close()
    }
  }
  func finish(_ text: String?, submitted: Bool) {
    process = nil
    save.isEnabled = true
    sync.isEnabled = true
    edit.isEditable = true
    status.stringValue = text ?? "整理失败。原文仍保留。"
    if submitted, text != nil {
      edit.string = ""
      edit.undoManager?.removeAllActions()
      window.makeFirstResponder(edit)
    }
  }
  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

import Foundation
let raw = FileHandle.standardInput.readDataToEndOfFile()
guard let text = String(data: raw, encoding: .utf8),
      let simplified = text.applyingTransform(StringTransform("Traditional-Simplified"), reverse: false) else {
    exit(1)
}
FileHandle.standardOutput.write(Data(simplified.utf8))

// 读海报：每行文字带位置（左上角为 0,0），外加二维码内容。给 courses.py 用。
import Foundation
import Vision

let handler = VNImageRequestHandler(url: URL(fileURLWithPath: CommandLine.arguments[1]))
let words = VNRecognizeTextRequest()
words.recognitionLevel = .accurate
words.recognitionLanguages = ["zh-Hans", "en-US"]
words.usesLanguageCorrection = false
let codes = VNDetectBarcodesRequest()
do { try handler.perform([words, codes]) } catch {
    FileHandle.standardError.write(Data(error.localizedDescription.utf8))
    exit(1)
}
let lines: [[Any]] = (words.results ?? []).compactMap { seen in
    guard let text = seen.topCandidates(1).first?.string else { return nil }
    return [seen.boundingBox.minX, 1 - seen.boundingBox.midY, text]
}
let result: [String: Any] = ["lines": lines, "codes": (codes.results ?? []).compactMap { $0.payloadStringValue }]
// 云端机器的系统提示也会混进输出、不换行；结果另起一行
print("\n" + String(data: try! JSONSerialization.data(withJSONObject: result), encoding: .utf8)!)

// Run with the host Swift interpreter. Only read pixels from simctl's PNG.
import CoreML
import Foundation
import ImageIO
import Vision

func recognize(_ image: CGImage, level: VNRequestTextRecognitionLevel) throws -> [String] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = level
    request.recognitionLanguages = ["en-US"]
    request.usesLanguageCorrection = true
    // The narrow banner and the Review heading both fit above the fold.
    // Vision coordinates start at the bottom left.
    request.regionOfInterest = CGRect(x: 0, y: 0.5, width: 1, height: 0.5)
    for (stage, devices) in try request.supportedComputeStageDevices {
        for case .cpu(let cpu) in devices {
            request.setComputeDevice(.cpu(cpu), for: stage)
        }
    }
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
}

do {
    guard CommandLine.arguments.count == 2,
          let source = CGImageSourceCreateWithURL(
            URL(fileURLWithPath: CommandLine.arguments[1]) as CFURL, nil),
          CGImageSourceGetType(source) as String? == "public.png",
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
          image.height > image.width else {
        throw NSError(domain: "ClearSign", code: 1, userInfo: [
            NSLocalizedDescriptionKey: "Expected a portrait Simulator PNG"
        ])
    }
    let lines = try recognize(image, level: .accurate)
    FileHandle.standardOutput.write(try JSONEncoder().encode(lines))
} catch {
    FileHandle.standardError.write(Data("Vision OCR failed: \(error)\n".utf8))
    exit(1)
}

// Host only. This file does not belong to the UI test target.
import CoreGraphics
import Foundation

@main
struct HostChecks {
    static func main() {
        let viewport = CGRect(x: 0, y: 60, width: 430, height: 725)
        func rows(_ labels: [String], top: Int = 90) -> [ReportCheck.Line] {
            labels.enumerated().map { index, text in
                .init(text: text, frame: CGRect(x: 20, y: top + 32 * index, width: 390, height: 24))
            }
        }
        func check(_ test: ReportCheck, _ labels: [String], _ passes: Bool) {
            let result = test.evaluate(rows(labels), in: viewport)
            precondition((result == .ready) == passes, "\(test.name) unexpected outcome \(result)")
        }

        let cases: [ReportCheck] = [.ready, .attack, .findings, .noReview, .refused,
                                   .diff, .match, .candidate("candidate"), .invalidated("edited")]
        for item in cases {
            check(item, item.required, true)
            for label in item.required {
                check(item, item.required.filter { $0 != label }, false)
            }
            for label in item.forbidden {
                check(item, item.required + [label], false)
            }
        }

        let diff = ReportCheck.diff
        var swapped = diff.required
        swapped.swapAt(swapped.firstIndex(of: ReportCheck.listRecipient)!,
                       swapped.firstIndex(of: ReportCheck.proposedRecipient)!)
        check(diff, swapped, false)
        let lower = diff.required.map { $0 == ReportCheck.listRecipient ? $0.lowercased() : $0 }
        check(diff, lower, false)
        let match = ["No payment differences", "Chain 1 · 4 proposed transfers · Raw units",
                     "Stop. An unresolved finding remains. Do not sign."]
        check(.match, match, true)
        check(.match, Array(match.prefix(2)), false)
        check(.match, match + ["Payment 1 · recipient"], false)
        let candidate = ReportCheck.candidate("candidate")
        let input = candidate.required.map {
            $0 == ReportCheck.ensHash ? "{\"safeTxHash\":\"\($0)\"}" : $0
        }
        check(candidate, input, false)
        check(candidate, candidate.required.filter { $0 != "#1 SELECTOR_IS_NOT_BEHAVIOUR" }, false)
        check(.invalidated("empty"), ["No comparison yet", "BLIND"], false)
        check(.invalidated("empty"), ["No comparison yet", "Taldoko cannot fully interpret this"], false)
        check(.invalidated("empty"), ["No comparison yet", ReportCheck.ensHash], false)
        check(.noReview, ["The exact review appears here", "CRITICAL"], false)

        guard case .scroll(let down) = diff.evaluate(rows(diff.required, top: 830), in: viewport),
              case .scroll(let up) = diff.evaluate(rows(diff.required, top: -400), in: viewport),
              down > 0, up < 0 else { fatalError("Offscreen reports must request a scroll") }
        let separated = rows(Array(diff.required.dropLast())) + rows([ReportCheck.proposedRecipient], top: 3000)
        precondition(diff.evaluate(separated, in: viewport) != .ready)
        let otherTab = viewport.offsetBy(dx: viewport.width, dy: 0)
        precondition(diff.evaluate(rows(diff.required), in: otherTab) != .ready)
        print("Passed 9 report checks, missing and stale labels, exact values, order and viewport tests")
    }
}

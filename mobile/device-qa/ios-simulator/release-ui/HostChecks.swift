// Host only. This file does not belong to the UI test target.
import CoreGraphics
import Foundation

@main
struct HostChecks {
    // The two fixture files already use the editor's two-space JSON formatting,
    // with one extra newline at EOF. Recreate the demo independently in memory.
    static func checkEditors() throws {
        let fixtures = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../assets/fixtures")
        func editor(_ file: String) throws -> String {
            try String(contentsOf: fixtures.appendingPathComponent(file), encoding: .utf8)
                .trimmingCharacters(in: .newlines)
        }
        let list = try editor("payments.json")
        let original = try editor("safe-250.json")
        let before = ReportCheck.listRecipient.dropFirst(2).lowercased()
        let after = ReportCheck.proposedRecipient.dropFirst(2).lowercased()
        guard let record = try JSONSerialization.jsonObject(with: Data(original.utf8)) as? [String: Any],
              let data = record["data"] as? String, let first = data.range(of: before) else {
            fatalError("Expected the first ENS recipient in proposal.data")
        }
        var altered = data
        altered.replaceSubrange(first, with: after)
        let stale = original.replacingOccurrences(of: data, with: altered)
        let changed = stale.replacingOccurrences(of: ",\n  \"safeTxHash\": \"\(ReportCheck.originalHash)\"", with: "")
        let reversedList = list.replacingOccurrences(of: before, with: after)
        precondition(PaymentBatch.changed.matches(list: list, proposal: changed))
        precondition(PaymentBatch.original.matches(list: list, proposal: original))
        precondition(!PaymentBatch.changed.matches(list: list, proposal: stale))
        precondition(!PaymentBatch.changed.matches(list: list, proposal: original))
        precondition(!PaymentBatch.original.matches(list: list, proposal: changed))
        for batch in [PaymentBatch.changed, .original] {
            precondition(!batch.matches(list: reversedList, proposal: original))
            precondition(!batch.matches(list: reversedList, proposal: changed))
        }
    }

    static func main() throws {
        try checkEditors()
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
                                   .diff, .match, .candidate(.changed), .candidate(.original), .invalidated("edited")]
        for item in cases {
            check(item, item.required, true)
            for label in item.required {
                check(item, item.required.filter { $0 != label }, false)
            }
            for label in item.forbidden {
                check(item, item.required + [label], false)
            }
        }

        let before = "0x75d91395CD36f24f990bbdE69993cB20B96EcFa6"
        let after = "0x75d91395Cd36F24f990BBDe69993CB20B96eCfa7"
        let diff = ReportCheck.diff
        let card = ["Do not sign. An unresolved finding remains.",
                    "1 difference found", "Chain 1 · 4 proposed transfers · Raw units",
                    "Payment 1 · recipient", "Payment list", before, "Safe proposal", after]
        check(diff, card, true)
        check(diff, card + [after], true) // Also appears in the transfer list.
        var swapped = diff.required
        swapped.swapAt(swapped.firstIndex(of: ReportCheck.listRecipient)!,
                       swapped.firstIndex(of: ReportCheck.proposedRecipient)!)
        check(diff, swapped, false)
        let lower = diff.required.map { $0 == ReportCheck.listRecipient ? $0.lowercased() : $0 }
        check(diff, lower, false)
        let match = ["Do not sign. An unresolved finding remains.",
                     "No payment differences", "Chain 1 · 4 proposed transfers · Raw units"]
        for (test, labels) in [(diff, card), (ReportCheck.match, match)] {
            var late = labels
            late.swapAt(0, 1)
            check(test, late, false)
        }
        check(.match, match, true)
        check(.match, match + [before], true)
        check(.match, match + [after], false)
        check(.match, Array(match.prefix(2)), false)
        check(.match, match + ["Payment 1 · recipient"], false)
        let warning = ["BLIND", "Taldoko cannot fully interpret this", "SIGNING HASH", "#1 SELECTOR_IS_NOT_BEHAVIOUR"]
        let changed = "0x9e7bee87533b96f73e98d156bc8c4a0c9a9c7164358069de7d2ea664b400e694"
        let original = "0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb"
        for (batch, hash, other, status, opposite) in [
            (PaymentBatch.changed, changed, original, "Not supplied in record", "Matches record"),
            (.original, original, changed, "Matches record", "Not supplied in record")
        ] {
            let candidate = ReportCheck.candidate(batch)
            let valid = warning + [status, hash]
            check(candidate, valid, true)
            check(candidate, warning + [status, other], false)
            check(candidate, warning + [opposite, hash], false)
            check(candidate, warning + [status, "{\"safeTxHash\":\"\(hash)\"}"], false)
            check(candidate, valid + [other], false)
            check(candidate, valid + [opposite], false)
            check(candidate, valid.filter { $0 != "#1 SELECTOR_IS_NOT_BEHAVIOUR" }, false)
            for stale in [status, hash] {
                check(.invalidated("edited"), ["No comparison yet", stale], false)
                check(.refused, ReportCheck.refused.required + [stale], false)
            }
        }
        check(.invalidated("empty"), ["No comparison yet", "BLIND"], false)
        check(.invalidated("empty"), ["No comparison yet", "Taldoko cannot fully interpret this"], false)
        check(.noReview, ["The exact review appears here", "CRITICAL"], false)

        guard case .scroll(let down) = diff.evaluate(rows(diff.required, top: 830), in: viewport),
              case .scroll(let up) = diff.evaluate(rows(diff.required, top: -400), in: viewport),
              down > 0, up < 0 else { fatalError("Offscreen reports must request a scroll") }
        let separated = rows(Array(diff.required.dropLast())) + rows([ReportCheck.proposedRecipient], top: 3000)
        precondition(diff.evaluate(separated, in: viewport) != .ready)
        let otherTab = viewport.offsetBy(dx: viewport.width, dy: 0)
        precondition(diff.evaluate(rows(diff.required), in: otherTab) != .ready)
        for interruption in [ReportCheck.Outcome.scroll(100), .missing("BLIND"), .conflict("stale")] {
            var confirmation = ReportCheck.Confirmation()
            precondition(!confirmation.accepts(.ready))
            precondition(!confirmation.accepts(interruption))
            precondition(!confirmation.accepts(.ready))
            precondition(confirmation.accepts(.ready))
        }
        print("Passed both input pairs, \(cases.count) report checks, stale labels, order, viewport and flash tests")
    }
}

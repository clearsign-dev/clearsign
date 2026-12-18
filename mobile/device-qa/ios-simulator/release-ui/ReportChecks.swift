import CoreGraphics
import Foundation

// One observation comes from one accessibility snapshot. Inputs and keyboards
// never contribute report text, even when they contain the correct signing hash.
struct ReportCheck {
    struct Line {
        let text: String
        let frame: CGRect
    }

    enum Outcome: Equatable {
        case ready
        case scroll(CGFloat)
        case missing(String)
        case conflict(String)
    }

    let name: String
    let required: [String]
    let forbidden: Set<String>
    let ordered: [String]

    init(_ name: String, _ required: [String], excluding: Set<String> = [], ordered: [String] = []) {
        self.name = name
        self.required = required + ordered
        self.forbidden = excluding
        self.ordered = ordered
    }

    func evaluate(_ lines: [Line], in viewport: CGRect) -> Outcome {
        if let stale = lines.first(where: { forbidden.contains($0.text) }) {
            return .conflict("Unexpected label \(stale.text)")
        }
        var rows = [String: CGRect]()
        var region = CGRect.null
        for label in required {
            // The proposed address occurs again much later in the transfer list.
            // Use the first rendered occurrence and require the entire diff together.
            guard let line = lines.first(where: { $0.text == label && !$0.frame.isEmpty }) else {
                return .missing(label)
            }
            rows[label] = line.frame
            region = region.union(line.frame)
        }
        let heights = ordered.compactMap { rows[$0]?.midY }
        guard zip(heights, heights.dropFirst()).allSatisfy({ $0 < $1 }) else {
            return .conflict("Payment list and proposal are out of order")
        }
        guard !viewport.isEmpty, region.height <= viewport.height + 4,
              region.minX >= viewport.minX - 2, region.maxX <= viewport.maxX + 2 else {
            return .conflict("Report does not fit the visible scroll area")
        }
        if region.minY < viewport.minY - 2 || region.maxY > viewport.maxY + 2 {
            return .scroll(region.midY - viewport.midY)
        }
        return .ready
    }

    static let attackHash = "0xb3476d061aeb8fc1d605a873c483a2402d88a68a9cdd1a8b47655dd55ba004f8"
    static let ensHash = "0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb"
    static let listRecipient = "0x75d91395Cd36F24f990BBDe69993CB20B96eCfa7"
    static let proposedRecipient = "0x75d91395CD36f24f990bbdE69993cB20B96EcFa6"
    static let stop = "Stop. An unresolved finding remains. Do not sign."
    static let blindTitle = "Taldoko cannot fully interpret this"
    static let warning = "#1 SELECTOR_IS_NOT_BEHAVIOUR"
    static let transferCount = "Chain 1 · 4 proposed transfers · Raw units"
    static let difference = "Payment 1 · recipient"
    static let changed = "1 difference found"
    static let matched = "No payment differences"
    static let empty = "No comparison yet"

    static let ready = ReportCheck("01-engine", [
        "Taldoko", "Rust engine loaded. Reviews stay on this device.", "Review the signed fields"
    ])
    static let attack = ReportCheck("02-bybit", [
        "CRITICAL", "Do not approve this transaction", "SIGNING HASH", "Matches record",
        attackHash, "Safe v1.1.x or v1.2.0", "Domain is not chain-bound"
    ], excluding: ["REFUSED"])
    static let findings = ReportCheck("03-bybit-findings", [
        "#1 SAFE_DELEGATECALL", "#2 SIGNATURE_NOT_CHAIN_BOUND", "#3 COMPARE_SAFE_TX_HASH"
    ])
    static let noReview = ReportCheck("04-domain-changed", ["The exact review appears here"],
        excluding: ["CRITICAL", "REFUSED", "SIGNING HASH", attackHash, "#1 SAFE_DELEGATECALL"])
    static let refused = ReportCheck("05-wrong-domain", ["REFUSED", "Review refused"],
        excluding: ["CRITICAL", "SIGNING HASH", "Matches record", attackHash])
    static let diff = ReportCheck("06-recipient-changed", [changed, transferCount, stop],
        excluding: [matched, empty],
        ordered: [difference, "Payment list", listRecipient, "Safe proposal", proposedRecipient])
    static let match = ReportCheck("08-match", [matched, transferCount, stop],
        excluding: [changed, difference, listRecipient, empty])
    static func candidate(_ name: String) -> ReportCheck {
        ReportCheck(name, [
            "BLIND", blindTitle, "SIGNING HASH",
            "Matches record", ensHash, warning
        ], excluding: ["CRITICAL", "REFUSED", "Comparison stopped", empty])
    }
    static func invalidated(_ name: String) -> ReportCheck {
        ReportCheck(name, [empty], excluding: [
            changed, matched, difference, listRecipient, proposedRecipient, "BLIND", blindTitle, warning,
            "SIGNING HASH", "Matches record", ensHash, stop, "Comparison stopped", "Proposed transfers"
        ])
    }
}

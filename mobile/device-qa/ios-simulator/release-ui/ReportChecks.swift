import CoreGraphics
import CryptoKit
import Foundation

enum PaymentBatch {
    case changed, original

    // SHA-256 of each editor's JSON.stringify(value, null, 2) UTF-8 bytes.
    // These pin the demo inputs separately from the Safe signing hashes below.
    func matches(list: String, proposal: String) -> Bool {
        func digest(_ text: String) -> String {
            SHA256.hash(data: Data(text.utf8)).map { String(format: "%02x", $0) }.joined()
        }
        let expected = self == .changed
            ? "37ad067ae7684f803db4c1b5eb51d94245b1e03e0c20f89009226861a5a88cd7"
            : "0adce221ee1c4c05e4a6d356c7ebe29034aa9588f23ea1d6bf952cdd95609a1e"
        return digest(list) == "de73afc0a7a89e27167bea34e64209c2d2facbfd135cbc3b0dae98e1eed3368d"
            && digest(proposal) == expected
    }
}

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

    // Never capture a report that appeared in just one frame during a transition.
    struct Confirmation {
        private var previousReady = false

        mutating func accepts(_ outcome: Outcome) -> Bool {
            defer { previousReady = outcome == .ready }
            return previousReady && outcome == .ready
        }
    }

    let name: String
    let required: [String]
    let forbidden: Set<String>
    let ordered: [String]

    init(_ name: String, _ required: [String], excluding: [String] = [], ordered: [String] = []) {
        self.name = name
        self.required = required + ordered
        self.forbidden = Set(excluding)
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
            return .conflict("Payment warning or comparison rows are out of order")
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
    static let changedHash = "0x9e7bee87533b96f73e98d156bc8c4a0c9a9c7164358069de7d2ea664b400e694"
    static let originalHash = "0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb"
    static let listRecipient = "0x75d91395CD36f24f990bbdE69993cB20B96EcFa6"
    static let proposedRecipient = "0x75d91395Cd36F24f990BBDe69993CB20B96eCfa7"
    static let confirmed = "Matches record"
    static let unconfirmed = "Not supplied in record"
    static let stop = "Do not sign. An unresolved finding remains."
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
        "CRITICAL", "Do not approve this transaction", "SIGNING HASH", confirmed,
        attackHash, "Safe v1.1.x or v1.2.0", "Domain is not chain-bound"
    ], excluding: ["REFUSED", unconfirmed, changedHash, originalHash])
    static let findings = ReportCheck("03-bybit-findings", [
        "#1 SAFE_DELEGATECALL", "#2 SIGNATURE_NOT_CHAIN_BOUND", "#3 COMPARE_SAFE_TX_HASH"
    ])
    static let noReview = ReportCheck("04-domain-changed", ["The exact review appears here"],
        excluding: ["CRITICAL", "REFUSED", "SIGNING HASH", confirmed, unconfirmed, attackHash, "#1 SAFE_DELEGATECALL"])
    static let refused = ReportCheck("05-wrong-domain", [
        "REFUSED", "Review refused",
        "the hash in this file does not match the fields in it under the version given. Check the version, and do not sign until they agree"
    ], excluding: ["CRITICAL", "SIGNING HASH", confirmed, unconfirmed, attackHash, changedHash, originalHash])

    // The address ending in 6 legitimately reappears in the original transfer list.
    private static let changedOnly = [changed, difference, proposedRecipient, changedHash, unconfirmed]
    private static let originalOnly = [matched, originalHash, confirmed]
    private static let paymentErrors = ["CRITICAL", "REFUSED", "Comparison stopped", empty, attackHash]
    static let diff = ReportCheck("06-recipient-changed", [],
        excluding: paymentErrors + originalOnly,
        ordered: [stop, changed, transferCount, difference, "Payment list", listRecipient, "Safe proposal", proposedRecipient])
    static let match = ReportCheck("08-match", [],
        excluding: paymentErrors + changedOnly,
        ordered: [stop, matched, transferCount])
    static func candidate(_ batch: PaymentBatch) -> ReportCheck {
        let isChanged = batch == .changed
        return ReportCheck(isChanged ? "07-changed-warning" : "09-matched-warning", [
            "BLIND", blindTitle, "SIGNING HASH", isChanged ? unconfirmed : confirmed,
            isChanged ? changedHash : originalHash, warning
        ], excluding: paymentErrors + (isChanged ? originalOnly : changedOnly))
    }
    static func invalidated(_ name: String) -> ReportCheck {
        ReportCheck(name, [empty], excluding: changedOnly + originalOnly + [
            listRecipient, transferCount, "BLIND", blindTitle, warning, "SIGNING HASH", stop,
            "Comparison stopped", "Proposed transfers", "REFUSED", "CRITICAL", attackHash
        ])
    }
}

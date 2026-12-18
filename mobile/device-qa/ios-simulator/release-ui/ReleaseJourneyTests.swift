import CoreGraphics
import Foundation
import XCTest
import XCUIAutomation

private struct JourneyFailure: Error, CustomStringConvertible {
    let description: String
    init(_ message: String) { description = message }
}

final class ReleaseJourneyTests: XCTestCase {
    // A single serial journey keeps the launch already checked by simctl and Vision.
    @MainActor
    func testPublicExamples() throws {
        continueAfterFailure = false
        let app = XCUIApplication(bundleIdentifier: "dev.clearsign.mobile")
        switch app.state {
        case .runningForeground, .runningBackground, .runningBackgroundSuspended: break
        default: throw JourneyFailure("The app from the launch check is no longer running")
        }
        app.activate()
        guard app.wait(for: .runningForeground, timeout: 15) else {
            throw JourneyFailure("Taldoko did not enter the foreground")
        }
        let ui = Phone(app: app, test: self)
        do {
            try ui.expect(.ready)
            try ui.tap("Load attack example")
            try ui.review()
            try ui.expect(.attack)
            try ui.expect(.findings)
            try ui.tap("v1.3+", above: true)
            try ui.expect(.noReview)
            try ui.review()
            try ui.expect(.refused)
            try ui.tap("Clear transaction", above: true)

            // The two sample actions trigger native comparisons themselves.
            try ui.tap("Payments", anyRole: true)
            try ui.tap("Load payment example")
            try ui.expect(.diff)
            try ui.expect(.candidate(.changed))
            try ui.expectInputs(.changed)
            try ui.tap("Original batch", above: true)
            try ui.expect(.match)
            try ui.expect(.candidate(.original))
            try ui.expectInputs(.original)

            try ui.edit("Payment list JSON", checkpoint: "10-list-edited")
            try ui.tap("Clear payments", above: true)
            try ui.tap("Load payment example")
            try ui.expect(.diff, name: "11-reloaded")
            try ui.expect(.candidate(.changed), name: "11-reloaded-warning")
            try ui.expectInputs(.changed)
            try ui.edit("Proposed Safe JSON", checkpoint: "12-proposal-edited")
            try ui.tap("Clear payments", above: true)
            try ui.expect(.invalidated("13-cleared"))
        } catch {
            if app.state == .runningForeground { ui.capture("failure") }
            throw error
        }
    }
}

@MainActor
private struct Phone {
    let app: XCUIApplication
    let test: XCTestCase

    func capture(_ name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        test.add(attachment)
    }

    // The transaction button has an icon before its label. No other label uses a suffix.
    func review() throws {
        let query = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "Review transaction"))
        try reveal(query.firstMatch, "Review transaction", above: false)
        query.firstMatch.tap()
    }

    func tap(_ label: String, above: Bool = false, anyRole: Bool = false) throws {
        let query = anyRole ? app.descendants(matching: .any) : app.buttons
        let control = query.matching(NSPredicate(format: "label == %@", label)).firstMatch
        try reveal(control, label, above: above)
        control.tap()
    }

    func expectInputs(_ batch: PaymentBatch) throws {
        // Walk back up from the report, inspecting the lower editor first.
        func read(_ label: String) throws -> String {
            let editor = app.textViews.matching(NSPredicate(format: "label == %@", label)).firstMatch
            try reveal(editor, label, above: true)
            guard let text = editor.value as? String else { throw JourneyFailure("Missing input in \(label)") }
            return text
        }
        let proposal = try read("Proposed Safe JSON")
        let list = try read("Payment list JSON")
        guard batch.matches(list: list, proposal: proposal) else {
            throw JourneyFailure("Unexpected input pair for the \(batch) batch")
        }
    }

    func edit(_ label: String, checkpoint: String) throws {
        let editor = app.textViews.matching(NSPredicate(format: "label == %@", label)).firstMatch
        try reveal(editor, label, above: true)
        guard let original = editor.value as? String, original.contains("\"nonce\"") else {
            throw JourneyFailure("Expected example JSON in \(label)")
        }
        editor.tap()
        editor.typeText("z")
        guard let current = editor.value as? String, current != original, current.contains("z") else {
            throw JourneyFailure("The keystroke did not change \(label)")
        }
        // No recompute or clear action may occur between the edit and this observation.
        try expect(.invalidated(checkpoint))
    }

    private func reveal(_ control: XCUIElement, _ name: String, above: Bool) throws {
        let scroll = app.scrollViews.firstMatch
        _ = control.waitForExistence(timeout: 4)
        for attempt in 0...8 {
            if control.exists && control.isEnabled && control.isHittable { return }
            guard attempt < 8, scroll.exists else { break }
            let bounds = scroll.frame.intersection(app.frame)
            let delta = control.exists && !control.frame.isEmpty
                ? control.frame.midY - bounds.midY
                : bounds.height * (above ? -0.45 : 0.45)
            try move(delta, in: bounds)
        }
        throw JourneyFailure("Missing, disabled or covered control \(name)")
    }

    func expect(_ check: ReportCheck, name: String? = nil) throws {
        let scroll = app.scrollViews.firstMatch
        guard scroll.waitForExistence(timeout: 6) else { throw JourneyFailure("No page scroll view") }
        let deadline = ProcessInfo.processInfo.systemUptime + 25
        var details = "No snapshot"
        var moves = 0
        var misses = 0
        var confirmation = ReportCheck.Confirmation()
        repeat {
            guard app.state == .runningForeground else { throw JourneyFailure("Taldoko lost focus") }
            let tree = try scroll.snapshot()
            let bounds = tree.frame.intersection(app.frame)
            var lines = [ReportCheck.Line]()
            collect(tree, into: &lines)
            let outcome = check.evaluate(lines, in: bounds)
            if confirmation.accepts(outcome) {
                capture(name ?? check.name)
                return
            }
            switch outcome {
            case .ready:
                details = "Waiting for a second complete snapshot"
                RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.25))
            case .scroll(let distance):
                details = "Report outside viewport"
                guard moves < 8 else { throw JourneyFailure("\(check.name) — \(details)") }
                try move(distance, in: bounds)
                moves += 1
            case .conflict(let reason):
                details = reason
                RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.25))
            case .missing(let label):
                details = "Missing label \(label)"
                misses += 1
                // The first report normally scrolls into view automatically. Later
                // findings and the empty state may be below the AX snapshot.
                if misses.isMultiple(of: 5), moves < 5 {
                    try move(bounds.height * 0.32, in: bounds)
                    moves += 1
                } else {
                    RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.25))
                }
            }
        } while ProcessInfo.processInfo.systemUptime < deadline
        throw JourneyFailure("\(check.name) — \(details)")
    }

    private func collect(_ item: any XCUIElementSnapshot, into lines: inout [ReportCheck.Line]) {
        switch item.elementType {
        case .textView, .textField, .secureTextField, .keyboard:
            return
        default:
            if !item.label.isEmpty { lines.append(.init(text: item.label, frame: item.frame)) }
            for child in item.children { collect(child, into: &lines) }
        }
    }

    // Drag in the page margin, outside the two independently scrolling text views.
    // Use measured bounds and a short hold to keep momentum from skipping a report.
    private func move(_ distance: CGFloat, in bounds: CGRect) throws {
        let window = app.frame
        guard bounds.height > 100, window.height > 0 else { throw JourneyFailure("Invalid viewport") }
        let amount = min(bounds.height * 0.56, max(36, abs(distance)))
        let half = (distance > 0 ? amount : -amount) / 2
        func point(_ y: CGFloat) -> XCUICoordinate {
            app.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: (y - window.minY) / window.height))
        }
        point(bounds.midY + half).press(
            forDuration: 0.06, thenDragTo: point(bounds.midY - half),
            withVelocity: .default, thenHoldForDuration: 0.15)
    }
}

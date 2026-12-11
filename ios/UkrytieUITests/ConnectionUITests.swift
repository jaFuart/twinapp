import XCTest

final class ConnectionUITests: XCTestCase {
    override func setUpWithError() throws { continueAfterFailure = false }

    @MainActor func testInvalidPairingStaysOnConnectionScreen() {
        let app = XCUIApplication()
        app.launch()
        let input = app.descendants(matching: .any).matching(identifier: "pair.input").firstMatch
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        input.tap()
        input.typeText("invalid")
        let connect = app.buttons["pair.connect"]
        if !connect.isHittable { app.swipeUp() }
        connect.tap()
        let error = app.descendants(matching: .any).matching(identifier: "request.error").firstMatch
        XCTAssertTrue(error.waitForExistence(timeout: 5))
        XCTAssertTrue(input.exists)
        XCTAssertFalse(app.buttons["account.login"].exists)
    }

    @MainActor func testCameraLinkPreviewsServerBeforeConnecting() throws {
        guard #available(iOS 16.4, *) else { throw XCTSkip("Opening test URLs requires iOS 16.4.") }
        let app = XCUIApplication(bundleIdentifier: "ru.ukrytie.ios")
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let local = "https://192.168.1.20:8443"
        let link = try XCTUnwrap(URL(string: "ukrytie://connect?url=https%3A%2F%2F192.168.1.20%3A8443%23"
            + String(repeating: "a", count: 64)))
        let preview = app.descendants(matching: .any).matching(identifier: "pair.preview").firstMatch
        let connect = app.buttons["pair.connect"]
        app.launch()
        XCTAssertTrue(connect.waitForExistence(timeout: 10), "Pairing form did not launch")
        XCUIDevice.shared.press(.home)
        XCUIDevice.shared.system.open(link)
        for owner in [springboard, app] {
            let alert = owner.alerts.firstMatch
            if alert.waitForExistence(timeout: 2) {
                let open = alert.buttons.matching(NSPredicate(format: "label IN %@", ["Open", "Открыть"])).firstMatch
                if open.exists { open.tap(); break }
            }
        }
        @MainActor func details() -> String {
            let hierarchy = app.state == .runningForeground ? String(app.debugDescription.prefix(8000)) : "not foreground"
            let prompts = springboard.alerts.allElementsBoundByIndex.map { $0.debugDescription }.joined(separator: "\n")
            return "App state \(app.state.rawValue); app hierarchy \(hierarchy); SpringBoard alerts \(prompts)"
        }
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 12), "QR handoff did not activate the app. \(details())")
        XCTAssertTrue(preview.waitForExistence(timeout: 15), "QR handoff produced no server preview. \(details())")
        XCTAssertEqual(preview.value as? String, local, "The preview showed a different server")
        XCTAssertTrue(connect.exists && connect.isEnabled, "Connecting must require a tap after scanning")
        XCTAssertFalse(app.buttons["account.login"].exists, "Opening a link unexpectedly left the consent screen")
        app.terminate()
        app.launch()
        XCTAssertTrue(connect.waitForExistence(timeout: 10), "An unconfirmed server was persisted")
        XCTAssertFalse(preview.exists, "An unconfirmed preview survived relaunch")
    }
}

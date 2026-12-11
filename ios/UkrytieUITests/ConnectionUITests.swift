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
        let app = XCUIApplication()
        let local = "https://192.168.1.20:8443"
        let link = try XCTUnwrap(URL(string: "ukrytie://connect?url=https%3A%2F%2F192.168.1.20%3A8443%23"
            + String(repeating: "a", count: 64)))
        let preview = app.descendants(matching: .any).matching(identifier: "pair.preview").firstMatch
        let connect = app.buttons["pair.connect"]
        app.launch()
        XCTAssertTrue(connect.waitForExistence(timeout: 10), "Pairing form did not launch")
        app.open(link)
        XCTAssertTrue(preview.waitForExistence(timeout: 15), "The QR link did not produce a server preview")
        XCTAssertEqual(preview.value as? String, local, "The preview showed a different server")
        XCTAssertTrue(connect.exists && connect.isEnabled, "Connecting must require a tap after scanning")
        XCTAssertFalse(app.buttons["account.login"].exists, "Opening a link unexpectedly left the consent screen")
        app.terminate()
        app.launch()
        XCTAssertTrue(connect.waitForExistence(timeout: 10), "An unconfirmed server was persisted")
        XCTAssertFalse(preview.exists, "An unconfirmed preview survived relaunch")
    }
}

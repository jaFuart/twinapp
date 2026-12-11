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
        var link = URLComponents()
        link.scheme = "ukrytie"
        link.host = "connect"
        link.queryItems = [URLQueryItem(name: "url", value: local + "#" + String(repeating: "a", count: 64))]
        app.open(try XCTUnwrap(link.url))
        XCTAssertTrue(app.staticTexts[local].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["pair.connect"].isEnabled)
        XCTAssertFalse(app.buttons["account.login"].exists)
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["pair.connect"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["pair.connect"].isEnabled)
    }
}

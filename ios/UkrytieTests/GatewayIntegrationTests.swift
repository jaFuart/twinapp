import XCTest
@testable import Ukrytie

final class GatewayIntegrationTests: XCTestCase {
    private struct Fixture: Decodable {
        let pairing: String
        let email: String
        let password: String
        let cardID: UUID
        let code: String
    }

    private func fixture() throws -> Fixture {
        guard let file = Bundle(for: Self.self).url(forResource: "GeneratedTestGateway", withExtension: "json") else {
            if ProcessInfo.processInfo.environment["UKRYTIE_EXPECT_GATEWAY"] == "1" {
                throw CocoaError(.fileNoSuchFile)
            }
            throw XCTSkip("Start the disposable HTTPS backend to run this integration test.")
        }
        return try JSONDecoder().decode(Fixture.self, from: Data(contentsOf: file))
    }

    func testPinnedServerSessionCardAndInbox() async throws {
        let fixture = try fixture()
        let pairing = try Pairing(fixture.pairing)
        let client = APIClient(pairing: pairing)
        try await client.checkConnection()
        let outcome = try await client.login(email: fixture.email, password: fixture.password)
        guard case .signedIn = outcome else { return XCTFail("Expected a session") }
        let key = UUID()
        let card = try await client.createCard(label: "Создано с iPhone", site: nil, idempotencyKey: key)
        let retry = try await client.createCard(label: "Создано с iPhone", site: nil, idempotencyKey: key)
        XCTAssertEqual(card.id, retry.id)
        XCTAssertTrue(card.address?.contains("@") == true)
        let page = try await client.cards()
        XCTAssertTrue(page.items.contains { $0.id == card.id })
        let favorite = try await client.organize(card, star: true, category: "Работа")
        XCTAssertTrue(favorite.visible(in: "star"))
        XCTAssertEqual(favorite.organizer?.category, "Работа")
        let hidden = try await client.organize(favorite, folder: "ignored")
        XCTAssertFalse(hidden.visible(in: "star"))
        XCTAssertTrue(hidden.visible(in: "ignored"))
        do {
            _ = try await client.organize(favorite, folder: "trash")
            XCTFail("Accepted an outdated organizer edit")
        } catch let error as APIError { XCTAssertEqual(error.status, 409) }
        let archived = try await client.organize(hidden, folder: "trash")
        XCTAssertEqual(archived.state, "disabled")
        let restored = try await client.organize(archived, folder: "active")
        XCTAssertTrue(restored.visible(in: "active"))
        XCTAssertEqual(restored.state, "disabled")
        let saved = try await client.card(id: fixture.cardID)
        let inbox = try await client.inbox(cardID: saved.id)
        let first = try XCTUnwrap(inbox.items.first)
        let letter = try await client.message(cardID: saved.id, id: first.id)
        XCTAssertEqual(letter.verificationCode, fixture.code)
        let refreshed = try await client.inbox(cardID: saved.id)
        XCTAssertTrue(refreshed.items.first(where: { $0.id == first.id })?.read == true)
        try await client.logout()
        do {
            _ = try await client.cards()
            XCTFail("A logged-out client must not access cards")
        } catch { }
    }

    func testRejectsWrongFingerprint() async throws {
        let config = try fixture()
        let incorrect = try Pairing(String(config.pairing.prefix(while: { $0 != "#" })) + "#" + String(repeating: "0", count: 64))
        let client = APIClient(pairing: incorrect)
        do {
            try await client.checkConnection()
            XCTFail("Connection with an incorrect certificate fingerprint succeeded")
        } catch { }
    }
}

import Foundation
import XCTest
@testable import Ukrytie

private final class GatewayStub: URLProtocol {
    static let card = UUID(uuidString: "00000000-0000-4000-8000-000000000001")!
    static let mail = UUID(uuidString: "00000000-0000-4000-8000-000000000002")!
    static let key = UUID(uuidString: "00000000-0000-4000-8000-000000000003")!
    static let csrf = String(repeating: "a", count: 64)
    static let cookie = "ukrytie_session=" + String(repeating: "x", count: 43)
    static let origin = "https://10.1.2.3:8443"

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let url = request.url!
        let cookie = request.value(forHTTPHeaderField: "Cookie")
        let origin = request.value(forHTTPHeaderField: "Origin")
        let csrf = request.value(forHTTPHeaderField: "X-CSRF-Token")
        let properRead = cookie == Self.cookie && csrf == nil && request.httpMethod == "GET"
        let properWrite = cookie == Self.cookie && csrf == Self.csrf && origin == Self.origin && request.httpMethod == "POST"
        let anonymousPost = cookie == nil && csrf == nil && origin == Self.origin && request.httpMethod == "POST"
        let id = Self.card.uuidString.lowercased(), mail = Self.mail.uuidString.lowercased()
        var headers = ["Content-Type": "application/json"]
        var status = 200
        let payload: [String: Any]
        switch url.path {
        case "/api/v1/auth/login" where anonymousPost:
            payload = ["mfa_required": true, "token": "test-challenge"]
        case "/api/v1/auth/login/mfa" where anonymousPost:
            payload = ["id": id, "csrf_token": Self.csrf]
            headers["Set-Cookie"] = Self.cookie + "; Path=/api/v1; Secure; HttpOnly"
        case "/api/v1/identities" where properWrite && request.value(forHTTPHeaderField: "Idempotency-Key") == Self.key.uuidString.lowercased():
            payload = ["id": id, "label": "Личная", "site_host": "site.test", "email_alias": ["state": "active", "address": "shop@alias.test"]]
        case "/api/v1/messages/" + mail where properRead:
            payload = ["id": mail, "identity_id": id, "created_at": 1, "direction": "in", "state": "inbox",
                       "read": false, "sender": "shop@example.test", "subject": "Код", "body_text": "Код 001234", "verification_code": "001234"]
        case "/api/v1/messages/" + mail + "/read" where properWrite:
            payload = ["read": true]
        case "/api/v1/identities" where properRead:
            status = 401
            payload = ["error": ["code": "TEST_EXPIRED", "message": "Сеанс истёк"]]
        default:
            status = 400
            payload = ["error": ["code": "TEST_REQUEST", "message": "Неожиданный запрос"]]
        }
        let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: try! JSONSerialization.data(withJSONObject: payload))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

final class APIClientTests: XCTestCase {
    func testMFARequestsCarryScopedCredentialsAndExpire() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [GatewayStub.self]
        let pairing = try Pairing(GatewayStub.origin + "#" + String(repeating: "a", count: 64))
        let api = APIClient(pairing: pairing, configuration: configuration)
        let result = try await api.login(email: "test@example.test", password: "test-password")
        XCTAssertEqual(result, .mfaRequired("test-challenge"))
        try await api.mfa(token: "test-challenge", code: "123456")
        let card = try await api.createCard(label: "Личная", site: "site.test", idempotencyKey: GatewayStub.key)
        XCTAssertEqual(card.address, "shop@alias.test")
        let message = try await api.message(cardID: card.id, id: GatewayStub.mail)
        XCTAssertEqual(message.verificationCode, "001234")
        XCTAssertTrue(message.read)
        do {
            _ = try await api.message(cardID: UUID(), id: GatewayStub.mail)
            XCTFail("Accepted an unrelated card's message")
        } catch let error as APIError { XCTAssertEqual(error.code, "INVALID_RESPONSE") }
        for code in ["TEST_EXPIRED", "AUTH_REQUIRED"] {
            do {
                _ = try await api.cards()
                XCTFail("Expired session remained active")
            } catch let error as APIError {
                XCTAssertEqual(error.status, 401)
                XCTAssertEqual(error.code, code)
            }
        }
        await api.close()
    }
}

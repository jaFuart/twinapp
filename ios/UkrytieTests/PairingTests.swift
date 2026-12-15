import CryptoKit
import Security
import XCTest
@testable import Ukrytie

final class PairingTests: XCTestCase {
    private let pin = String(repeating: "a2", count: 32)

    func testWiFiLinkRoundTrip() throws {
        let plain = "https://192.168.7.10:8443#" + pin.uppercased()
        let escaped = try XCTUnwrap(plain.addingPercentEncoding(withAllowedCharacters: .alphanumerics))
        let pairing = try Pairing("ukrytie://connect?url=" + escaped)
        XCTAssertEqual(pairing, try Pairing("twinapp://connect?url=" + escaped))
        XCTAssertEqual(pairing, try Pairing(plain))
        XCTAssertEqual(pairing.savedValue, "https://192.168.7.10:8443#" + pin)
        XCTAssertEqual(try Pairing("https://10.1.2.3:443#" + pin).origin, "https://10.1.2.3")
        XCTAssertNoThrow(try Pairing("https://172.31.0.2#" + pin))
    }

    func testPublicOriginIsExplicitAndSeparateFromPairingLinks() throws {
        XCTAssertEqual(Pairing.publicServer.savedValue, "https://twinapp.ru")
        XCTAssertEqual(try Pairing.restore("https://twinapp.ru"), .publicServer)
        XCTAssertThrowsError(try Pairing("https://twinapp.ru"))
        XCTAssertThrowsError(try Pairing("twinapp://connect?url=https%3A%2F%2Ftwinapp.ru"))
        for value in ["https://twinapp.ru#" + pin, "https://twinapp.ru.evil.test", "https://twinapp.ru@evil.test",
                      "http://twinapp.ru", "https://twinapp.ru:444", "https://twinapp.ru/"] {
            XCTAssertThrowsError(try Pairing.restore(value))
        }
    }

    func testRejectsPublicAmbiguousAndIncompleteLinks() {
        for authority in ["127.0.0.1", "8.8.8.8", "localhost", "172.32.0.1", "172.15.0.1", "192.168.0.256",
                          "192.168.01.1", "10.1.2.3:0", "10.1.2.3:65536", "name@10.1.2.3", "10.1.2.3/",
                          "10.1.2.3?x=y", "10.0.1.2.3", "[::1]"] {
            XCTAssertThrowsError(try Pairing("https://" + authority + "#" + pin), authority)
        }
        XCTAssertThrowsError(try Pairing("http://192.168.1.2#" + pin))
        XCTAssertThrowsError(try Pairing("https://192.168.1.2"))
        XCTAssertThrowsError(try Pairing("https://192.168.1.2#" + pin.dropLast()))
        XCTAssertThrowsError(try Pairing("ukrytie://connect?url=https%3A%2F%2F10.0.1.2%23" + pin + "&url=x"))
    }

    func testTrustRequiresMatchingLeafHostAndDate() throws {
        // Public test certificate for 192.168.1.20, valid in 2024.
        let der = try XCTUnwrap(Data(base64Encoded: "MIIBbzCCARWgAwIBAgIBKjAKBggqhkjOPQQDAjAdMRswGQYDVQQDDBJUZXN0IFdpLUZpIGdhdGV3YXkwHhcNMjQwMTAxMDAwMDAwWhcNMjQxMjMxMDAwMDAwWjAdMRswGQYDVQQDDBJUZXN0IFdpLUZpIGdhdGV3YXkwWTATBgcqhkjOPQIBBggqhkjOPQMBBwNCAASkDnjKoQnaOcg1pLoVrdNnt3cJlXVfGetMNAV8KDTveI7f/4eFCFLkx+O+3UJW5aGC1H/69/uD2yutv4Wv/iuYo0YwRDAMBgNVHRMBAf8EAjAAMA8GA1UdEQQIMAaHBMCoARQwEwYDVR0lBAwwCgYIKwYBBQUHAwEwDgYDVR0PAQH/BAQDAgeAMAoGCCqGSM49BAMCA0gAMEUCIBzEpSYfwT1PNwELvBUh79sW199Rl12/ABmIHgJjQ+gvAiEArJ4UzI8/ghHrsn11HrxVxOtn2iOXlqHgAwVWOwJqjLk="))
        let cert = try XCTUnwrap(SecCertificateCreateWithData(nil, der as CFData))
        let fingerprint = SHA256.hash(data: der).map { String(format: "%02x", $0) }.joined()
        func accepts(_ host: String, _ digest: String, _ timestamp: Double) throws -> Bool {
            let pairing = try Pairing("https://" + host + "#" + digest)
            var trustRef: SecTrust?
            XCTAssertEqual(SecTrustCreateWithCertificates(cert, SecPolicyCreateSSL(true, host as CFString),
                                                         &trustRef), errSecSuccess)
            let trust = try XCTUnwrap(trustRef)
            XCTAssertEqual(SecTrustSetVerifyDate(trust, Date(timeIntervalSince1970: timestamp) as CFDate), errSecSuccess)
            return GatewayTrust(pairing).accepts(trust)
        }
        let mid2024 = 1_719_792_000.0
        XCTAssertTrue(try accepts("192.168.1.20", fingerprint, mid2024))
        XCTAssertFalse(try accepts("192.168.1.21", fingerprint, mid2024))
        XCTAssertFalse(try accepts("192.168.1.20", pin, mid2024))
        XCTAssertFalse(try accepts("192.168.1.20", fingerprint, 1_750_000_000))
    }

    func testRedirectDoesNotForwardAnAuthenticatedRequest() throws {
        let pairing = try Pairing("https://192.168.1.20:8443#" + pin)
        let session = URLSession(configuration: .ephemeral)
        defer { session.invalidateAndCancel() }
        let from = try XCTUnwrap(URL(string: pairing.origin + "/api/v1/auth/login"))
        let to = try XCTUnwrap(URL(string: "https://another.example.test/continue"))
        let response = try XCTUnwrap(HTTPURLResponse(url: from, statusCode: 307, httpVersion: "HTTP/1.1",
                                                    headerFields: ["Location": to.absoluteString]))
        var candidate = URLRequest(url: to)
        candidate.setValue("test-token", forHTTPHeaderField: "X-CSRF-Token")
        let completed = expectation(description: "redirect decision")
        GatewayTrust(pairing).urlSession(session, task: session.dataTask(with: from),
            willPerformHTTPRedirection: response, newRequest: candidate) { redirected in
                XCTAssertNil(redirected)
                completed.fulfill()
            }
        wait(for: [completed], timeout: 1)
    }
}

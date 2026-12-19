import CryptoKit
import Foundation
import Security

final class GatewayTrust: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    private let pairing: Pairing
    init(_ pairing: Pairing) { self.pairing = pairing }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              space.protocol == "https", space.host == pairing.host, space.port == pairing.port,
              let trust = space.serverTrust else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        if pairing == .publicServer {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        guard accepts(trust) else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }

    func accepts(_ trust: SecTrust) -> Bool {
        guard SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess,
              let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate], let leaf = chain.first
        else { return false }
        let hash = SHA256.hash(data: SecCertificateCopyData(leaf) as Data)
        guard hash.map({ String(format: "%02x", $0) }).joined() == pairing.fingerprint else { return false }
        let policy = SecPolicyCreateSSL(true, pairing.host as CFString)
        // The LAN gateway signs its own leaf. Trust this exact certificate only for this SSL host.
        return SecTrustSetPolicies(trust, policy) == errSecSuccess
            && SecTrustSetAnchorCertificates(trust, [leaf] as CFArray) == errSecSuccess
            && SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess
            && SecTrustEvaluateWithError(trust, nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        urlSession(session, didReceive: challenge, completionHandler: completionHandler)
    }
}

actor APIClient {
    let pairing: Pairing
    private let transport: URLSession
    private struct Session: Equatable {
        let cookie: String
        let csrf: String
    }
    private var session: Session?
    private var generation = UUID()
    private var pendingChallenge: String?
    private var authenticating = false
    private var closed = false

    init(pairing: Pairing, configuration: URLSessionConfiguration = .ephemeral) {
        self.pairing = pairing
        configuration.httpShouldSetCookies = false
        configuration.httpCookieStorage = nil
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        configuration.timeoutIntervalForRequest = 12
        configuration.timeoutIntervalForResource = 25
        configuration.tlsMinimumSupportedProtocolVersion = .TLSv12
        configuration.connectionProxyDictionary = [:]
        transport = URLSession(configuration: configuration, delegate: GatewayTrust(pairing), delegateQueue: nil)
    }

    func checkConnection() async throws {
        struct Health: Decodable { let ok: Bool }
        let health: Health = try await json("health/ready")
        guard health.ok else { throw APIError.invalidResponse }
    }

    func login(email: String, password: String) async throws -> LoginOutcome {
        pendingChallenge = nil
        return try await authenticate("auth/login", body: ["email": email, "password": password])
    }

    func mfa(token: String, code: String) async throws {
        guard pendingChallenge == token else { throw APIError.signedOut }
        guard try await authenticate("auth/login/mfa", body: ["token": token, "code": code]) == .signedIn
        else { throw APIError.invalidResponse }
    }

    private func authenticate(_ path: String, body: [String: String]) async throws -> LoginOutcome {
        guard !authenticating, session == nil else {
            throw APIError(status: 0, code: "LOGIN_IN_PROGRESS", message: "Дождитесь завершения входа.")
        }
        authenticating = true
        let attempt = generation
        defer { if attempt == generation { authenticating = false } }
        let (data, response) = try await send(path, body: body)
        guard attempt == generation else { throw CancellationError() }
        struct Auth: Decodable {
            let id: UUID?
            let csrf_token: String?
            let mfa_required: Bool?
            let token: String?
        }
        let auth: Auth = try decode(data)
        if auth.mfa_required == true {
            guard let token = auth.token, !token.isEmpty, token.utf8.count <= 256 else { throw APIError.invalidResponse }
            pendingChallenge = token
            return .mfaRequired(token)
        }
        guard auth.id != nil, let csrf = auth.csrf_token, csrf.utf8.count == 64,
              csrf.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
              let header = response.value(forHTTPHeaderField: "Set-Cookie"),
              let first = header.split(separator: ";").first, first.hasPrefix("ukrytie_session=")
        else { throw APIError.invalidResponse }
        let cookie = String(first.dropFirst("ukrytie_session=".count))
        let cookieAlphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_".utf8
        guard cookie.utf8.count == 43, cookie.utf8.allSatisfy(cookieAlphabet.contains) else { throw APIError.invalidResponse }
        session = Session(cookie: cookie, csrf: csrf)
        pendingChallenge = nil
        return .signedIn
    }

    func cards(cursor: String? = nil) async throws -> Page<Card> {
        try await json("identities", query: pageQuery(cursor), credentials: requireSession())
    }

    func card(id: UUID) async throws -> Card {
        let item: Card = try await json("identities/\(id.uuidString.lowercased())", credentials: requireSession())
        guard item.id == id else { throw APIError.invalidResponse }
        return item
    }

    func organize(_ card: Card, star: Bool? = nil, folder: String? = nil, category: String? = nil) async throws -> Card {
        struct Edit: Encodable {
            let version: Int
            let star: Bool?
            let folder: String?
            let category: String?
        }
        guard let meta = card.organizer else { throw APIError.invalidResponse }
        let edit = Edit(version: meta.version, star: star, folder: folder, category: category)
        let attempt = generation
        let (data, _) = try await send("identities/\(card.id.uuidString.lowercased())/organizer",
                                       encodedBody: JSONEncoder().encode(edit), credentials: requireSession())
        let updated: Card = try decode(data)
        guard generation == attempt, updated.id == card.id, let next = updated.organizer, next.version > meta.version
            else { throw APIError.invalidResponse }
        return updated
    }

    func createCard(label: String, site: String?, idempotencyKey: UUID) async throws -> Card {
        var body = ["label": label]
        if let site, !site.isEmpty { body["site_host"] = site }
        return try await json("identities", body: body, credentials: requireSession(), key: idempotencyKey)
    }

    func inbox(cardID: UUID, cursor: String? = nil) async throws -> Page<Mail> {
        let query = try pageQuery(cursor) + [
            URLQueryItem(name: "inbox_summary", value: "true"),
            URLQueryItem(name: "identity_id", value: cardID.uuidString.lowercased())
        ]
        let page: Page<Mail> = try await json("messages", query: query, credentials: requireSession())
        guard page.items.allSatisfy({ $0.belongs(to: cardID) }) else { throw APIError.invalidResponse }
        return page
    }

    func message(cardID: UUID, id: UUID) async throws -> Mail {
        let credentials = try requireSession()
        let path = "messages/\(id.uuidString.lowercased())"
        var item: Mail = try await json(path, credentials: credentials)
        guard item.id == id, item.belongs(to: cardID), item.bodyText != nil else { throw APIError.invalidResponse }
        if let code = item.verificationCode {
            guard (4...8).contains(code.utf8.count), code.utf8.allSatisfy({ (48...57).contains($0) })
            else { throw APIError.invalidResponse }
        }
        if !item.read {
            struct Receipt: Decodable { let read: Bool }
            let result: Receipt = try await json(path + "/read", body: [:], credentials: credentials)
            guard result.read else { throw APIError.invalidResponse }
            item.read = true
        }
        return item
    }

    func logout() async throws {
        let old = session
        reset()
        guard let old else { return }
        do {
            _ = try await send("auth/logout", body: [:], credentials: old)
        } catch let error as APIError where error.status == 401 {
            return
        } catch {
            throw APIError(status: 0, code: "LOGOUT_UNCONFIRMED",
                message: "Вы вышли на iPhone. Сервер не подтвердил выход. Сеанс можно отозвать в кабинете.")
        }
    }

    func close() {
        closed = true
        reset()
        transport.invalidateAndCancel()
    }

    private func reset() {
        session = nil
        generation = UUID()
        pendingChallenge = nil
        authenticating = false
    }

    private func requireSession() throws -> Session {
        guard let session else { throw APIError.signedOut }
        return session
    }

    private func pageQuery(_ cursor: String?) throws -> [URLQueryItem] {
        var query = [URLQueryItem(name: "limit", value: "30")]
        if let cursor {
            guard !cursor.isEmpty, cursor.utf8.count <= 256 else { throw APIError.invalidResponse }
            query.append(URLQueryItem(name: "cursor", value: cursor))
        }
        return query
    }

    private func decode<T: Decodable>(_ data: Data) throws -> T {
        do { return try JSONDecoder().decode(T.self, from: data) }
        catch { throw APIError.invalidResponse }
    }

    private func json<T: Decodable>(_ path: String, query: [URLQueryItem] = [], body: [String: String]? = nil,
                                    credentials: Session? = nil, key: UUID? = nil) async throws -> T {
        let attempt = generation
        let (data, _) = try await send(path, query: query, body: body, credentials: credentials, key: key)
        guard attempt == generation else { throw CancellationError() }
        return try decode(data)
    }

    private func send(_ path: String, query: [URLQueryItem] = [], body: [String: String]? = nil,
                      encodedBody: Data? = nil, credentials: Session? = nil, key: UUID? = nil) async throws -> (Data, HTTPURLResponse) {
        guard !closed else { throw CancellationError() }
        if let credentials, path != "auth/logout", credentials != session { throw CancellationError() }
        let attempt = generation
        var components = URLComponents()
        components.scheme = "https"
        components.host = pairing.host
        components.port = pairing.port == 443 ? nil : pairing.port
        components.path = "/api/v1/" + path
        components.queryItems = query.isEmpty ? nil : query
        guard let url = components.url else { throw APIError.invalidResponse }
        var request = URLRequest(url: url)
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        request.setValue("Twin-iOS/1", forHTTPHeaderField: "User-Agent")
        if let credentials { request.setValue("ukrytie_session=" + credentials.cookie, forHTTPHeaderField: "Cookie") }
        let payload = try body.map { try JSONEncoder().encode($0) } ?? encodedBody
        if let payload {
            request.httpMethod = "POST"
            request.httpBody = payload
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.setValue(pairing.origin, forHTTPHeaderField: "Origin")
            request.setValue(credentials?.csrf, forHTTPHeaderField: "X-CSRF-Token")
            request.setValue(key?.uuidString.lowercased(), forHTTPHeaderField: "Idempotency-Key")
        }
        var data = Data()
        let http: HTTPURLResponse
        do {
            let (bytes, reply) = try await transport.bytes(for: request)
            let limit = 4 * 1024 * 1024
            guard let response = reply as? HTTPURLResponse, response.url == url, reply.expectedContentLength <= Int64(limit) else {
                bytes.task.cancel()
                throw APIError.invalidResponse
            }
            http = response
            for try await byte in bytes {
                guard data.count < limit else {
                    bytes.task.cancel()
                    throw APIError.invalidResponse
                }
                data.append(byte)
            }
        } catch let network as URLError {
            try Task.checkCancellation()
            if attempt != generation { throw CancellationError() }
            switch network.code {
            case .userCancelledAuthentication, .secureConnectionFailed, .serverCertificateHasBadDate,
                 .serverCertificateUntrusted, .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid:
                throw APIError(status: 0, code: "CERTIFICATE",
                    message: pairing == .publicServer
                        ? "Не удалось подтвердить сертификат twinapp.ru. Проверьте дату на iPhone."
                        : "Не удалось подтвердить сертификат. Сверьте строку подключения и дату на iPhone.")
            default:
                throw APIError(status: 0, code: "CONNECTION",
                    message: pairing == .publicServer
                        ? "Нет связи с twinapp.ru. Проверьте доступ к интернету и попробуйте ещё раз."
                        : "Нет связи с сервером. Проверьте подключение к одной сети Wi-Fi и доступ к локальной сети.")
            }
        }
        try Task.checkCancellation()
        guard attempt == generation else { throw CancellationError() }
        if !(200..<300).contains(http.statusCode) {
            if http.statusCode == 401, let credentials, session == credentials { reset() }
            struct Failure: Decodable {
                struct Detail: Decodable { let code: String; let message: String }
                let error: Detail
            }
            let detail = (try? JSONDecoder().decode(Failure.self, from: data))?.error
            throw APIError(status: http.statusCode, code: detail?.code ?? "HTTP_ERROR",
                           message: detail?.message ?? "Сервер вернул ошибку HTTP \(http.statusCode).")
        }
        return (data, http)
    }
}

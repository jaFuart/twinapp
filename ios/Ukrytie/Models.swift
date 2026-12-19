import Foundation

struct APIError: LocalizedError, Sendable {
    let status: Int
    let code: String
    let message: String
    var errorDescription: String? { message }

    static let invalidPairing = Self(status: 0, code: "INVALID_PAIRING",
        message: "Скопируйте строку подключения целиком. Она содержит локальный HTTPS-адрес и отпечаток сертификата.")
    static let invalidResponse = Self(status: 0, code: "INVALID_RESPONSE",
        message: "Не удалось прочитать ответ локального сервера.")
    static let signedOut = Self(status: 401, code: "AUTH_REQUIRED", message: "Войдите в аккаунт.")
}

enum LoginOutcome: Equatable, Sendable {
    case signedIn
    case mfaRequired(String)
}

struct Quota: Decodable, Sendable {
    let used: Int
    let limit: Int
}

struct Page<Item: Decodable & Sendable>: Decodable, Sendable {
    let items: [Item]
    let nextCursor: String?
    let quota: Quota?
    enum CodingKeys: String, CodingKey { case items, quota, nextCursor = "next_cursor" }
}

struct Card: Identifiable, Decodable, Hashable, Sendable {
    struct Organizer: Decodable, Hashable, Sendable {
        let version: Int
        let star: Bool
        let folder: String
        let category: String?
    }
    let organizer: Organizer?
    func visible(in folder: String) -> Bool {
        let actual = organizer?.folder ?? "active"
        if folder == "star" { return actual == "active" && organizer?.star == true }
        return actual == folder
    }
    struct Alias: Decodable, Hashable, Sendable {
        let address: String?
        let state: String
    }
    let id: UUID
    let label: String
    let siteHost: String?
    let note: String?
    let emailAlias: Alias
    var address: String? { emailAlias.address }
    var state: String { emailAlias.state }
    enum CodingKeys: String, CodingKey { case id, label, note, organizer, siteHost = "site_host", emailAlias = "email_alias" }
}

struct Mail: Identifiable, Decodable, Hashable, Sendable {
    let id: UUID
    let identityID: UUID
    let subject: String
    let sender: String
    let createdAt: Int
    var read: Bool
    let bodyText: String?
    let verificationCode: String?
    let direction: String
    let state: String
    enum CodingKeys: String, CodingKey {
        case id, subject, sender, read, direction, state, identityID = "identity_id"
        case createdAt = "created_at", bodyText = "body_text", verificationCode = "verification_code"
    }
    func belongs(to cardID: UUID) -> Bool {
        identityID == cardID && direction == "in" && state == "inbox"
    }
}

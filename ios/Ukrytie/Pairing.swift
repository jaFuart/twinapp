import Foundation

struct Pairing: Equatable, Sendable {
    static let publicServer = Pairing()
    let host: String
    let port: Int
    let fingerprint: String

    var origin: String { "https://" + host + (port == 443 ? "" : ":\(port)") }
    var savedValue: String { self == Self.publicServer ? origin : origin + "#" + fingerprint }

    private init() {
        host = "twinapp.ru"
        port = 443
        fingerprint = ""
    }

    static func restore(_ value: String) throws -> Pairing {
        if value == publicServer.origin { return publicServer }
        return try Pairing(value)
    }

    init(_ input: String) throws {
        let trimmed = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.utf8.count <= 512 else { throw APIError.invalidPairing }
        var value = trimmed
        if let linkPrefix = ["twinapp://connect?url=", "ukrytie://connect?url="].first(where: { trimmed.hasPrefix($0) }) {
            let encoded = trimmed.dropFirst(linkPrefix.count)
            guard !encoded.contains("&"), !encoded.contains("#"),
                  let decoded = String(encoded).removingPercentEncoding else { throw APIError.invalidPairing }
            value = decoded
        }
        guard value.hasPrefix("https://") else { throw APIError.invalidPairing }
        let parts = value.dropFirst("https://".count).split(separator: "#", omittingEmptySubsequences: false)
        guard parts.count == 2, parts[1].utf8.count == 64, parts[1].utf8.allSatisfy(isHexDigit)
        else { throw APIError.invalidPairing }
        let authority = parts[0].split(separator: ":", omittingEmptySubsequences: false)
        guard (1...2).contains(authority.count) else { throw APIError.invalidPairing }
        let host = String(authority[0])
        let octets = host.split(separator: ".", omittingEmptySubsequences: false).compactMap { part -> UInt8? in
            guard let number = UInt8(part), String(number) == part else { return nil }
            return number
        }
        guard host.split(separator: ".", omittingEmptySubsequences: false).count == 4, octets.count == 4,
              octets[0] == 10 || (octets[0] == 172 && (16...31).contains(octets[1]))
                  || (octets[0] == 192 && octets[1] == 168) else { throw APIError.invalidPairing }
        let portText = authority.count == 2 ? String(authority[1]) : "443"
        guard let port = UInt16(portText), port > 0, String(port) == portText else { throw APIError.invalidPairing }
        self.host = host
        self.port = Int(port)
        self.fingerprint = parts[1].lowercased()
    }
}

private func isHexDigit(_ byte: UInt8) -> Bool {
    (48...57).contains(byte) || (65...70).contains(byte) || (97...102).contains(byte)
}

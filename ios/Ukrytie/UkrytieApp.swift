import SwiftUI
import UIKit

@main
struct UkrytieApp: App {
    @StateObject private var account = AppAccount()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            ZStack {
                if account.stage == .vault, let client = account.client {
                    CardsScreen(client: client)
                        .id(ObjectIdentifier(client))
                } else {
                    NavigationStack { AccessScreen() }
                }
            }
            .environmentObject(account)
            .tint(.shelterAccent)
            .onOpenURL { account.openPairingLink($0) }
            .alert("Подключение к серверу", isPresented: $account.needsSignOut) {
                Button("Хорошо") { }
            } message: {
                Text("Чтобы сменить сервер, сначала выйдите из аккаунта в меню карточек.")
            }
            .overlay {
                if scenePhase != .active {
                    ZStack {
                        Color(uiColor: .systemGroupedBackground).ignoresSafeArea()
                        BrandMark()
                    }
                    .accessibilityHidden(true)
                }
            }
        }
    }
}

extension Color {
    static let shelterAccent = Color(uiColor: UIColor { traits in
        traits.userInterfaceStyle == .dark
            ? UIColor(red: 0.73, green: 0.66, blue: 1, alpha: 1)
            : UIColor(red: 0.38, green: 0.27, blue: 0.74, alpha: 1)
    })
}

struct BrandMark: View {
    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 17)
                .fill(LinearGradient(colors: [Color(red: 0.57, green: 0.45, blue: 0.93),
                                               Color(red: 0.40, green: 0.28, blue: 0.82),
                                               Color(red: 0.34, green: 0.21, blue: 0.69)],
                                     startPoint: .topLeading, endPoint: .bottomTrailing))
            RoundedRectangle(cornerRadius: 10, style: .circular)
                .stroke(Color(red: 0.81, green: 0.77, blue: 1), lineWidth: 5)
                .frame(width: 24, height: 28).offset(x: -7)
            RoundedRectangle(cornerRadius: 10, style: .circular)
                .stroke(.white, lineWidth: 5)
                .frame(width: 24, height: 28).offset(x: 7)
        }
        .frame(width: 64, height: 64)
        .accessibilityHidden(true)
    }
}

@MainActor
final class AppAccount: ObservableObject {
    enum Stage { case pairing, login, mfa, vault }
    private static let pairingKey = "verifiedWiFiConnection"

    @Published private(set) var stage: Stage = .pairing
    @Published private(set) var pairing: Pairing?
    @Published private(set) var client: APIClient?
    @Published private(set) var busy = false
    @Published var input = ""
    @Published var errorText: String?
    @Published var needsSignOut = false

    private var challenge: String?
    private var operationID = UUID()
    private var operation: Task<Void, Never>?

    init() {
        if let saved = UserDefaults.standard.string(forKey: Self.pairingKey),
           let previouslyVerified = try? Pairing.restore(saved) {
            pairing = previouslyVerified
            input = previouslyVerified == .publicServer ? "" : previouslyVerified.savedValue
            stage = .login
        }
    }

    func openPairingLink(_ url: URL) {
        guard let scheme = url.scheme?.lowercased(), ["twinapp", "ukrytie"].contains(scheme) else { return }
        guard stage != .vault else { needsSignOut = true; return }
        do {
            guard let link = URLComponents(url: url, resolvingAgainstBaseURL: false),
                  link.host?.lowercased() == "connect", link.path.isEmpty || link.path == "/",
                  link.user == nil, link.password == nil, link.port == nil, link.fragment == nil,
                  let items = link.queryItems, items.count == 1, items[0].name == "url",
                  let address = items[0].value, address.hasPrefix("https://") else {
                throw APIError.invalidPairing
            }
            let target = try Pairing(address)
            editPairing()
            input = target.savedValue
        } catch {
            errorText = error.localizedDescription
        }
    }

    func editPairing() {
        guard stage != .vault else { return }
        resetOperation()
        discardClient()
        challenge = nil
        input = pairing == .publicServer ? "" : (pairing?.savedValue ?? "")
        errorText = nil
        stage = .pairing
    }

    func backToLogin() {
        guard pairing != nil, stage != .vault else { return }
        resetOperation()
        discardClient()
        challenge = nil
        errorText = nil
        stage = .login
    }

    func connect() {
        guard stage == .pairing, !busy else { return }
        do { connect(to: try Pairing(input)) }
        catch { errorText = error.localizedDescription; return }
    }

    func connect(to target: Pairing) {
        guard stage == .pairing, !busy else { return }
        let candidate = APIClient(pairing: target)
        perform { id in
            do { try await candidate.checkConnection() }
            catch { await candidate.close(); throw error }
            await candidate.close()
            guard self.operationID == id else { return }
            self.pairing = target
            self.input = target == .publicServer ? "" : target.savedValue
            UserDefaults.standard.set(target.savedValue, forKey: Self.pairingKey)
            self.stage = .login
        }
    }

    func login(email: String, password: String) {
        guard stage == .login, !busy, let pairing else { return }
        let candidate = APIClient(pairing: pairing)
        perform { id in
            let outcome: LoginOutcome
            do { outcome = try await candidate.login(email: email, password: password) }
            catch { await candidate.close(); throw error }
            guard self.operationID == id else { await candidate.close(); return }
            self.client = candidate
            switch outcome {
            case .signedIn: self.stage = .vault
            case .mfaRequired(let token):
                self.challenge = token
                self.stage = .mfa
            }
        }
    }

    func verify(code: String) {
        guard stage == .mfa, !busy, let challenge, let client else { return }
        perform { id in
            try await client.mfa(token: challenge, code: code)
            guard self.operationID == id, self.client === client else { return }
            self.challenge = nil
            self.stage = .vault
        }
    }

    func signOut() {
        guard stage == .vault, let old = client else { return }
        resetOperation()
        let id = operationID
        client = nil
        challenge = nil
        errorText = nil
        stage = .login
        Task {
            do { try await old.logout() }
            catch {
                if operationID == id, stage == .login {
                    errorText = "Вы вышли на этом iPhone. Сервер не подтвердил завершение сеанса. Его можно отозвать в кабинете."
                }
            }
            await old.close()
        }
    }

    func sessionExpired(_ error: Error, for source: APIClient) -> Bool {
        guard client === source, stage == .vault else { return true }
        guard (error as? APIError)?.status == 401 else { return false }
        resetOperation()
        discardClient()
        stage = .login
        errorText = "Сеанс завершён. Войдите ещё раз."
        return true
    }

    private func discardClient() {
        if let old = client { Task { await old.close() } }
        client = nil
    }

    private func resetOperation() {
        operationID = UUID()
        operation?.cancel()
        operation = nil
        busy = false
    }

    private func perform(_ action: @escaping (UUID) async throws -> Void) {
        guard !busy else { return }
        let id = UUID()
        operationID = id
        errorText = nil
        busy = true
        operation = Task {
            do { try await action(id) }
            catch {
                if operationID == id, !Task.isCancelled { errorText = error.localizedDescription }
            }
            if operationID == id { busy = false; operation = nil }
        }
    }
}

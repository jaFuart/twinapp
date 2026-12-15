import SwiftUI

struct AccessScreen: View {
    @EnvironmentObject private var account: AppAccount
    @State private var email = ""
    @State private var password = ""
    @State private var code = ""
    @FocusState private var field: Field?
    private enum Field { case connection, email, password, code }

    var body: some View {
        Form {
            Section {
                VStack(alignment: .leading, spacing: 14) {
                    BrandMark()
                    Text(title).font(.title.bold()).accessibilityAddTraits(.isHeader)
                    if account.stage == .pairing {
                        Text("Используйте Твин через интернет или выберите свой локальный сервер.")
                            .foregroundStyle(.secondary)
                    } else if let server = account.pairing {
                        Label(server.origin, systemImage: "lock.fill")
                            .font(.subheadline).foregroundStyle(.secondary)
                    }
                }
                .padding(.vertical, 4)
            }
            .listRowBackground(Color.clear)

            switch account.stage {
            case .pairing:
                submit("Подключиться к twinapp.ru", id: "pair.public", enabled: true) {
                    account.connect(to: .publicServer)
                }
                Section {
                    TextField("https://…#…", text: $account.input, axis: .vertical)
                        .lineLimit(2...5)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .keyboardType(.URL).focused($field, equals: .connection)
                        .accessibilityLabel("Строка подключения")
                        .accessibilityIdentifier("pair.input")
                        .disabled(account.busy)
                    if let candidate = try? Pairing(account.input) {
                        Label(candidate.origin, systemImage: "server.rack")
                            .font(.footnote).foregroundStyle(.secondary)
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel("Сервер для подключения")
                            .accessibilityValue(Text(verbatim: candidate.origin))
                            .accessibilityIdentifier("pair.preview")
                    }
                } header: { Text("Локальный сервер") }
                  footer: { Text("В одной сети Wi-Fi с компьютером вставьте строку подключения или откройте QR-код камерой iPhone.") }
                submit("Подключиться по Wi-Fi", id: "pair.connect", enabled: !account.input.isEmpty) {
                    account.connect()
                }
                if account.pairing != nil { Button("Назад ко входу") { account.backToLogin() } }
            case .login:
                Section {
                    TextField("Электронная почта", text: $email)
                        .keyboardType(.emailAddress).textInputAutocapitalization(.never)
                        .autocorrectionDisabled().textContentType(.username)
                        .focused($field, equals: .email)
                        .submitLabel(.next).onSubmit { field = .password }
                    SecureField("Пароль", text: $password)
                        .textContentType(.password).focused($field, equals: .password)
                        .submitLabel(.go).onSubmit { if canLogin { signIn() } }
                }.disabled(account.busy)
                submit("Войти", id: "account.login", enabled: canLogin) { signIn() }
                Button("Изменить подключение") { account.editPairing() }
            case .mfa:
                Section {
                    SecureField("Код из приложения или резервный код", text: $code)
                        .textContentType(.oneTimeCode).keyboardType(.asciiCapable)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .focused($field, equals: .code)
                        .submitLabel(.go).onSubmit { if !code.isEmpty { confirmCode() } }
                }.disabled(account.busy)
                submit("Подтвердить вход", id: "account.verify", enabled: !code.isEmpty) { confirmCode() }
                Button("Назад ко входу") { account.backToLogin() }
            case .vault:
                EmptyView()
            }
            if let error = account.errorText { ErrorRow(text: error) }
        }
        .navigationTitle("Твин")
        .navigationBarTitleDisplayMode(.inline)
        .scrollDismissesKeyboard(.interactively)
        .onChange(of: account.stage) { _ in password = ""; code = ""; field = nil }
        .onDisappear { password = ""; code = "" }
    }

    private var title: String {
        switch account.stage {
        case .pairing: return "Подключение"
        case .mfa: return "Подтверждение входа"
        default: return "Вход в Твин"
        }
    }

    private var canLogin: Bool {
        !email.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !password.isEmpty
    }

    private func signIn() {
        field = nil
        account.login(email: email.trimmingCharacters(in: .whitespacesAndNewlines), password: password)
        password = ""
    }

    private func confirmCode() {
        field = nil
        account.verify(code: code.trimmingCharacters(in: .whitespacesAndNewlines))
        code = ""
    }

    private func submit(_ title: String, id: String, enabled: Bool, action: @escaping () -> Void) -> some View {
        Button {
            field = nil
            action()
        } label: {
            HStack {
                if account.busy { ProgressView().tint(.white) }
                Text(title).fontWeight(.semibold)
            }
            .frame(maxWidth: .infinity)
        }
        .buttonStyle(.borderedProminent).controlSize(.large)
        .tint(Color(red: 0.38, green: 0.27, blue: 0.74))
        .disabled(!enabled || account.busy).accessibilityIdentifier(id)
        .listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
    }
}

struct ErrorRow: View {
    let text: String
    var body: some View {
        Label(text, systemImage: "exclamationmark.circle")
            .foregroundStyle(.primary)
            .font(.callout)
            .accessibilityIdentifier("request.error")
    }
}

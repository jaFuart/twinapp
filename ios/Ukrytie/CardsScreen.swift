import SwiftUI

@MainActor
final class PagedItems<Element: Identifiable>: ObservableObject {
    @Published private(set) var items: [Element] = []
    @Published private(set) var cursor: String?
    @Published private(set) var loading = false
    @Published private(set) var loaded = false
    @Published private(set) var errorText: String?

    func load(append: Bool, session: AppAccount, client: APIClient,
              fetch: (String?) async throws -> ([Element], String?)) async {
        guard !loading, !append || cursor != nil else { return }
        loading = true
        errorText = nil
        defer { loading = false }
        do {
            let (page, next) = try await fetch(append ? cursor : nil)
            try Task.checkCancellation()
            guard session.client === client else { return }
            var seen = Set(append ? items.map(\.id) : [])
            let additions = page.filter { seen.insert($0.id).inserted }
            items = (append ? items : []) + additions
            cursor = next
            loaded = true
        } catch {
            if !Task.isCancelled, !session.sessionExpired(error, for: client) {
                errorText = error.localizedDescription
            }
        }
    }

    func putFirst(_ item: Element) {
        items.removeAll { $0.id == item.id }
        items.insert(item, at: 0)
    }
}

struct CardsScreen: View {
    let client: APIClient
    @EnvironmentObject private var account: AppAccount
    @StateObject private var cards = PagedItems<Card>()
    @State private var path: [Card] = []
    @State private var creating = false
    @State private var created: Card?
    @State private var quota: Quota?
    @State private var folder = "active"
    private var visible: [Card] { cards.items.filter { $0.visible(in: folder) } }

    var body: some View {
        NavigationStack(path: $path) {
            List {
                Section {
                    Button { creating = true } label: {
                        Label("Создать адрес", systemImage: "plus.circle.fill")
                            .font(.headline).padding(.vertical, 3)
                    }
                } footer: {
                    if let quota { Text("Использовано адресов: \(quota.used) из \(quota.limit)") }
                }
                Section {
                    Picker("Папка", selection: $folder) {
                        Text("Карточки").tag("active")
                        Text("Избранное").tag("star")
                        Text("Скрытые").tag("ignored")
                        Text("Корзина").tag("trash")
                    }
                    if cards.loaded, !cards.items.isEmpty, visible.isEmpty {
                        Text(cards.cursor == nil ? "Папка пока пуста" : "Загрузите ещё карточки для поиска в этой папке")
                            .foregroundStyle(.secondary)
                    }
                    ForEach(visible) { card in
                        NavigationLink(value: card) {
                            VStack(alignment: .leading, spacing: 5) {
                                HStack {
                                    Text(card.label).font(.headline)
                                    if card.organizer?.star == true {
                                        Image(systemName: "star.fill").foregroundStyle(Color.shelterAccent).accessibilityLabel("Избранное")
                                    }
                                }
                                if let category = card.organizer?.category, !category.isEmpty {
                                    Text(category).font(.caption).foregroundStyle(.secondary)
                                }
                                if let address = card.address {
                                    Text(address).font(.subheadline).foregroundStyle(.secondary)
                                }
                                if card.state == "disabled" {
                                    Text("Приём отключён").font(.caption).foregroundStyle(.secondary)
                                }
                            }.padding(.vertical, 3)
                        }
                    }
                    if cards.loading { ProgressView().accessibilityLabel("Загрузка карточек") }
                    if cards.loaded, cards.items.isEmpty, cards.errorText == nil {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Карточек пока нет").font(.headline)
                            Text("Создайте первый адрес для сайта. Письма на этот адрес будут в его карточке.")
                                .font(.subheadline).foregroundStyle(.secondary)
                        }.padding(.vertical, 4)
                    }
                    if let error = cards.errorText {
                        ErrorRow(text: error)
                        Button("Обновить карточки") { Task { await load() } }
                    } else if cards.cursor != nil {
                        Button("Ещё карточки") { Task { await load(append: true) } }.disabled(cards.loading)
                    }
                }
            }
            .navigationTitle("Карточки")
            .navigationDestination(for: Card.self) { card in
                CardScreen(client: client, card: card) { updated in cards.putFirst(updated) }
            }
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Menu {
                        if let server = account.pairing { Text(server.origin) }
                        Button("Обновить карточки") { Task { await load() } }
                        Button("Выйти из аккаунта", role: .destructive) { account.signOut() }
                    } label: { Image(systemName: "person.crop.circle").accessibilityLabel("Аккаунт") }
                }
            }
            .task { await load() }
            .refreshable { await load() }
            .sheet(isPresented: $creating, onDismiss: {
                if let card = created {
                    created = nil
                    cards.putFirst(card)
                    path.append(card)
                    Task { await load() }
                }
            }) {
                CreateCardScreen(client: client) { card in
                    created = card
                    creating = false
                }
            }
        }
    }

    @MainActor private func load(append: Bool = false) async {
        await cards.load(append: append, session: account, client: client) { cursor in
            let page = try await client.cards(cursor: cursor)
            try Task.checkCancellation()
            if let current = page.quota { quota = current }
            return (page.items, page.nextCursor)
        }
    }
}

private struct CreateCardScreen: View {
    private struct Submission {
        let name: String
        let host: String
        let key = UUID()
    }

    let client: APIClient
    let created: (Card) -> Void
    @EnvironmentObject private var account: AppAccount
    @Environment(\.dismiss) private var dismiss
    @State private var label = ""
    @State private var site = ""
    @State private var busy = false
    @State private var errorText: String?
    @State private var lastSubmission: Submission?

    var body: some View {
        NavigationStack {
            Form {
                Section("Название карточки") {
                    TextField("Например, книжный магазин", text: $label)
                        .textInputAutocapitalization(.sentences)
                }
                Section("Сайт, если есть") {
                    TextField("example.ru", text: $site).textContentType(.URL).keyboardType(.URL)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                }
                if let errorText { ErrorRow(text: errorText) }
                Button { Task { await create() } } label: {
                    HStack {
                        if busy { ProgressView() }
                        Text("Создать адрес").fontWeight(.semibold)
                    }
                }.disabled(label.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || busy)
            }
            .disabled(busy)
            .navigationTitle("Новый адрес")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Отмена") { dismiss() }.disabled(busy) }
            }
            .onChange(of: label) { _ in errorText = nil }
            .onChange(of: site) { _ in errorText = nil }
            .interactiveDismissDisabled(busy)
        }
    }

    @MainActor private func create() async {
        guard !busy, account.client === client else { return }
        let name = label.trimmingCharacters(in: .whitespacesAndNewlines)
        let host = site.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name.count <= 80, host.count <= 500 else {
            errorText = "Название может содержать до 80 символов, адрес сайта — до 500."
            return
        }
        busy = true
        errorText = nil
        defer { busy = false }
        let submission: Submission
        if let lastSubmission, lastSubmission.name == name, lastSubmission.host == host {
            submission = lastSubmission
        } else {
            submission = Submission(name: name, host: host)
            lastSubmission = submission
        }
        do {
            let card = try await client.createCard(label: name, site: host.isEmpty ? nil : host, idempotencyKey: submission.key)
            if account.client === client { created(card) }
        } catch {
            if !account.sessionExpired(error, for: client) { errorText = error.localizedDescription }
        }
    }
}

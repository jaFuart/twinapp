import SwiftUI
import UIKit
import UniformTypeIdentifiers

struct CardScreen: View {
    let client: APIClient
    @EnvironmentObject private var account: AppAccount
    @State private var card: Card
    @StateObject private var inbox = PagedItems<Mail>()
    @State private var opened: Set<UUID> = []

    @State private var saving = false
    @State private var movingToTrash = false
    @State private var editError: String?
    private let changed: (Card) -> Void
    private let categories = ["Покупки", "Подписки", "Общение", "Поездки", "Работа", "Доставка", "Без категории"]

    init(client: APIClient, card: Card, changed: @escaping (Card) -> Void = { _ in }) {
        self.changed = changed
        self.client = client
        _card = State(initialValue: card)
    }

    var body: some View {
        List {
            Section("Адрес карточки") {
                if let address = card.address {
                    Text(address).font(.headline).textSelection(.enabled)
                    CopyValueButton(label: "Скопировать адрес", value: address)
                }
                if let site = card.siteHost, !site.isEmpty {
                    Label(site, systemImage: "globe")
                }
                if card.state == "disabled" {
                    Label("Приём писем отключён", systemImage: "pause.circle")
                }
                if let note = card.note, !note.isEmpty { Text(note).foregroundStyle(.secondary) }
            }
            if let meta = card.organizer {
                Section("Папка и категория") {
                    if meta.folder == "trash" {
                        Text("После восстановления приём писем останется выключенным. Включить его можно в веб-кабинете.")
                            .foregroundStyle(.secondary)
                        Button("Восстановить") { Task { await edit(folder: "active") } }
                    } else {
                        Button(meta.star ? "Убрать из избранного" : "В избранное") { Task { await edit(star: !meta.star) } }
                        Menu(meta.category?.isEmpty == false ? meta.category ?? "Категория" : "Категория") {
                            ForEach(categories, id: \.self) { category in
                                Button(category) { Task { await edit(category: category) } }
                            }
                        }
                        Button(meta.folder == "ignored" ? "Вернуть из скрытых" : "Скрыть") {
                            Task { await edit(folder: meta.folder == "ignored" ? "active" : "ignored") }
                        }
                        Button("В корзину", role: .destructive) { movingToTrash = true }
                            .confirmationDialog("Приём писем и автозаполнение для этой карточки отключатся.",
                                                isPresented: $movingToTrash, titleVisibility: .visible) {
                                Button("В корзину", role: .destructive) { Task { await edit(folder: "trash") } }
                            }
                    }
                    if let editError { ErrorRow(text: editError) }
                }.disabled(saving || inbox.loading)
            }
            Section("Входящие") {
                ForEach(inbox.items) { mail in
                    NavigationLink {
                        LetterScreen(client: client, cardID: card.id, summary: mail) { opened.insert(mail.id) }
                    } label: {
                        VStack(alignment: .leading, spacing: 5) {
                            Text(mail.subject.isEmpty ? "Без темы" : mail.subject)
                                .fontWeight(mail.read || opened.contains(mail.id) ? .regular : .semibold)
                            Text(mail.sender).font(.subheadline).foregroundStyle(.secondary)
                            HStack {
                                if !mail.read && !opened.contains(mail.id) { Text("Новое").foregroundStyle(Color.shelterAccent) }
                                MailTimestamp(seconds: mail.createdAt)
                            }.font(.caption)
                        }.padding(.vertical, 3)
                    }
                }
                if inbox.loaded, inbox.items.isEmpty, inbox.errorText == nil {
                    Text("Писем пока нет").foregroundStyle(.secondary)
                }
                if inbox.loading { ProgressView().accessibilityLabel("Загрузка писем") }
                if let error = inbox.errorText { ErrorRow(text: error) }
                if inbox.errorText == nil && inbox.cursor != nil {
                    Button("Ещё письма") { Task { await load(append: true) } }.disabled(inbox.loading)
                }
                Button { Task { await load() } } label: {
                    Label("Обновить письма", systemImage: "arrow.clockwise")
                }.disabled(inbox.loading)
            }
        }
        .navigationTitle(card.label).navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .refreshable { await load() }
    }

    @MainActor private func edit(star: Bool? = nil, folder: String? = nil, category: String? = nil) async {
        guard !saving, !inbox.loading else { return }
        saving = true
        editError = nil
        defer { saving = false }
        do {
            let updated = try await client.organize(card, star: star, folder: folder, category: category)
            guard account.client === client else { return }
            card = updated
            changed(updated)
        } catch {
            if !Task.isCancelled, !account.sessionExpired(error, for: client) { editError = error.localizedDescription }
        }
    }

    @MainActor private func load(append: Bool = false) async {
        guard !saving else { return }
        let cardID = card.id
        await inbox.load(append: append, session: account, client: client) { cursor in
            if !append {
                let updated = try await client.card(id: cardID)
                try Task.checkCancellation()
                if account.client === client { if card != updated { changed(updated) }; card = updated; editError = nil }
            }
            let page = try await client.inbox(cardID: cardID, cursor: cursor)
            return (page.items, page.nextCursor)
        }
    }
}

private struct LetterScreen: View {
    let client: APIClient
    let cardID: UUID
    let summary: Mail
    let markRead: () -> Void
    @EnvironmentObject private var account: AppAccount
    @State private var letter: Mail?
    @State private var errorText: String?
    @State private var loading = false

    var body: some View {
        List {
            Section {
                VStack(alignment: .leading, spacing: 6) {
                    Text(summary.subject.isEmpty ? "Без темы" : summary.subject).font(.title2.bold())
                    Text(summary.sender).font(.subheadline)
                    MailTimestamp(seconds: summary.createdAt).font(.caption)
                }.padding(.vertical, 4)
            }
            if let letter {
                if let code = letter.verificationCode {
                    Section("Код подтверждения") {
                        Text(verbatim: code)
                            .font(.system(.largeTitle, design: .monospaced).weight(.semibold))
                            .foregroundStyle(Color.shelterAccent)
                            .accessibilityLabel(code.map { String($0) }.joined(separator: " "))
                        CopyValueButton(label: "Скопировать код", value: code)
                    }
                }
                Section("Текст письма") {
                    if let body = letter.bodyText, !body.isEmpty {
                        Text(verbatim: body).textSelection(.enabled)
                    } else { Text("В письме нет текстовой части.").foregroundStyle(.secondary) }
                }
            }
            if loading { ProgressView().accessibilityLabel("Загрузка письма") }
            if let errorText {
                ErrorRow(text: errorText)
                Button("Повторить") { Task { await load() } }
            }
        }
        .navigationTitle("Письмо").navigationBarTitleDisplayMode(.inline)
        .privacySensitive()
        .task { if letter == nil { await load() } }
    }

    @MainActor private func load() async {
        guard !loading else { return }
        errorText = nil
        loading = true
        defer { loading = false }
        do {
            let value = try await client.message(cardID: cardID, id: summary.id)
            try Task.checkCancellation()
            guard account.client === client else { return }
            letter = value
            markRead()
        } catch {
            if !Task.isCancelled, !account.sessionExpired(error, for: client) {
                errorText = error.localizedDescription
            }
        }
    }
}

private struct MailTimestamp: View {
    let seconds: Int
    var body: some View {
        if seconds > 0 {
            Text(Date(timeIntervalSince1970: TimeInterval(seconds)), format: .dateTime.day().month().year().hour().minute())
                .foregroundStyle(.secondary)
        }
    }
}

private struct CopyValueButton: View {
    let label: String
    let value: String
    @State private var copied = false

    var body: some View {
        Button {
            UIPasteboard.general.setItems([[UTType.utf8PlainText.identifier: value]],
                options: [.localOnly: true, .expirationDate: Date().addingTimeInterval(60)])
            copied = true
            UIAccessibility.post(notification: .announcement, argument: "Скопировано")
        } label: {
            Label(copied ? "Скопировано" : label, systemImage: copied ? "checkmark" : "doc.on.doc")
        }
        .task(id: copied) {
            if copied {
                try? await Task.sleep(nanoseconds: 2_000_000_000)
                if !Task.isCancelled { copied = false }
            }
        }
    }
}

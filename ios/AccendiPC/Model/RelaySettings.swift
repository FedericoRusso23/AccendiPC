import Foundation

/// Indirizzo e token del relay. Il token sta nel Portachiavi, non nelle preferenze.
struct RelaySettings: Equatable {
    var url: String
    var token: String

    private static let urlKey = "relay.url"
    private static let tokenKey = "relay.token"

    static func load() -> RelaySettings {
        RelaySettings(
            url: UserDefaults.standard.string(forKey: urlKey) ?? "",
            token: Keychain.string(for: tokenKey) ?? ""
        )
    }

    func save() {
        UserDefaults.standard.set(url.trimmed, forKey: Self.urlKey)
        Keychain.set(token.trimmed, for: Self.tokenKey)
    }

    var isConfigured: Bool { baseURL != nil && !token.trimmed.isEmpty }

    /// Accetta anche indirizzi scritti senza schema ("raspberrypi:8765").
    var baseURL: URL? {
        var text = url.trimmed
        guard !text.isEmpty else { return nil }
        if !text.lowercased().hasPrefix("http://") && !text.lowercased().hasPrefix("https://") {
            text = "http://" + text
        }
        while text.hasSuffix("/") { text.removeLast() }
        guard let url = URL(string: text), let host = url.host, !host.isEmpty else { return nil }
        return url
    }
}

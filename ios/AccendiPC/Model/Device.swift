import Foundation

/// Come l'app raggiunge il PC.
enum ConnectionMode: String, Codable, CaseIterable, Identifiable {
    /// Il comando passa dal relay di casa (consigliato): funziona ovunque e mostra lo stato.
    case relay
    /// L'iPhone invia il magic packet al router (nome DDNS + porta UDP inoltrata).
    case direct

    var id: String { rawValue }

    var title: String {
        switch self {
        case .relay: return "Relay"
        case .direct: return "Diretta"
        }
    }
}

struct Device: Codable, Identifiable, Hashable {
    var id = UUID()
    var name: String
    var mac: String
    var mode: ConnectionMode = .relay
    /// Relay: IP locale del PC, usato solo per lo stato (se cambia, il relay lo ritrova dal MAC).
    var localIP = ""
    /// Diretta: nome DDNS (es. casa.duckdns.org) o IP pubblico del router.
    var host = ""
    /// Diretta: porta UDP inoltrata dal router verso la rete locale.
    var port = 9

    init(id: UUID = UUID(), name: String, mac: String, mode: ConnectionMode = .relay,
         localIP: String = "", host: String = "", port: Int = 9) {
        self.id = id
        self.name = name
        self.mac = mac
        self.mode = mode
        self.localIP = localIP
        self.host = host
        self.port = port
    }

    // Decodifica tollerante: i campi aggiunti in futuro non rompono i dati salvati.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(UUID.self, forKey: .id) ?? UUID()
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? "PC"
        mac = try c.decodeIfPresent(String.self, forKey: .mac) ?? ""
        mode = try c.decodeIfPresent(ConnectionMode.self, forKey: .mode) ?? .relay
        localIP = try c.decodeIfPresent(String.self, forKey: .localIP) ?? ""
        host = try c.decodeIfPresent(String.self, forKey: .host) ?? ""
        port = try c.decodeIfPresent(Int.self, forKey: .port) ?? 9
    }
}

extension String {
    var trimmed: String { trimmingCharacters(in: .whitespacesAndNewlines) }
}

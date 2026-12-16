import Foundation

enum WakeError: LocalizedError, Equatable {
    case invalidMAC
    case relayNotConfigured
    case invalidRelayURL
    case invalidHost
    case broadcastNotAllowed
    case timeout
    case unauthorized
    case deviceNotFound
    case server(String)
    case network(String)

    var errorDescription: String? {
        switch self {
        case .invalidMAC:
            return "L'indirizzo MAC non è valido."
        case .relayNotConfigured:
            return "Inserisci indirizzo e token del relay nelle Impostazioni."
        case .invalidRelayURL:
            return "L'indirizzo del relay non è valido."
        case .invalidHost:
            return "Inserisci un nome DDNS o un IP pubblico e una porta validi."
        case .broadcastNotAllowed:
            return "iOS non permette alle app di inviare pacchetti broadcast. Usa la modalità Relay oppure il nome DDNS del router."
        case .timeout:
            return "Nessuna risposta. Controlla la connessione e, se usi Tailscale, che sia attivo sull'iPhone."
        case .unauthorized:
            return "Il token del relay non è valido."
        case .deviceNotFound:
            return "Questo PC non è più configurato nell'app."
        case .server(let message), .network(let message):
            return message
        }
    }
}

import Foundation

/// Client per le API del relay (wol_relay.py).
struct RelayClient {
    struct PingResponse: Decodable {
        let ok: Bool
        let version: String?
        let name: String?
    }

    struct StatusResponse: Decodable {
        let online: Bool
        let ip: String?
    }

    struct RemoteDevice: Decodable {
        let id: String
        let name: String
        let mac: String
        let ip: String?
    }

    private struct DevicesResponse: Decodable { let devices: [RemoteDevice] }
    private struct WakeResponse: Decodable { let ok: Bool }
    private struct ErrorResponse: Decodable { let error: String }

    let baseURL: URL
    let token: String

    init(settings: RelaySettings) throws {
        let token = settings.token.trimmed
        guard !settings.url.trimmed.isEmpty, !token.isEmpty else { throw WakeError.relayNotConfigured }
        guard let url = settings.baseURL else { throw WakeError.invalidRelayURL }
        self.baseURL = url
        self.token = token
    }

    func ping() async throws -> PingResponse {
        try await send(path: "api/ping")
    }

    func devices() async throws -> [RemoteDevice] {
        let response: DevicesResponse = try await send(path: "api/devices")
        return response.devices
    }

    func wake(mac: String) async throws {
        let body = try JSONEncoder().encode(["mac": mac])
        let _: WakeResponse = try await send(path: "api/wake", method: "POST", body: body)
    }

    func status(mac: String, ip: String?) async throws -> StatusResponse {
        var query = [URLQueryItem(name: "mac", value: mac)]
        if let ip, !ip.trimmed.isEmpty {
            query.append(URLQueryItem(name: "ip", value: ip.trimmed))
        }
        return try await send(path: "api/status", query: query)
    }

    private func send<T: Decodable>(path: String, method: String = "GET", query: [URLQueryItem] = [],
                                    body: Data? = nil) async throws -> T {
        guard var components = URLComponents(url: baseURL.appendingPathComponent(path),
                                             resolvingAgainstBaseURL: false) else {
            throw WakeError.invalidRelayURL
        }
        if !query.isEmpty { components.queryItems = query }
        guard let url = components.url else { throw WakeError.invalidRelayURL }

        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12)
        request.httpMethod = method
        request.httpBody = body
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if body != nil {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }

        let result: (Data, URLResponse)
        do {
            result = try await URLSession.shared.data(for: request)
        } catch let error as URLError {
            throw WakeError.network(Self.describe(error))
        } catch {
            throw WakeError.network(error.localizedDescription)
        }
        let (data, response) = result

        guard let http = response as? HTTPURLResponse else {
            throw WakeError.server("Risposta non valida dal relay.")
        }
        if http.statusCode == 401 { throw WakeError.unauthorized }
        guard (200..<300).contains(http.statusCode) else {
            let message = (try? JSONDecoder().decode(ErrorResponse.self, from: data))?.error
            throw WakeError.server(message ?? "Il relay ha risposto con l'errore \(http.statusCode).")
        }
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw WakeError.server("Risposta del relay non riconosciuta. L'indirizzo è giusto?")
        }
    }

    static func describe(_ error: URLError) -> String {
        switch error.code {
        case .timedOut:
            return "Il relay non risponde. Se usi Tailscale, controlla che sia attivo sull'iPhone."
        case .cannotFindHost, .dnsLookupFailed:
            return "Indirizzo del relay non trovato."
        case .cannotConnectToHost:
            return "Connessione rifiutata: il relay è avviato e la porta è giusta?"
        case .notConnectedToInternet, .networkConnectionLost:
            return "L'iPhone non è connesso a Internet."
        case .appTransportSecurityRequiresSecureConnection:
            return "iOS ha bloccato la connessione: usa un indirizzo https."
        case .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate,
             .serverCertificateNotYetValid, .serverCertificateHasUnknownRoot:
            return "Connessione sicura non riuscita: certificato del relay non valido."
        default:
            return error.localizedDescription
        }
    }
}

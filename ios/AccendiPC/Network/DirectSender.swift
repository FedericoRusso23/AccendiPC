import Foundation
import Network

/// Modalità diretta: invia il magic packet via UDP a un nome DDNS o IP pubblico.
///
/// Il nome viene risolto a ogni invio, quindi segue automaticamente i cambi di IP
/// del modem. Non è possibile inviare broadcast (es. 192.168.1.255): iOS lo
/// consente solo alle app con un'autorizzazione speciale concessa da Apple.
enum DirectSender {
    private static let queue = DispatchQueue(label: "AccendiPC.DirectSender")

    static func send(packet: Data, host rawHost: String, port: UInt16, repeatCount: Int = 3) async throws {
        let host = rawHost.trimmed
        guard !host.isEmpty, let nwPort = NWEndpoint.Port(rawValue: port), port > 0 else {
            throw WakeError.invalidHost
        }
        if isBroadcast(host) {
            throw WakeError.broadcastNotAllowed
        }

        let connection = NWConnection(host: NWEndpoint.Host(host), port: nwPort, using: .udp)
        let gate = ContinuationGate()
        defer {
            connection.stateUpdateHandler = nil
            connection.cancel()
        }

        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            gate.set(continuation)
            connection.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    DirectSender.sendRepeatedly(packet, on: connection, remaining: max(1, repeatCount)) { error in
                        if let error {
                            gate.resume(throwing: WakeError.network(DirectSender.describe(error, host: host)))
                        } else {
                            gate.resume()
                        }
                    }
                case .waiting(let error), .failed(let error):
                    gate.resume(throwing: WakeError.network(DirectSender.describe(error, host: host)))
                default:
                    break
                }
            }
            connection.start(queue: DirectSender.queue)
            DirectSender.queue.asyncAfter(deadline: .now() + 10) {
                gate.resume(throwing: WakeError.timeout)
            }
        }
    }

    private static func sendRepeatedly(_ packet: Data, on connection: NWConnection, remaining: Int,
                                       completion: @escaping (NWError?) -> Void) {
        connection.send(content: packet, completion: .contentProcessed { error in
            if let error {
                completion(error)
            } else if remaining <= 1 {
                completion(nil)
            } else {
                DirectSender.queue.asyncAfter(deadline: .now() + 0.15) {
                    DirectSender.sendRepeatedly(packet, on: connection, remaining: remaining - 1, completion: completion)
                }
            }
        })
    }

    static func isBroadcast(_ host: String) -> Bool {
        let parts = host.split(separator: ".")
        guard parts.count == 4, parts.allSatisfy({ UInt8($0) != nil }) else { return false }
        return parts.last == "255"
    }

    private static func describe(_ error: NWError, host: String) -> String {
        switch error {
        case .dns:
            return "Impossibile trovare «\(host)». Controlla il nome DDNS."
        case .posix(let code) where code == .ENETUNREACH || code == .EHOSTUNREACH:
            return "Destinazione non raggiungibile. Controlla la connessione dell'iPhone."
        case .posix(let code) where code == .EACCES || code == .EPERM:
            return "iOS ha bloccato l'invio verso «\(host)». Se è un indirizzo della rete di casa, usa la modalità Relay."
        default:
            return error.localizedDescription
        }
    }
}

/// Garantisce che la continuation venga ripresa una sola volta (stato, errore o timeout).
private final class ContinuationGate: @unchecked Sendable {
    private let lock = NSLock()
    private var continuation: CheckedContinuation<Void, Error>?

    func set(_ continuation: CheckedContinuation<Void, Error>) {
        lock.lock()
        self.continuation = continuation
        lock.unlock()
    }

    func resume() {
        take()?.resume()
    }

    func resume(throwing error: Error) {
        take()?.resume(throwing: error)
    }

    private func take() -> CheckedContinuation<Void, Error>? {
        lock.lock()
        defer { lock.unlock() }
        let current = continuation
        continuation = nil
        return current
    }
}

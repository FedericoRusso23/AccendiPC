import Foundation

/// Punto unico per accendere un PC e leggerne lo stato (usato da app, Siri e Comandi Rapidi).
enum WakeService {
    static func wake(_ device: Device, settings: RelaySettings = .load()) async throws {
        guard let mac = MACAddress.normalize(device.mac) else { throw WakeError.invalidMAC }
        switch device.mode {
        case .relay:
            try await RelayClient(settings: settings).wake(mac: mac)
        case .direct:
            guard let packet = MagicPacket.make(mac: mac) else { throw WakeError.invalidMAC }
            guard let port = UInt16(exactly: device.port), port > 0 else { throw WakeError.invalidHost }
            try await DirectSender.send(packet: packet, host: device.host, port: port)
        }
    }

    /// `nil` se lo stato non è verificabile (modalità diretta).
    static func isOnline(_ device: Device, settings: RelaySettings = .load()) async throws -> Bool? {
        guard device.mode == .relay else { return nil }
        guard let mac = MACAddress.normalize(device.mac) else { throw WakeError.invalidMAC }
        return try await RelayClient(settings: settings).status(mac: mac, ip: device.localIP).online
    }
}

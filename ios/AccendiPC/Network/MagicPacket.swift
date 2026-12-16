import Foundation

enum MACAddress {
    /// Restituisce il MAC nel formato AA:BB:CC:DD:EE:FF, oppure nil se non è valido.
    /// Accetta i separatori ":" "-" "." o nessun separatore.
    static func normalize(_ input: String) -> String? {
        let hex = input.filter { !":-. \t\n".contains($0) }
        guard hex.count == 12, hex.allSatisfy(\.isHexDigit) else { return nil }
        var pairs: [String] = []
        var index = hex.startIndex
        for _ in 0..<6 {
            let next = hex.index(index, offsetBy: 2)
            pairs.append(String(hex[index..<next]))
            index = next
        }
        return pairs.joined(separator: ":").uppercased()
    }

    static func bytes(_ input: String) -> [UInt8]? {
        guard let normalized = normalize(input) else { return nil }
        let values = normalized.split(separator: ":").compactMap { UInt8($0, radix: 16) }
        return values.count == 6 ? values : nil
    }
}

enum MagicPacket {
    /// 6 byte 0xFF seguiti dal MAC ripetuto 16 volte (102 byte).
    static func make(mac: String) -> Data? {
        guard let macBytes = MACAddress.bytes(mac) else { return nil }
        var packet = Data(repeating: 0xFF, count: 6)
        for _ in 0..<16 {
            packet.append(contentsOf: macBytes)
        }
        return packet
    }
}

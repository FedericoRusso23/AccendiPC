import Foundation
import Observation
import SwiftUI

/// Elenco dei PC salvati sull'iPhone.
@MainActor
@Observable
final class DeviceStore {
    static let shared = DeviceStore()

    private(set) var devices: [Device]

    private init() {
        devices = Self.loadDevices()
    }

    nonisolated static let storageKey = "devices.v1"

    /// Lettura diretta dal disco: la usano anche Siri e Comandi Rapidi.
    nonisolated static func loadDevices() -> [Device] {
        guard let data = UserDefaults.standard.data(forKey: storageKey),
              let list = try? JSONDecoder().decode([Device].self, from: data) else {
            return []
        }
        return list
    }

    func device(withID id: UUID) -> Device? {
        devices.first { $0.id == id }
    }

    func upsert(_ device: Device) {
        if let index = devices.firstIndex(where: { $0.id == device.id }) {
            devices[index] = device
        } else {
            devices.append(device)
        }
        persist()
    }

    func delete(id: UUID) {
        devices.removeAll { $0.id == id }
        persist()
    }

    func delete(at offsets: IndexSet) {
        devices.remove(atOffsets: offsets)
        persist()
    }

    func move(from source: IndexSet, to destination: Int) {
        devices.move(fromOffsets: source, toOffset: destination)
        persist()
    }

    private func persist() {
        if let data = try? JSONEncoder().encode(devices) {
            UserDefaults.standard.set(data, forKey: Self.storageKey)
        }
        // Aggiorna i nomi dei PC che Siri riconosce ("Accendi PC Studio con Accendi PC").
        AccendiPCShortcuts.updateAppShortcutParameters()
    }
}

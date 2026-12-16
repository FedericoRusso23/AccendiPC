import Foundation
import Observation

/// Stato di accensione mostrato nell'elenco.
enum PowerState: Equatable {
    case unknown
    case checking
    case online
    case offline
    case sending
    /// Modalità diretta: comando partito, ma lo stato del PC non è verificabile.
    case sent
    case waking(since: Date)
    case timedOut
    case failed(String)

    var isBusy: Bool {
        switch self {
        case .sending, .waking: return true
        default: return false
        }
    }
}

/// Tiene aggiornato lo stato dei PC e segue l'accensione fino a conferma.
@MainActor
@Observable
final class PowerMonitor {
    private(set) var states: [UUID: PowerState] = [:]
    @ObservationIgnored private var pollTasks: [UUID: Task<Void, Never>] = [:]

    /// Tempo massimo di attesa dell'avvio prima di segnalare un problema.
    private let bootTimeout: TimeInterval = 150

    func state(for device: Device) -> PowerState {
        states[device.id] ?? .unknown
    }

    func refresh(_ devices: [Device]) async {
        let relayDevices = devices.filter { $0.mode == .relay && !state(for: $0).isBusy }
        guard !relayDevices.isEmpty else { return }
        let settings = RelaySettings.load()
        guard settings.isConfigured else {
            for device in relayDevices {
                states[device.id] = .failed(WakeError.relayNotConfigured.errorDescription ?? "")
            }
            return
        }
        await withTaskGroup(of: Void.self) { group in
            for device in relayDevices {
                group.addTask { await self.refreshOne(device, settings: settings) }
            }
        }
    }

    private func refreshOne(_ device: Device, settings: RelaySettings) async {
        if case .unknown = state(for: device) {
            states[device.id] = .checking
        }
        do {
            let online = try await WakeService.isOnline(device, settings: settings)
            guard !state(for: device).isBusy else { return }
            switch online {
            case .some(true): states[device.id] = .online
            case .some(false): states[device.id] = .offline
            case .none: states[device.id] = .unknown
            }
        } catch {
            guard !state(for: device).isBusy else { return }
            states[device.id] = .failed(error.localizedDescription)
        }
    }

    @discardableResult
    func wake(_ device: Device) async -> Bool {
        pollTasks[device.id]?.cancel()
        states[device.id] = .sending
        do {
            try await WakeService.wake(device)
        } catch {
            states[device.id] = .failed(error.localizedDescription)
            return false
        }
        guard device.mode == .relay else {
            states[device.id] = .sent
            return true
        }
        let start = Date()
        states[device.id] = .waking(since: start)
        pollTasks[device.id] = Task { [weak self] in
            await self?.waitUntilOnline(device, since: start)
        }
        return true
    }

    private func waitUntilOnline(_ device: Device, since start: Date) async {
        let settings = RelaySettings.load()
        while !Task.isCancelled && Date().timeIntervalSince(start) < bootTimeout {
            try? await Task.sleep(for: .seconds(4))
            guard !Task.isCancelled, states[device.id] == .waking(since: start) else { return }
            if (try? await WakeService.isOnline(device, settings: settings)) == true {
                states[device.id] = .online
                return
            }
        }
        if !Task.isCancelled, states[device.id] == .waking(since: start) {
            states[device.id] = .timedOut
        }
    }

    /// Dimentica lo stato (dopo modifica o eliminazione del PC).
    func forget(_ id: UUID) {
        pollTasks[id]?.cancel()
        pollTasks[id] = nil
        states[id] = nil
    }
}

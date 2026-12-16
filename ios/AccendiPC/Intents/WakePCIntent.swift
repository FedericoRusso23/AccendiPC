import AppIntents
import Foundation

// Siri, Comandi Rapidi, tasto Azione e automazioni.
// Esempi: «Accendi PC Studio con Accendi PC», oppure un comando rapido
// chiamato «Accendi il computer» che esegue l'azione "Accendi PC".

struct PCEntity: AppEntity {
    static let typeDisplayRepresentation = TypeDisplayRepresentation(name: "PC")
    static let defaultQuery = PCQuery()

    let id: UUID
    let name: String

    var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(name)")
    }

    init(device: Device) {
        id = device.id
        name = device.name
    }
}

struct PCQuery: EntityStringQuery {
    func entities(for identifiers: [UUID]) async throws -> [PCEntity] {
        DeviceStore.loadDevices()
            .filter { identifiers.contains($0.id) }
            .map(PCEntity.init(device:))
    }

    func entities(matching string: String) async throws -> [PCEntity] {
        DeviceStore.loadDevices()
            .filter { $0.name.localizedCaseInsensitiveContains(string) }
            .map(PCEntity.init(device:))
    }

    func suggestedEntities() async throws -> [PCEntity] {
        DeviceStore.loadDevices().map(PCEntity.init(device:))
    }
}

struct WakePCIntent: AppIntent {
    static let title: LocalizedStringResource = "Accendi PC"
    static let description: IntentDescription? = IntentDescription("Invia il comando Wake-on-LAN al PC scelto.")

    @Parameter(title: "PC", requestValueDialog: "Quale PC vuoi accendere?")
    var pc: PCEntity

    init() {}

    init(pc: PCEntity) {
        self.pc = pc
    }

    static var parameterSummary: some ParameterSummary {
        Summary("Accendi \(\.$pc)")
    }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        guard let device = DeviceStore.loadDevices().first(where: { $0.id == pc.id }) else {
            throw WakeError.deviceNotFound
        }
        try await WakeService.wake(device)
        let message = device.mode == .relay
            ? "Sto accendendo \(device.name)."
            : "Comando di accensione inviato a \(device.name)."
        return .result(dialog: "\(message)")
    }
}

struct AccendiPCShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: WakePCIntent(),
            phrases: [
                "Accendi \(\.$pc) con \(.applicationName)",
                "Sveglia \(\.$pc) con \(.applicationName)",
                "Usa \(.applicationName)"
            ],
            shortTitle: "Accendi PC",
            systemImageName: "power"
        )
    }
}

// Messaggi d'errore leggibili anche in Siri e Comandi Rapidi.
extension WakeError: CustomLocalizedStringResourceConvertible {
    var localizedStringResource: LocalizedStringResource {
        LocalizedStringResource(stringLiteral: errorDescription ?? "Operazione non riuscita.")
    }
}

import SwiftUI

struct DeviceEditView: View {
    @Environment(DeviceStore.self) private var store
    @Environment(PowerMonitor.self) private var monitor
    @Environment(\.dismiss) private var dismiss

    private let isNew: Bool
    @State private var draft: Device
    @State private var portText: String
    @State private var confirmDelete = false

    init(device: Device?) {
        // Senza relay configurato si parte dalla modalità Diretta (solo router).
        let defaultMode: ConnectionMode = RelaySettings.load().isConfigured ? .relay : .direct
        let initial = device ?? Device(name: "", mac: "", mode: defaultMode)
        isNew = device == nil
        _draft = State(initialValue: initial)
        _portText = State(initialValue: String(initial.port))
    }

    private var normalizedMAC: String? { MACAddress.normalize(draft.mac) }

    private var port: Int? {
        guard let value = Int(portText.trimmed), (1...65535).contains(value) else { return nil }
        return value
    }

    private var hostIsBroadcast: Bool {
        draft.mode == .direct && DirectSender.isBroadcast(draft.host.trimmed)
    }

    private var canSave: Bool {
        guard !draft.name.trimmed.isEmpty, normalizedMAC != nil else { return false }
        if draft.mode == .direct {
            return !draft.host.trimmed.isEmpty && port != nil && !hostIsBroadcast
        }
        return true
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    LabeledContent("Nome") {
                        TextField("Nome", text: $draft.name, prompt: Text("PC Studio"))
                            .multilineTextAlignment(.trailing)
                    }
                    LabeledContent("MAC") {
                        TextField("MAC", text: $draft.mac, prompt: Text("AA:BB:CC:DD:EE:FF"))
                            .multilineTextAlignment(.trailing)
                            .font(.body.monospaced())
                            .textInputAutocapitalization(.characters)
                            .autocorrectionDisabled()
                    }
                } header: {
                    Text("PC")
                } footer: {
                    if !draft.mac.trimmed.isEmpty && normalizedMAC == nil {
                        Text("Formato atteso: AA:BB:CC:DD:EE:FF.")
                            .foregroundStyle(.red)
                    } else {
                        Text("Su Windows lo trovi con «ipconfig /all», alla voce «Indirizzo fisico» della scheda Ethernet.")
                    }
                }

                Section {
                    Picker("Modalità", selection: $draft.mode) {
                        ForEach(ConnectionMode.allCases) { mode in
                            Text(mode.title).tag(mode)
                        }
                    }
                    .pickerStyle(.segmented)

                    if draft.mode == .relay {
                        LabeledContent("IP del PC") {
                            TextField("IP del PC", text: $draft.localIP, prompt: Text("facoltativo"))
                                .multilineTextAlignment(.trailing)
                                .keyboardType(.numbersAndPunctuation)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                        }
                    } else {
                        LabeledContent("Indirizzo") {
                            TextField("Indirizzo", text: $draft.host, prompt: Text("casa.duckdns.org"))
                                .multilineTextAlignment(.trailing)
                                .keyboardType(.URL)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                        }
                        LabeledContent("Porta UDP") {
                            TextField("Porta UDP", text: $portText, prompt: Text("9"))
                                .multilineTextAlignment(.trailing)
                                .keyboardType(.numberPad)
                        }
                    }
                } header: {
                    Text("Collegamento")
                } footer: {
                    connectionFooter
                }

                if !isNew {
                    Section {
                        Button("Elimina PC", role: .destructive) { confirmDelete = true }
                    }
                }
            }
            .navigationTitle(isNew ? "Nuovo PC" : "Modifica PC")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Annulla") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Salva", action: save)
                        .disabled(!canSave)
                }
            }
            .confirmationDialog("Eliminare «\(draft.name)»?", isPresented: $confirmDelete, titleVisibility: .visible) {
                Button("Elimina PC", role: .destructive) {
                    monitor.forget(draft.id)
                    store.delete(id: draft.id)
                    dismiss()
                }
            } message: {
                Text("Il PC viene rimosso solo da questa app.")
            }
        }
    }

    @ViewBuilder
    private var connectionFooter: some View {
        if hostIsBroadcast {
            Text(WakeError.broadcastNotAllowed.errorDescription ?? "")
                .foregroundStyle(.red)
        } else if draft.mode == .direct && !portText.isEmpty && port == nil {
            Text("La porta deve essere un numero tra 1 e 65535.")
                .foregroundStyle(.red)
        } else if draft.mode == .relay {
            Text("Il comando passa dal relay di casa, che lo inoltra al PC sulla rete locale: funziona da ovunque e anche dopo un riavvio del modem. L'IP serve solo a mostrare lo stato e, se cambia, il relay ritrova il PC dal MAC.")
        } else {
            Text("L'iPhone invia il pacchetto al router di casa tramite il nome DDNS, che segue i cambi di IP. Il router deve inoltrare questa porta UDP al PC (meglio all'indirizzo di broadcast, es. 192.168.1.255). Non funziona se l'operatore usa il CGNAT. Dalla Wi-Fi di casa serve il «NAT loopback» del router: per la prima prova usa la rete mobile.")
        }
    }

    private func save() {
        guard let mac = normalizedMAC else { return }
        var device = draft
        device.name = draft.name.trimmed
        device.mac = mac
        device.localIP = draft.localIP.trimmed
        device.host = draft.host.trimmed
        device.port = port ?? 9
        monitor.forget(device.id)
        store.upsert(device)
        dismiss()
    }
}

import SwiftUI

struct SettingsView: View {
    @Environment(DeviceStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var url = ""
    @State private var token = ""
    @State private var loaded = false
    @State private var busy = false
    @State private var feedback: Feedback?

    private enum Feedback: Equatable {
        case success(String)
        case failure(String)
    }

    private var settings: RelaySettings { RelaySettings(url: url, token: token) }

    private var appVersion: String {
        Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "1.0"
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    LabeledContent("Indirizzo") {
                        TextField("Indirizzo", text: $url, prompt: Text("https://relay.tailnet.ts.net"))
                            .multilineTextAlignment(.trailing)
                            .keyboardType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                    }
                    LabeledContent("Token") {
                        SecureField("Token", text: $token, prompt: Text("da config.json"))
                            .multilineTextAlignment(.trailing)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                    }
                } header: {
                    Text("Relay")
                } footer: {
                    Text("Con Tailscale usa l'indirizzo del relay nella tua rete Tailscale, ad esempio https://raspberrypi.nome-tailnet.ts.net. Con un nome DDNS indica anche la porta, ad esempio http://casa.duckdns.org:8765.")
                }

                Section {
                    Button {
                        Task { await testConnection() }
                    } label: {
                        HStack {
                            Text("Prova connessione")
                            Spacer()
                            if busy { ProgressView() }
                        }
                    }
                    .disabled(!settings.isConfigured || busy)

                    Button("Importa PC dal relay") {
                        Task { await importDevices() }
                    }
                    .disabled(!settings.isConfigured || busy)
                } footer: {
                    switch feedback {
                    case .success(let text):
                        Label(text, systemImage: "checkmark.circle.fill")
                            .foregroundStyle(.green)
                    case .failure(let text):
                        Label(text, systemImage: "xmark.octagon.fill")
                            .foregroundStyle(.red)
                    case .none:
                        EmptyView()
                    }
                }

                Section("Quando serve il relay") {
                    Text("Non serve se usi la modalità Diretta: l'app invia il pacchetto al router di casa tramite il nome DDNS. Il relay è un piccolo programma da tenere acceso in casa (es. su un Raspberry Pi): è utile se il tuo operatore usa il CGNAT o se il router non permette l'inoltro necessario, e in più mostra se il PC è acceso.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }

                Section {
                    LabeledContent("Versione", value: appVersion)
                }
            }
            .navigationTitle("Impostazioni")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Fine") {
                        settings.save()
                        dismiss()
                    }
                }
            }
            .onAppear {
                guard !loaded else { return }
                let saved = RelaySettings.load()
                url = saved.url
                token = saved.token
                loaded = true
            }
            .onDisappear {
                if loaded { settings.save() }
            }
        }
    }

    private func testConnection() async {
        busy = true
        feedback = nil
        defer { busy = false }
        do {
            let info = try await RelayClient(settings: settings).ping()
            settings.save()
            feedback = .success("Collegato a \(info.name ?? "relay") · versione \(info.version ?? "?")")
        } catch {
            feedback = .failure(error.localizedDescription)
        }
    }

    private func importDevices() async {
        busy = true
        feedback = nil
        defer { busy = false }
        do {
            let remote = try await RelayClient(settings: settings).devices()
            settings.save()
            var known = Set(store.devices.compactMap { MACAddress.normalize($0.mac) })
            var added = 0
            for item in remote {
                guard let mac = MACAddress.normalize(item.mac), !known.contains(mac) else { continue }
                store.upsert(Device(name: item.name, mac: mac, mode: .relay, localIP: item.ip ?? ""))
                known.insert(mac)
                added += 1
            }
            switch added {
            case 0: feedback = .success("Nessun PC nuovo da importare.")
            case 1: feedback = .success("Importato 1 PC.")
            default: feedback = .success("Importati \(added) PC.")
            }
        } catch {
            feedback = .failure(error.localizedDescription)
        }
    }
}

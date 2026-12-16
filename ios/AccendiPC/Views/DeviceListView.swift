import SwiftUI

struct DeviceListView: View {
    @Environment(DeviceStore.self) private var store
    @Environment(PowerMonitor.self) private var monitor
    @Environment(\.scenePhase) private var scenePhase

    @State private var editing: Device?
    @State private var isAdding = false
    @State private var showSettings = false

    var body: some View {
        NavigationStack {
            Group {
                if store.devices.isEmpty {
                    emptyState
                } else {
                    List {
                        ForEach(store.devices) { device in
                            DeviceRow(device: device) { editing = device }
                        }
                        .onDelete { offsets in
                            for index in offsets {
                                monitor.forget(store.devices[index].id)
                            }
                            store.delete(at: offsets)
                        }
                        .onMove { store.move(from: $0, to: $1) }
                    }
                    .refreshable { await monitor.refresh(store.devices) }
                }
            }
            .navigationTitle("Accendi PC")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button { showSettings = true } label: {
                        Image(systemName: "gearshape")
                    }
                    .accessibilityLabel("Impostazioni")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { isAdding = true } label: {
                        Image(systemName: "plus")
                    }
                    .accessibilityLabel("Aggiungi PC")
                }
            }
            .sheet(isPresented: $isAdding) {
                DeviceEditView(device: nil)
                    .environment(store)
                    .environment(monitor)
            }
            .sheet(item: $editing) { device in
                DeviceEditView(device: device)
                    .environment(store)
                    .environment(monitor)
            }
            .sheet(isPresented: $showSettings, onDismiss: refreshInBackground) {
                SettingsView()
                    .environment(store)
            }
            .task { await monitor.refresh(store.devices) }
            .onChange(of: store.devices) { _, _ in refreshInBackground() }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active { refreshInBackground() }
            }
        }
    }

    private var emptyState: some View {
        ContentUnavailableView {
            Label("Nessun PC", systemImage: "desktopcomputer")
        } description: {
            Text("Aggiungi il PC da accendere con il suo indirizzo MAC e il nome DDNS di casa.")
        } actions: {
            Button("Aggiungi PC") { isAdding = true }
                .buttonStyle(.borderedProminent)
            Button("Configura un relay (facoltativo)") { showSettings = true }
                .buttonStyle(.borderless)
        }
    }

    private func refreshInBackground() {
        Task { await monitor.refresh(store.devices) }
    }
}

#Preview {
    DeviceListView()
        .environment(DeviceStore.shared)
        .environment(PowerMonitor())
}

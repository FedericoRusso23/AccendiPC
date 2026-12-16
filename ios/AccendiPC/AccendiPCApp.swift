import SwiftUI

@main
struct AccendiPCApp: App {
    @State private var store = DeviceStore.shared
    @State private var monitor = PowerMonitor()

    var body: some Scene {
        WindowGroup {
            DeviceListView()
                .environment(store)
                .environment(monitor)
        }
    }
}

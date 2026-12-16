import SwiftUI

struct DeviceRow: View {
    let device: Device
    let onEdit: () -> Void

    @Environment(PowerMonitor.self) private var monitor

    var body: some View {
        let state = monitor.state(for: device)
        HStack(spacing: 12) {
            Button(action: onEdit) {
                HStack(spacing: 12) {
                    StatusIcon(state: state, mode: device.mode)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(device.name)
                            .font(.headline)
                            .foregroundStyle(.primary)
                            .lineLimit(1)
                        StatusText(state: state, mode: device.mode)
                            .font(.subheadline)
                    }
                    Spacer(minLength: 8)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityHint("Modifica il PC")

            Button {
                Task { await monitor.wake(device) }
            } label: {
                Text("Accendi")
                    .fontWeight(.semibold)
                    .frame(minWidth: 72)
            }
            .buttonStyle(.borderedProminent)
            .buttonBorderShape(.capsule)
            .disabled(state == .sending)
            .accessibilityLabel("Accendi \(device.name)")
        }
        .padding(.vertical, 6)
        .sensoryFeedback(trigger: state) { old, new in
            switch (old, new) {
            case (.sending, .waking), (.sending, .sent), (.waking, .online):
                return .success
            case (.sending, .failed), (.waking, .timedOut):
                return .error
            default:
                return nil
            }
        }
    }
}

struct StatusIcon: View {
    let state: PowerState
    let mode: ConnectionMode

    var body: some View {
        Group {
            switch state {
            case .checking, .sending:
                ProgressView().controlSize(.small)
            default:
                Image(systemName: symbol)
                    .font(.title2)
                    .foregroundStyle(color)
                    .symbolEffect(.pulse, isActive: isWaking)
            }
        }
        .frame(width: 28, height: 28)
        .accessibilityHidden(true)
    }

    private var isWaking: Bool {
        if case .waking = state { return true }
        return false
    }

    private var symbol: String {
        switch state {
        case .online, .waking: return "power.circle.fill"
        case .failed, .timedOut: return "exclamationmark.circle.fill"
        case .sent: return "paperplane.circle.fill"
        default: return mode == .direct ? "paperplane.circle" : "power.circle"
        }
    }

    private var color: Color {
        switch state {
        case .online: return .green
        case .waking: return .orange
        case .failed, .timedOut: return .red
        case .sent: return .accentColor
        default: return .secondary
        }
    }
}

struct StatusText: View {
    let state: PowerState
    let mode: ConnectionMode

    var body: some View {
        switch state {
        case .waking(let since):
            HStack(spacing: 4) {
                Text("In accensione ·")
                Text(since, style: .timer).monospacedDigit()
            }
            .foregroundStyle(.orange)
        case .failed(let message):
            Text(message)
                .foregroundStyle(.red)
                .lineLimit(3)
        case .timedOut:
            Text("Nessuna risposta: controlla il Wake-on-LAN del PC")
                .foregroundStyle(.red)
        default:
            Text(text).foregroundStyle(.secondary)
        }
    }

    private var text: String {
        switch state {
        case .checking: return "Verifico lo stato…"
        case .online: return "Acceso"
        case .offline: return "Spento"
        case .sending: return "Invio del comando…"
        case .sent: return "Comando inviato"
        default: return mode == .relay ? "Stato sconosciuto" : "Modalità diretta"
        }
    }
}

import SwiftUI

@main
struct WhyFlaggedApp: App {
    var body: some Scene {
        WindowGroup {
            WhyFlaggedConsole()
        }
    }
}

struct WhyFlaggedConsole: View {
    @State private var scenario = DemoScenario()
    @State private var tab = ConsoleTab.monitor

    private enum ConsoleTab {
        case monitor, timeline, policy
    }

    var body: some View {
        TabView(selection: $tab) {
            NavigationStack {
                monitor
                    .navigationTitle("WhyFlagged")
            }
            .tabItem { Label("Monitor", systemImage: "waveform.path.ecg") }
            .tag(ConsoleTab.monitor)

            NavigationStack {
                timeline
                    .navigationTitle("Timeline")
            }
            .tabItem { Label("Timeline", systemImage: "list.bullet.rectangle") }
            .tag(ConsoleTab.timeline)

            NavigationStack {
                policy
                    .navigationTitle("Policy Lab")
            }
            .tabItem { Label("Policy Lab", systemImage: "checkmark.shield") }
            .tag(ConsoleTab.policy)
        }
        .tint(Color(red: 0.48, green: 0.94, blue: 0.88))
        .preferredColorScheme(.dark)
    }

    private var monitor: some View {
        List {
            Section {
                Text("The sample assistant looks up stock, then tries to contact an outside website.")
                    .foregroundStyle(.secondary)
                Button("Run sample assistant", systemImage: "play.fill") {
                    scenario.run()
                }
                .buttonStyle(.borderedProminent)
                Button("Reset demo", systemImage: "arrow.counterclockwise") {
                    scenario.reset()
                }
            } header: {
                Text("Fictional replay")
            }
            Section("Activity") {
                if scenario.actions.isEmpty {
                    Text("Run the sample to see both actions.")
                        .foregroundStyle(.secondary)
                }
                ForEach(scenario.actions) { action in
                    VStack(alignment: .leading, spacing: 5) {
                        Text(action.name).font(.headline)
                        Text(action.target)
                            .font(.system(.footnote, design: .monospaced))
                            .foregroundStyle(.secondary)
                        Label(action.allowed ? "Passed" : "Flagged",
                              systemImage: action.allowed ? "checkmark.circle" : "exclamationmark.triangle")
                            .foregroundStyle(action.allowed ? Color.mint : Color.orange)
                    }
                    .padding(.vertical, 4)
                }
                if scenario.hasIncident {
                    Button("Open incident timeline", systemImage: "arrow.right.circle") {
                        tab = .timeline
                    }
                }
            }
        }
    }

    private var timeline: some View {
        List {
            if scenario.hasIncident {
                Section("Needs review") {
                    Label("Relationship unconfirmed", systemImage: "questionmark.circle")
                        .foregroundStyle(.orange)
                    Text(scenario.flaggedReason)
                    Text("Both signals concern the inventory app. The advisory does not establish what caused the request.")
                }
                Section("Evidence") {
                    LabeledContent("09:00 UTC", value: "Sample dependency advisory")
                    LabeledContent("09:12 UTC", value: "Blocked request to \(scenario.destination)")
                }
                Section("What to check next") {
                    ForEach(scenario.nextChecks, id: \.self) { check in
                        Text(check)
                    }
                }
                Section {
                    ShareLink(item: scenario.incidentReport,
                              subject: Text("WhyFlagged incident report")) {
                        Label("Share incident report", systemImage: "square.and.arrow.up")
                    }
                }
            } else {
                Section("Incident status") {
                    Text(scenario.hasRun ? "No incident. Both actions passed." : "Run the sample assistant from Monitor.")
                    Button("Go to Monitor") { tab = .monitor }
                }
            }
        }
    }

    private var policy: some View {
        Form {
            Section("Sample website policy") {
                Toggle("Approve \(scenario.destination)", isOn: Binding(
                    get: { scenario.websiteApproved },
                    set: { scenario.configure(websiteApproved: $0) }
                ))
                Text("Change the sample policy and rerun the assistant to see whether the website request is flagged.")
                    .foregroundStyle(.secondary)
                Button("Run with this policy") {
                    scenario.run()
                    tab = .monitor
                }
            }
        }
    }
}

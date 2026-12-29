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
            if !scenario.hasRun {
                Section {
                    VStack(alignment: .leading, spacing: 12) {
                        Label("Interactive demo", systemImage: "shield.lefthalf.filled")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.mint)
                        Text("What did the AI just do?")
                            .font(.title2.bold())
                            .accessibilityAddTraits(.isHeader)
                        Text("WhyFlagged shows what an AI assistant tried to do, why an action needs review, and what a person can check next.")
                        Text("In this sample, a stock lookup is allowed. An outside website needs approval.")
                            .foregroundStyle(.secondary)
                        Button("Run sample assistant", systemImage: "play.fill") {
                            scenario.run()
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.mint)
                        .foregroundStyle(.black)
                        Text("Fictional data · No live requests")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 12)
                }
                Section("What you’ll try") {
                    guideStep("1", "Run the assistant",
                              "See the stock lookup and website request side by side.")
                    guideStep("2", "Open the incident",
                              "Find out why the website was flagged and what to check.")
                    guideStep("3", "Try a policy change",
                              "Approve the website in Policy Lab and see what changes.")
                }
            } else {
                Section("Demo result") {
                    Label(scenario.hasIncident ? "1 passed · 1 flagged" : "2 passed · No incident",
                          systemImage: scenario.hasIncident ? "exclamationmark.shield" : "checkmark.shield")
                        .font(.headline)
                        .foregroundStyle(scenario.hasIncident ? Color.orange : Color.mint)
                    Text(scenario.hasIncident
                         ? "The stock lookup was allowed. The website request needs review because the sample policy doesn’t approve its destination."
                         : "The sample policy now allows the website. Both actions passed, so this run has no incident.")
                    Button("Reset demo", systemImage: "arrow.counterclockwise") {
                        scenario.reset()
                    }
                }
            }
            if scenario.hasRun {
                activity
            }
        }
    }

    private func guideStep(_ number: String, _ title: String, _ detail: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(number)
                .font(.subheadline.weight(.semibold).monospacedDigit())
                .padding(8)
                .background(.mint.opacity(0.15), in: Circle())
                .foregroundStyle(.mint)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.headline)
                Text(detail).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 3)
        .accessibilityElement(children: .combine)
    }

    private var activity: some View {
        Section("What the assistant tried") {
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

    private var timeline: some View {
        List {
            if scenario.hasIncident {
                Section("Needs review") {
                    Label("Relationship unconfirmed", systemImage: "questionmark.circle")
                        .foregroundStyle(.orange)
                    Text(scenario.flaggedReason)
                    Text("Both signals concern the inventory app. The advisory does not establish what caused the request.")
                }
                Section("What does flagged mean?") {
                    Text("The request broke a rule in this sample. Review the request and its context before deciding what happened.")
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
                Section("Try the other outcome") {
                    Button("Open Policy Lab", systemImage: "checkmark.shield") {
                        tab = .policy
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
            Section("Try a policy change") {
                Text("A policy is a set of rules for what the assistant is allowed to do. Turn on approval for the sample website, then run the assistant again.")
                Toggle("Approve \(scenario.destination)", isOn: Binding(
                    get: { scenario.websiteApproved },
                    set: { scenario.configure(websiteApproved: $0) }
                ))
                Text("This switch only changes the fictional demo.")
                    .foregroundStyle(.secondary)
                Button("Run with this policy") {
                    scenario.run()
                    tab = .monitor
                }
            }
        }
    }
}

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
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var scenario = DemoScenario()
    @State private var tab = ConsoleTab.monitor
    @State private var showsGuide = false
    @State private var showsComparison = false

    private enum ConsoleTab {
        case monitor, timeline, policy
    }

    var body: some View {
        TabView(selection: $tab) {
            NavigationStack {
                monitor
                    .navigationTitle("WhyFlagged")
                    .toolbar {
                        ToolbarItem(placement: .primaryAction) {
                            Button("Learn", systemImage: "book") {
                                showsGuide = true
                            }
                        }
                    }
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
        .sheet(isPresented: $showsGuide) {
            NavigationStack {
                learnGuide
                    .navigationTitle("WhyFlagged guide")
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Done") { showsGuide = false }
                        }
                    }
            }
        }
        .sheet(isPresented: $showsComparison) {
            NavigationStack {
                comparison
                    .navigationTitle("Compare outcomes")
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Done") { showsComparison = false }
                        }
                    }
            }
        }
    }

    private var comparison: some View {
        List {
            Section {
                Text("Same assistant, same two actions. Only the website approval changes.")
            }
            Section("Sample results") {
                Group {
                    if dynamicTypeSize.isAccessibilitySize {
                        VStack(alignment: .leading, spacing: 12) { comparisonCards }
                    } else {
                        ViewThatFits(in: .horizontal) {
                            HStack(alignment: .top, spacing: 12) { comparisonCards }
                            VStack(alignment: .leading, spacing: 12) { comparisonCards }
                        }
                    }
                }
                .padding(.vertical, 4)
            }
            Section("What changes?") {
                Text(DemoScenario.approvalSummary)
                Button("Try it in Policy Lab", systemImage: "checkmark.shield") {
                    showsComparison = false
                    tab = .policy
                }
            }
            Section {
                ShareLink(item: DemoScenario.comparisonReport,
                          subject: Text("WhyFlagged comparison report")) {
                    Label("Share comparison", systemImage: "square.and.arrow.up")
                }
            }
        }
    }

    @ViewBuilder
    private var comparisonCards: some View {
        comparisonCard("Unapproved", websiteApproved: false)
        comparisonCard("Approved", websiteApproved: true)
    }

    private func comparisonCard(_ title: String, websiteApproved: Bool) -> some View {
        let sample = DemoScenario.replay(websiteApproved: websiteApproved)
        return VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.headline)
                .accessibilityAddTraits(.isHeader)
            ForEach(sample.actions) { action in
                VStack(alignment: .leading, spacing: 4) {
                    Text(action.name)
                        .font(.subheadline)
                    Label(action.status,
                          systemImage: action.allowed ? "checkmark.circle" : "exclamationmark.triangle")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(action.allowed ? Color.mint : Color.orange)
                }
                .accessibilityElement(children: .combine)
            }
            Text(sample.hasIncident ? "Incident in Timeline" : "No incident")
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
        .frame(minWidth: dynamicTypeSize.isAccessibilitySize ? nil : 135,
               maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(.white.opacity(0.07), in: RoundedRectangle(cornerRadius: 12))
    }

    private var learnGuide: some View {
        List {
            Section("What problem does this solve?") {
                Text("An AI assistant can do more than answer questions. It can look up information or contact an outside service. WhyFlagged helps a team review those actions and understand which rules apply.")
            }
            Section("Try this in the demo") {
                guideStep("1", "Ask the assistant to run",
                          "Monitor shows a permitted stock lookup and a request to an outside website.")
                guideStep("2", "Read the incident",
                          "Timeline shows the blocked request, a sample software warning, and what you can check next.")
                guideStep("3", "Change one rule",
                          "In Policy Lab, approve the sample website and rerun. Compare the new result with your first run.")
            }
            Section("Terms you’ll see") {
                term("Policy", "A set of rules for what the assistant is allowed to do.")
                term("Flagged", "An action needs review because it broke a rule in this demo.")
                term("Dependency advisory", "A warning about software the app uses. Check which version is installed to see whether the warning applies.")
                term("Relationship unconfirmed", "Two events concern the same app. More evidence is needed to tell whether one caused the other.")
            }
            Section("Where the data comes from") {
                Text("The demo uses fictional events stored in the app. Changing the sample policy only affects your next demo run. It does not contact the website or change a real security policy.")
            }
        }
    }

    private func term(_ title: String, _ definition: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.headline)
            Text(definition).foregroundStyle(.secondary)
        }
        .padding(.vertical, 3)
        .accessibilityElement(children: .combine)
    }

    private var monitor: some View {
        List {
            if !scenario.hasRun {
                Section {
                    VStack(alignment: .leading, spacing: 12) {
                        Image("WhyFlaggedLogo")
                            .resizable()
                            .scaledToFit()
                            .frame(maxWidth: 185)
                            .padding(10)
                            .background(Color(red: 0.66, green: 0.94, blue: 0.87),
                                        in: RoundedRectangle(cornerRadius: 10))
                            .accessibilityHidden(true)
                        Text("What did the AI just do?")
                            .font(.title2.bold())
                            .accessibilityAddTraits(.isHeader)
                        Text("WhyFlagged shows what an AI assistant tried to do, why an action needs review, and what a person can check next.")
                        Text("Try a stock lookup and a request to an outside website.")
                            .foregroundStyle(.secondary)
                        routingPreview
                        Button("Run sample assistant", systemImage: "play.fill") {
                            runDemo()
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
                .listRowBackground(consoleBackground)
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
                    Label(scenario.hasIncident ? "Website needs review" : "No incident",
                          systemImage: scenario.hasIncident ? "exclamationmark.shield" : "checkmark.shield")
                        .font(.title3.bold())
                        .foregroundStyle(scenario.hasIncident ? Color.orange : Color.mint)
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 10) { resultMetrics }
                        VStack(alignment: .leading, spacing: 10) { resultMetrics }
                    }
                    Text(scenario.hasIncident
                         ? "The stock lookup was allowed. The website request needs review because the sample policy doesn’t approve its destination."
                         : "The sample policy now allows the website. Both actions passed, so this run has no incident.")
                    if scenario.hasIncident {
                        Button("Review flagged request", systemImage: "arrow.right.circle.fill") {
                            tab = .timeline
                        }
                    }
                    Button("Compare outcomes", systemImage: "rectangle.split.2x1") {
                        showsComparison = true
                    }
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

    private var consoleBackground: some View {
        LinearGradient(
            colors: [Color(red: 0.07, green: 0.21, blue: 0.22),
                     Color(red: 0.08, green: 0.10, blue: 0.16)],
            startPoint: .topLeading, endPoint: .bottomTrailing
        )
    }

    private var routingPreview: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Sample assistant", systemImage: "cpu")
                .font(.subheadline.weight(.semibold))
            Label("Stock lookup", systemImage: "arrow.turn.down.right")
                .foregroundStyle(.mint)
            Label("Outside website", systemImage: "arrow.turn.down.right")
                .foregroundStyle(.orange)
        }
        .font(.subheadline)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(.black.opacity(0.28), in: RoundedRectangle(cornerRadius: 12))
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var resultMetrics: some View {
        metric(scenario.actions.filter { $0.allowed }.count, "Passed", "checkmark.circle", .mint)
        metric(scenario.actions.filter { !$0.allowed }.count, "Flagged", "exclamationmark.triangle", .orange)
    }

    private func metric(_ count: Int, _ title: String, _ icon: String, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(count, format: .number)
                .font(.title2.weight(.bold).monospacedDigit())
            Label(title, systemImage: icon)
                .font(.subheadline.weight(.medium))
                .fixedSize(horizontal: true, vertical: false)
        }
        .foregroundStyle(color)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
        .accessibilityElement(children: .combine)
    }

    private func runDemo() {
        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.2)) {
            scenario.run()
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
                    Label(action.name, systemImage: action.target == scenario.destination ? "globe" : "shippingbox")
                        .font(.headline)
                    Text(action.target)
                        .font(.system(.footnote, design: .monospaced))
                        .foregroundStyle(.secondary)
                    Label(action.status,
                          systemImage: action.allowed ? "checkmark.circle" : "exclamationmark.triangle")
                        .foregroundStyle(action.allowed ? Color.mint : Color.orange)
                    Text(action.explanation)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
                .padding(.vertical, 4)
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
                Button("Compare outcomes", systemImage: "rectangle.split.2x1") {
                    showsComparison = true
                }
                Button("Run with this policy") {
                    runDemo()
                    tab = .monitor
                }
            }
        }
    }
}

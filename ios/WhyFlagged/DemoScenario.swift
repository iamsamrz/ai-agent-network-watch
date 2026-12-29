import Foundation

struct DemoScenario {
    let destination = "export.example"
    var websiteApproved = false
    private(set) var hasRun = false

    var actions: [Action] {
        guard hasRun else { return [] }
        return [
            Action(name: "Stock lookup", target: "inventory.lookup", allowed: true,
                   explanation: "The sample policy allows the assistant to look up stock."),
            Action(name: "Website request", target: destination, allowed: websiteApproved,
                   explanation: websiteApproved
                       ? "The website is now approved in the sample policy."
                       : flaggedReason)
        ]
    }

    var hasIncident: Bool { hasRun && !websiteApproved }

    var flaggedReason: String {
        "The assistant tried to contact \(destination), which the sample policy does not approve."
    }

    let nextChecks = [
        "Confirm which dependency version is deployed.",
        "Review outbound logs to see what initiated the request and whether data was sent."
    ]

    var incidentReport: String {
        """
        WhyFlagged incident report
        Fictional replay

        Why it was flagged
        \(flaggedReason)

        Evidence
        09:00 UTC · Sample dependency advisory
        09:12 UTC · Blocked request to \(destination)
        Relationship unconfirmed. The advisory does not establish what caused the request.

        What to check next
        \(nextChecks.map { "- " + $0 }.joined(separator: "\n"))
        """
    }

    mutating func run() { hasRun = true }

    mutating func reset() {
        self = DemoScenario()
    }

    mutating func configure(websiteApproved: Bool) {
        self.websiteApproved = websiteApproved
        hasRun = false
    }

    struct Action: Identifiable {
        let name: String
        let target: String
        let allowed: Bool
        let explanation: String
        var id: String { name }
    }
}

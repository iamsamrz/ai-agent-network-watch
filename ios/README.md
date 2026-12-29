# WhyFlagged for iPhone

<img src="WhyFlagged/Assets.xcassets/WhyFlaggedLogo.imageset/WhyFlaggedLogo.png" alt="WhyFlagged question-mark pennant logo" width="240" />

This SwiftUI prototype runs a fictional security demo offline on iOS 17 or later.

- **Monitor** runs the sample assistant and shows which actions passed or were flagged.
- **Timeline** shows the advisory and blocked request together, with their relationship marked unconfirmed.
- **Policy Lab** lets you approve the sample website and rerun the scenario.

Open `WhyFlagged.xcodeproj` in Xcode 15 or later, select an iPhone simulator,
and run the **WhyFlagged** target. To run on a connected iPhone, select your
development team in the target’s Signing & Capabilities settings. The demo
uses bundled sample data and makes no calls to a collector.

## Try the guided demo

Monitor starts with the **What did the AI just do?** welcome card. The
sample assistant preview shows the two actions it will try.

<img src="docs/monitor-dashboard.png" alt="Redesigned WhyFlagged Monitor welcome screen with the sample assistant preview and Run sample assistant button" width="300" />

1. In **Monitor**, tap **Run sample assistant**. The result shows **1 Passed**
   and **1 Flagged**. The stock lookup is allowed and the outside website
   request needs review. Each action shows its reason below the result.
2. Tap **Review flagged request** to open **Timeline**. It explains why
   `export.example` was blocked, what evidence is available, and what
   to check next.
3. Tap **Open Policy Lab** in Timeline, turn on **Approve export.example**,
   and tap **Run with this policy**. Monitor shows **2 Passed** and
   **0 Flagged**. Timeline reads **No incident. Both actions passed.**

Tap **Reset demo** in Monitor to return to the welcome screen and try it again.

## Compare outcomes

Open **Compare outcomes** from **Monitor** after running the sample, or tap
**Compare outcomes** directly in **Policy Lab**. The comparison shows both
versions of the same sample run:

- **Unapproved:** The stock lookup passes, the website request is flagged,
  and Timeline has an incident.
- **Approved:** Both actions pass, and Timeline has no incident.

The comparison leaves your current run and sample policy unchanged. Tap
**Try it in Policy Lab** to test the approval yourself, or **Done** to close it.

Samar verified **Compare outcomes** directly on the iPhone 18 Pro Max.
It opened from both **Monitor** and **Policy Lab** and showed the approved
and unapproved results described above. **Try it in Policy Lab** closed the
comparison and returned to the **Approve export.example** switch.

### Share the comparison

Tap **Share comparison** to open the iOS share sheet, then choose **Copy**
to copy the plain-text report. It lists both results and explains that
approving `export.example` changed the website request from **Flagged**
to **Passed**. The stock lookup passed in both runs, and the approved run
had **No incident**.

Samar verified **Share comparison → Copy** on the iPhone 18 Pro Max and
confirmed that the copied report included both outcomes and what changed
after approval.

## Learn guide and Monitor explanations

The welcome screen shows the WhyFlagged logo. The question-mark pennant
also appears as the app icon on the iPhone Home Screen.

Tap **Learn** in the Monitor toolbar to open the guide. It explains what
WhyFlagged does, walks through the demo, and defines terms such as
**policy**, **flagged**, and **dependency advisory**. Tap **Done** to return.

After a run, Monitor shows a plain-language reason under each result:

- **Stock lookup · Passed** — The sample policy allows the stock lookup.
- **Website request · Flagged** — The assistant tried to contact
  `export.example`, which the sample policy does not approve.
- **Website request · Passed** — After approval in Policy Lab, the sample
  policy allows `export.example`.

## Physical iPhone verification

Verified on an iPhone 18 Pro Max running iOS 27.2.1 with a development build.

- With `export.example` unapproved, Monitor showed the stock lookup as
  **Passed** and the website request as **Flagged**. Timeline showed the
  blocked request and marked its relationship to the sample dependency
  advisory as **unconfirmed**. Observed through iPhone Mirroring.
- After approving `export.example` in Policy Lab and tapping **Run with this
  policy**, both actions showed **Passed** and Timeline displayed
  **“No incident. Both actions passed.”** Confirmed by Samar directly on
  the iPhone.

### Redesigned Monitor dashboard

Samar verified the redesigned dashboard directly on the iPhone 18 Pro Max:

- With `export.example` unapproved, Monitor showed **1 Passed** and
  **1 Flagged**.
- Tapping **Review flagged request** opened Timeline.
- After approving the website in Policy Lab and rerunning, Monitor showed
  **2 Passed** and **0 Flagged**, and Timeline showed **No incident**.

## Reading this guide in Safari

On the iPhone 18 Pro Max, the **WhyFlagged for iPhone and Xcode setup** link
in the [main README](../README.md#iphone-app) opened this guide in Safari.
The Xcode setup instructions and both on-device demo results were readable
without zooming or scrolling sideways.

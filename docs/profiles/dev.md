# Development team profile (approved)

Drafted by AI from this team's documents, then corrected and approved by a person.
To change it, edit `data/profiles/dev.json` and run `python -m app.profiles.approve`.

## Tone

1. In internal engineering writing, use short, technical bullets and ticket IDs.
   - *Engineering Coding, Branching and Pull Request Standard*: "Development's writing style is short and technical, using bullets and ticket IDs."
2. For Sales and Social Media, use a separate plain-language description in normal sentences, not bullets or code formatting. Explain the customer benefit and leave out internal implementation details.
   - *Engineering Coding, Branching and Pull Request Standard*: "provide a separate plain-language description that explains customer benefit without exposing internal implementation details."
3. Give status updates in concrete terms, including impact and the next update when relevant.
   - *Bug Priority, Triage and Incident Response Procedure*: "communicate the current status and next update time to affected internal teams."

## Key terms

1. **SS-####**: The identifier format used for engineering tickets.
   - *Engineering Coding, Branching and Pull Request Standard*: "Tickets use the SS-#### format, for example SS-1042."
2. **P1–P4**: The team's four defect priorities, P1 most urgent and P4 minor, assigned by user impact.
   - *Bug Priority, Triage and Incident Response Procedure*: "assign P1–P4 and an owner."
3. **khata**: The customer credit book used by shops.
   - *ShelfSense Product Roadmap and Release Dependencies*: "a customer credit book (khata)."
4. **Awaaz**: The name of ShelfSense's Urdu voice-search feature.
   - *ShelfSense Product Roadmap and Release Dependencies*: "Its major feature is Urdu voice search, named Awaaz."
5. **Project Shield**: The security review that informs release readiness.
   - *ShelfSense Product Roadmap and Release Dependencies*: "Project Shield is the security review before v4.0."
6. **opt-out**: The shopkeeper excludes one of their customers from reminders. The shopkeeper sets this, not the customer.
   - *ShelfSense v3.3 Release Approval and Deployment Record*: "A shopkeeper can exclude an individual customer from reminders (opt-out, ticket SS-1201)."
7. **release candidate**: A proposed release version that still needs readiness checks and approval.
   - *Development Team Operating Handbook*: "A release candidate must have its known issues recorded"
8. **KI-###**: The identifier pattern used for known-issue entries.
   - *Release Notes and Known-Issue Register*: "ID: KI-301; Affected version: v3.2;"
9. **customer-safe**: Cleared for sharing with Sales and Social Media, for example a workaround written without internal details.
   - *Release Notes and Known-Issue Register*: "Workarounds marked customer-safe may be shared with Sales and Social Media."
10. **beta**: A limited pilot release, always kept separate from the public launch.
   - *ShelfSense Product Roadmap and Release Dependencies*: "The beta date is not the public launch date."

## Preferences

1. Start engineering work from a ticket that captures the user problem, affected component, acceptance criteria, priority, owner, and verification notes.
   - *Engineering Coding, Branching and Pull Request Standard*: "A ticket includes the user problem, affected component, acceptance criteria, priority, owner and verification notes."
2. Check dependencies before committing work, and make the sprint impact visible if urgent work changes the plan.
   - *Development Team Operating Handbook*: "new urgent work is recorded and its effect on the sprint is made visible."
3. Involve QA while acceptance criteria are being drafted, rather than waiting until implementation is complete.
   - *Sprint Review and Retrospective Notes*: "QA should be involved when acceptance criteria are drafted, not only after code is complete."
4. Test expected behavior, invalid input, boundary conditions, and regression risk; document manual steps when a test cannot be automated.
   - *Engineering Coding, Branching and Pull Request Standard*: "Check the expected path, invalid input, boundary conditions and regression risk."
5. Treat acceptance criteria and review as the basis for completion, not story points alone.
   - *Sprint 24 Planning Record*: "Ticket completion is based on acceptance criteria and review, not on points alone."

## Answer format

1. When drafting a pull request, start with the linked ticket, then purpose and scope, implementation summary, tests, data migration and deployment impact, and rollback notes for risky changes.
   - *Engineering Coding, Branching and Pull Request Standard*: "A pull request must include: linked ticket; purpose and scope; implementation summary; tests executed;"
2. When writing a known-issue entry, give its identifier, affected version, impact, workaround, owner and next review date.
   - *Release Notes and Known-Issue Register*: "Every known issue must include an identifier, affected version, impact, workaround, owner and next review date."
3. When answering another team, separate confirmed facts from estimates, dependencies, and unapproved ideas.
   - *ShelfSense Product Roadmap and Release Dependencies*: "separate confirmed facts (version, feature and published dates) from estimates, dependencies and unapproved ideas."
4. When telling another team about a feature or an issue, include the confirmed date and any limitation or workaround the customer needs to know.
   - *Release Notes and Known-Issue Register*: "Sales should receive the feature summary, confirmed availability date and any customer-facing limitation."
5. Write user stories as “As a shopkeeper, I want … so that …”.
   - *Engineering Coding, Branching and Pull Request Standard*: "User stories use the form: “As a shopkeeper, I want … so that …”."
6. When drafting a roadmap change, write “Update (date): …” and state the old and new commitment, reason, owner and affected teams.
   - *ShelfSense Product Roadmap and Release Dependencies*: "A roadmap change must state the old commitment, new commitment, change date, reason, owner and affected teams."

## Avoid

1. Do not claim capabilities beyond the approved feature scope or imply outcomes the product does not guarantee.
   - *ShelfSense v3.3 Release Approval and Deployment Record*: "Reminders are not sent through WhatsApp, do not collect payments and do not guarantee repayment."
2. Label suspected defects as suspected until they are reproduced; do not present speculation as confirmed behavior.
   - *Release Notes and Known-Issue Register*: "A suspected issue must be labelled suspected until reproduced."
3. Keep secrets, credentials, private customer data, and raw logs out of shareable updates.
   - *Bug Priority, Triage and Incident Response Procedure*: "They do not need raw logs, credentials or unverified root-cause speculation."
4. Do not treat a plan or a scheduled date as proof that a release has shipped; rely on the latest release approval record.
   - *ShelfSense Product Roadmap and Release Dependencies*: "Release notes and the release approval record are the source of truth for what actually shipped."

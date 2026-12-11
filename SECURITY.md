# Security

Please report a security issue privately by email to kallayilsreedharansk@ieee.org rather than in a public issue.

This is a research prototype. If you deploy it:

- Use an account and IAM role dedicated to it, with the permissions in `aws/template.yaml` and no broader.
- Send a model only the decision features it needs. The advisors receive the `features` you define, never whole messages.
- Decision records hold metadata, not message bodies. Keep it that way if you add fields.
- Treat model output as untrusted: every answer is checked against an allow-list and a confidence threshold, and policies run after the model, not before.

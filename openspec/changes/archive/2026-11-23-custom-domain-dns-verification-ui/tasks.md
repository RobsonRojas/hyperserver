## 1. Panel DNS Display

- [x] 1.1 Render a per-domain verification state for pending, verified and failed bindings.
- [x] 1.2 Display exact TXT record name, TXT value and record type for pending and failed domains.
- [x] 1.3 Display exact A or CNAME access instructions using the configured Edge Host IP or platform target.
- [x] 1.4 Add copy controls for TXT host, TXT value and access target while keeping visible fallback text.
- [x] 1.5 Omit custom DNS instructions for platform subdomains managed directly by the platform.

## 2. Verification Interaction

- [x] 2.1 Add a verification button for pending and failed custom domains.
- [x] 2.2 Call `POST /api/domains/{domain}/verify` and reload domain state after the attempt.
- [x] 2.3 Handle success, missing/mismatched TXT, DNS unavailable and rate-limit outcomes with clear feedback.
- [x] 2.4 Disable repeated verification while an attempt is in progress and preserve remove-domain behavior.

## 3. Tests

- [x] 3.1 Add API coverage confirming complete TXT/A/CNAME data is exposed for domain instructions.
- [x] 3.2 Add browser coverage for pending, verified and failed domain states.
- [x] 3.3 Add browser coverage for the verification button and updated status after success or failure.

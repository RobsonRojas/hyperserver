## Why

Users need the ability to host their generated landing pages on their own custom domains (or subdomains) to maintain brand identity and professionalism. Currently, the system can serve domains, but lacks a user-facing panel to configure them, clear DNS instructions, and dynamic C++ routing support for both root domains and subdomains per page.

## What Changes

- Add a User Panel interface for custom domain and subdomain configuration.
- Provide clear, intuitive DNS setup instructions (e.g., A/CNAME records) within the panel.
- Enhance the C++ Edge Host to dynamically route requests based on custom domains and subdomains mapped to specific pages.
- Add integration tests to ensure domain routing works correctly from end to end.

## Capabilities

### New Capabilities
- `custom-domain`: Support for binding custom domains and subdomains to specific landing pages, including the user panel and DNS instruction generation.
- `edge-routing`: Enhance the routing logic in the C++ Edge Host to support dynamic host lookups for custom domains and subdomains.

### Modified Capabilities

## Impact

- **Edge Host (C++)**: `main.cpp` and routing logic will need to handle dynamic domain mappings instead of hardcoded ones or simple file paths.
- **Frontend / Panel**: New UI components for domain settings and DNS instructions.
- **Tests**: New integration tests mapping virtual domains and subdomains to `localhost`.

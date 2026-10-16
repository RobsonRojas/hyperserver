## Context
Currently, the Edge Host maps virtual domains (like `site1.com`) using an internal static table (or limited matching from `worker_process`). To support user-defined custom domains, we need an administrative panel, a persistent backend mapping store, and the C++ routing component must efficiently query these mappings without hardcoded references.

## Goals / Non-Goals

**Goals:**
- Provide a simple UI for users to map a domain (e.g., `www.mybrand.com`) to their generated landing page ID.
- Provide DNS instructions based on the configured domain.
- Make the C++ Edge Host dynamically resolve incoming `Host:` headers to the respective page directories.

**Non-Goals:**
- SSL/TLS certificate provisioning (Let's Encrypt / ACME) is out of scope for this specific task; we focus on routing HTTP first.

## Decisions

**1. Dynamic Routing in C++**
- We will implement a `domain_routing_table` populated from a configuration file or a database. For this change, since the platform payload is currently file-based (e.g. `/output/site1.com`), the C++ router will check if the directory `/tmp/superserver_deploy/current/ai-landing-engine/output/<host>` exists. If so, it serves it. This avoids a complex database lookup on every request in the initial implementation.
  *Alternative*: Full database connection in C++. Rejected due to added latency and complexity. File-based directory mapping is O(1) and simple.

**2. Frontend Domain Panel**
- We will add a "Custom Domain" section in the UI (HTML/JS/CSS payload) or the user's dashboard that prompts for the domain.
- The instructions will dynamically show whether an A record (for root domains) or CNAME record (for subdomains) should be configured.

## Risks / Trade-offs

- **Risk:** High latency if disk lookups are slow.
  **Mitigation:** `open()` is fast for local disk, and we can add caching to `domain_routing_table` in memory in future iterations.
- **Risk:** Malicious users binding domains they don't own.
  **Mitigation:** We only serve the content. If they don't own the domain, their DNS won't point to us anyway.

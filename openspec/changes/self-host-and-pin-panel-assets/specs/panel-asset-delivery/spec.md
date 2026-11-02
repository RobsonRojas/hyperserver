## Purpose

Entrega os ativos do painel de forma fixa, local e compatível com uma CSP estrita.

## ADDED Requirements

### Requirement: Panel assets are pinned and served locally
The system SHALL serve every script and stylesheet the panel needs from its own origin with fixed versions, so the panel works without third-party hosts.

#### Scenario: CDN unreachable
- **WHEN** the visitor cannot reach any third-party host
- **THEN** the panel loads and works

#### Scenario: Version fixed
- **WHEN** a new upstream release is published
- **THEN** the panel does not change until the pinned version is updated deliberately

### Requirement: Panel policy needs no eval or CDN
The panel's content security policy SHALL NOT allow runtime code evaluation or third-party script hosts.

#### Scenario: Policy check
- **WHEN** the panel's response headers are inspected
- **THEN** the policy contains neither the eval keyword nor CDN hosts

## ADDED Requirements

### Requirement: Bounded Request Intake
The system SHALL bound the size and duration of every inbound request: it SHALL cap the
request headers and body size, and SHALL apply a read timeout. A request that exceeds a size
bound SHALL receive `413 Payload Too Large`; a request that stops sending before completion
SHALL receive `408 Request Timeout`; in both cases the connection is closed.

#### Scenario: Oversized body is rejected
- **WHEN** a client sends a body larger than the configured maximum
- **THEN** the system responds `413 Payload Too Large` and closes the connection

#### Scenario: Slow request times out
- **WHEN** a client opens a connection and sends the headers but stalls before the body is complete
- **THEN** the system responds `408 Request Timeout` and closes the connection

#### Scenario: Normal request is unaffected
- **WHEN** a client sends a well-formed request within the bounds
- **THEN** the system processes it normally

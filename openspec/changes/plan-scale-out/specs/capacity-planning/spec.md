## Purpose

Establishes a measured and communicated capacity ceiling per deployment, so that growth is planned from evidence and saturation produces predictable, graceful behavior instead of sudden failure.

## ADDED Requirements

### Requirement: Measured Capacity Ceiling
The system SHALL maintain a repeatable load-test procedure and SHALL document, per reference deployment, the measured maximum number of hosted sites, sustained requests per second, storage and connection limits at acceptable latency. The results SHALL be versioned and SHALL be refreshed before releases that materially affect serving performance.

#### Scenario: Capacity report exists
- **WHEN** an operator plans a deployment size
- **THEN** a current report states the measured limits for the reference hardware

#### Scenario: Report is refreshed after a material change
- **WHEN** a release changes request handling or rendering performance
- **THEN** the capacity report is re-run and updated before release

### Requirement: Saturation Signals and Alerts
The system SHALL expose saturation indicators — including CPU and memory pressure, disk usage, generation queue depth, request latency and error rate — and SHALL raise alerts before the documented ceiling is reached. Dashboards or alert rules SHALL be versioned with the deployment.

#### Scenario: Approaching a limit raises an alert
- **WHEN** usage approaches the documented ceiling for a resource
- **THEN** an alert is raised before the resource is exhausted

#### Scenario: Queue depth is observable
- **WHEN** generation work accumulates
- **THEN** the queue depth and wait time are visible in the metrics

### Requirement: Graceful Degradation
When a resource ceiling is reached, the system SHALL degrade predictably by rejecting new expensive operations with explicit responses while continuing to serve already-published static sites, and SHALL recover automatically when pressure subsides.

#### Scenario: New work is shed under pressure
- **WHEN** the system reaches its configured limit for expensive operations
- **THEN** new generation requests receive an explicit overload response

#### Scenario: Published sites keep serving
- **WHEN** expensive operations are being shed
- **THEN** already-published static sites continue to be served

#### Scenario: Recovery is automatic
- **WHEN** resource pressure falls below the threshold
- **THEN** the system resumes accepting work without a restart

### Requirement: Documented Operational Limits
The platform SHALL publish the operational limits that plan offerings rely on — sites per node, bandwidth, storage and generation throughput — and SHALL keep plan entitlements within the documented capacity.

#### Scenario: Plan limits fit capacity
- **WHEN** a plan is offered
- **THEN** its limits are consistent with the documented capacity for the reference deployment

#### Scenario: Limits are visible to operators
- **WHEN** an operator provisions a deployment
- **THEN** the documented limits and their assumptions are available

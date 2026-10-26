## ADDED Requirements

### Requirement: Latency and Per-Domain Metrics
The metrics exposed by the edge host SHALL include latency percentiles (at minimum p50, p95 and
p99 over a rolling window) and request counters grouped by matched host and response status,
in addition to the totals already specified. Cardinality SHALL be bounded: requests to unknown
hosts SHALL be grouped into a single bucket, and no host value SHALL be recorded if it contains
characters outside the supported domain alphabet.

#### Scenario: Latency percentiles reflect observed traffic
- **WHEN** requests with a range of durations have been served
- **THEN** the exposed p50, p95 and p99 values fall within the range of observed durations

#### Scenario: Counters are grouped by host and status
- **WHEN** two sites receive requests with different statuses
- **THEN** the metrics report separate counters per host and status

#### Scenario: Unknown hosts do not explode cardinality
- **WHEN** many requests arrive with unregistered host names
- **THEN** their metrics are aggregated into a single unknown-host bucket

#### Scenario: Metrics remain bounded over time
- **WHEN** the service has been running for a long period
- **THEN** the number of metric series stays bounded and does not grow with the request count

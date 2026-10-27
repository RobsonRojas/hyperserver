# observability Specification

## Purpose
Torna a operação observável: cada request servido é registrado em log estruturado e o estado do serviço (saúde e métricas básicas) é exposto para monitoramento e alerta.
## Requirements
### Requirement: Structured Access Log
The edge host SHALL emit one structured (JSON) access-log record per served request, containing at minimum: timestamp, HTTP method, request path, response status, response bytes, duration in milliseconds and the matched `Host` value. Records for requests to unknown hosts and for rejected requests (413/408/401) SHALL also be emitted. The log SHALL be written to a configurable file path and SHALL NOT contain credentials, session tokens or reset tokens.

#### Scenario: Successful request is logged
- **WHEN** a request is served with status 200
- **THEN** a JSON record with the request's method, path, status, bytes, latency and host is appended to the access log

#### Scenario: Rejected request is logged
- **WHEN** a request is rejected with 413 Payload Too Large
- **THEN** a JSON record with status 413 is appended to the access log

#### Scenario: Secrets never appear in the log
- **WHEN** an authenticated request carrying a bearer token is served
- **THEN** the access-log record does not contain the token value

### Requirement: Health Check Endpoint
The edge host SHALL expose a health-check endpoint that answers `200 OK` while the service is accepting requests, without requiring authentication and without exposing internal data.

#### Scenario: Healthy service responds
- **WHEN** a health-check request arrives at the health endpoint on the internal port
- **THEN** the system responds `200 OK`

#### Scenario: Health endpoint exposes no internals
- **WHEN** the health-check response is inspected
- **THEN** it contains no configuration, credentials, paths or database content

### Requirement: Basic Service Metrics
The edge host SHALL maintain and expose, at a configurable interval, basic service metrics including at minimum: uptime, total requests, request counts by response class, and worker liveness. Metrics SHALL be available in a machine-readable format for collection.

#### Scenario: Metrics reflect activity
- **WHEN** requests have been served and the metrics are collected
- **THEN** total request counts and per-class counts reflect the requests observed in the access log

#### Scenario: Worker liveness is visible
- **WHEN** a worker process has crashed and been respawned by the supervisor
- **THEN** the metrics report the respawn event or the reduced cumulative liveness counter, so monitoring can detect repeated crashes


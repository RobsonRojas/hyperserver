## Purpose

Moves site generation and re-rendering out of the HTTP request path into a durable job queue with observable states, so that slow engine work never blocks a worker or the queue of unrelated requests.

## ADDED Requirements

### Requirement: Asynchronous Generation Requests
The system SHALL accept a site generation or re-render request by enqueuing a job and returning an identifier and current state immediately. The system SHALL NOT execute the site engine synchronously inside the HTTP request that requested the generation.

#### Scenario: Creation returns before rendering finishes
- **WHEN** a user requests a new site or a re-render
- **THEN** the response returns a job identifier and state without waiting for the engine to finish

#### Scenario: Unrelated requests are not blocked
- **WHEN** a long generation is running for one site
- **THEN** requests for other sites and for the panel continue to be served normally

### Requirement: Job States and Status Reporting
The system SHALL track each job through the states `queued`, `running`, `succeeded`, `failed` and `canceled`, and SHALL expose an authenticated status endpoint returning the job state, timestamps, the site it affects, the resulting release when successful and a safe error summary when failed. The status endpoint SHALL only be accessible to the owner of the site or an administrator.

#### Scenario: Job progresses through states
- **WHEN** a queued job starts and completes successfully
- **THEN** its status transitions from `queued` to `running` to `succeeded`

#### Scenario: Failed job reports a safe error
- **WHEN** the engine fails while processing a job
- **THEN** the job becomes `failed` with an error summary that exposes no secrets or file contents

#### Scenario: Non-owner cannot read job status
- **WHEN** a user requests the status of a job for a site they do not own
- **THEN** the system responds `403 Forbidden`

### Requirement: Idempotency and Ordering
The system SHALL ensure that only one generation runs per site at a time and SHALL coalesce repeated requests for the same site and content version into a single effective job. A newer request for the same site SHALL supersede a queued older one. A job SHALL publish its output atomically only after it succeeds, and a failed or superseded job SHALL leave the previously served release untouched.

#### Scenario: Duplicate requests coalesce
- **WHEN** the same generation is requested repeatedly while a job is queued or running
- **THEN** the site is rendered at most once for that content version

#### Scenario: Newer request supersedes queued work
- **WHEN** a site has a queued job and a newer change is requested
- **THEN** the newer job runs and the stale queued job is not executed

#### Scenario: Failure keeps the previous release
- **WHEN** a generation job fails after a previous release exists
- **THEN** visitors continue to receive the previous release

### Requirement: Bounded Retry and Backpressure
The system SHALL retry a failed job a bounded number of times with backoff, SHALL limit concurrent generation work, and SHALL reject or defer new jobs with an explicit response when the queue is full. Retries SHALL NOT duplicate a successful publication.

#### Scenario: Transient failure is retried
- **WHEN** a generation fails for a transient reason and retries remain
- **THEN** the job is retried and can still succeed

#### Scenario: Retry budget is bounded
- **WHEN** a generation keeps failing beyond the retry budget
- **THEN** the job ends as `failed` and is not retried indefinitely

#### Scenario: Full queue applies backpressure
- **WHEN** the queue has reached its configured capacity
- **THEN** new generation requests receive an explicit overload response instead of unbounded growth

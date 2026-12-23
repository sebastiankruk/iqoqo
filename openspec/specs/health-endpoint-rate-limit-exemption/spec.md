# health-endpoint-rate-limit-exemption Specification

## Purpose

Exempt `GET /api/health` from Flask-Limiter request limits so container and orchestrator liveness probes never receive HTTP 429.

## Requirements

### Requirement: Health endpoint is never rate limited
`GET /api/health` SHALL NOT be subject to Flask-Limiter limits, so container and orchestrator healthchecks do not receive HTTP 429.

#### Scenario: Frequent probes

- **WHEN** the health endpoint is requested more times in an hour than the default per-IP limit from 127.0.0.1
- **THEN** every response is HTTP 200 while the API is healthy

#### Scenario: Other endpoints stay limited

- **WHEN** a non-exempt endpoint exceeds its limit
- **THEN** it still returns HTTP 429

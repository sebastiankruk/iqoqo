# health-endpoint-rate-limit-exemption Specification

## Purpose

Exempt `GET /api/health` from Flask-Limiter request limits so container and orchestrator liveness probes never receive HTTP 429.

## Requirements

### Requirement: Health endpoint is never rate limited

Plain `GET /api/health` liveness probes SHALL NOT be subject to Flask-Limiter limits so container and orchestrator healthchecks never receive HTTP 429, while `GET /api/health?check_drift=1` (and truthy aliases `true`, `yes`) SHALL remain rate-limited and resolve `DEPLOY_TOKEN` from `current_app.config` with fallback to `os.environ`, rejecting non-string or non-UTF-8-encodable tokens with HTTP 401 rather than HTTP 500.

#### Scenario: Frequent probes

- **WHEN** plain `GET /api/health` is requested more times in an hour than the default per-IP limit from 127.0.0.1
- **THEN** every response is HTTP 200 with exact keys `{status, service, version, api_version}` while the API is healthy

#### Scenario: Valid configured deploy token succeeds and non-ASCII token returns 401

- **WHEN** `DEPLOY_TOKEN` is supplied via Flask app config (including `config_override`) or environment
- **THEN** matching `X-Deploy-Token` reaches drift evaluation (HTTP 200 when no drift), while non-ASCII, non-matching, or unencodable tokens return HTTP 401 without HTTP 500

#### Scenario: Other endpoints stay limited

- **WHEN** `?check_drift=1` (or `true`/`yes`) or another non-exempt endpoint exceeds its limit
- **THEN** it still returns HTTP 429 while plain `GET /api/health` continues returning HTTP 200

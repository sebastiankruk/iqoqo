# celery-worker-app-context Specification

## Purpose

Deadlock-free lazy Flask application bootstrap and soft-time-limit observability for Celery `ContextTask` workers.

## Requirements

### Requirement: Worker app bootstrap is deadlock-free
The Celery `ContextTask` SHALL obtain or create the Flask application without blocking on its own lock, including when `create_app()` calls `init_celery()` while `get_app()` holds the application lock.

#### Scenario: First task in fresh worker process

- **WHEN** a worker process has no Flask app and no app context and a task is executed
- **THEN** the app is created and the task runs to completion well within the soft time limit

#### Scenario: Concurrent first tasks

- **WHEN** two threads call `ContextTask.get_app()` simultaneously on a fresh process
- **THEN** exactly one Flask app is created and both calls return it

### Requirement: Hung tasks are observable
A task that hits the soft time limit SHALL be reported as a failure in telemetry with its stack trace.

#### Scenario: Soft limit exceeded

- **WHEN** a task exceeds `task_soft_time_limit`
- **THEN** its span has status ERROR and an exception event containing the stack trace

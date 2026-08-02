# Testing Strategy

> **Purpose:** Testing philosophy — what must be tested, and with what kind of data.
> **Audience:** Anyone writing tests.
> **Read when:** Before writing any `tests/test_*.py` file.
> **Depends on:** [repository_structure.md](repository_structure.md) (`tests/` layout), [module_specifications.md](module_specifications.md)
> **Depended on by:** [workflow.md](workflow.md)

## Table of Contents
- [Testing Principles](#testing-principles)
- [Test File Layout](#test-file-layout)

---

## Testing Principles

- Every public function in `src/` has at least one unit test
- Tests use small synthetic fixtures, never real downloaded data
- `pytest tests/test_<module>.py` must pass before wiring a function into a notebook

## Test File Layout

One test file per `src/` module — see the `tests/` tree in [repository_structure.md](repository_structure.md) for the exact file list. Not repeated here to avoid the two trees drifting out of sync.

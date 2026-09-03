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
- **Where the order of calls is itself a contract, assert the order.** "Every public function has a unit test" says nothing about the sequence they are called in, and `acquisition.run_batch_loop`'s partials → manifest → delete ordering is exactly such a contract ([architecture_decisions.md](architecture_decisions.md) ADR-36). `tests/test_acquisition.py` covers it with recording stubs that append an operation name to a shared list, plus crash injection at each step asserting the on-disk state a resumed run would find

## Test File Layout

One test file per `src/` module — see the `tests/` tree in [repository_structure.md](repository_structure.md) for the exact file list. Not repeated here to avoid the two trees drifting out of sync.

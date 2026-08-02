# Workflow

> **Purpose:** The standard task-execution sequence — the top-level process to follow for any piece of work.
> **Audience:** Anyone doing any task, human or AI agent.
> **Read when:** At the start of any task.
> **Depends on:** [coding_standards.md](coding_standards.md), [testing_strategy.md](testing_strategy.md), [architecture_decisions.md](architecture_decisions.md), [engineering_principles.md](engineering_principles.md)
> **Depended on by:** [implementation_roadmap.md](implementation_roadmap.md)

## Table of Contents
- [Standard Workflow](#standard-workflow)

---

## Standard Workflow

Every task follows this sequence.

```
1. PLAN
   - State the task in one sentence
   - Identify the src/ module and notebook it touches (see architecture.md)
   - Check config/ before hardcoding any value (see coding_standards.md's
     magic-number policy if it looks like it shouldn't be in config)
   - If the task changes architecture, update architecture_decisions.md first

2. IMPLEMENT
   - Write the src/ function with type hints and docstring (coding_standards.md)
   - Write the unit test in tests/ before wiring into the notebook (testing_strategy.md)
   - Wire into notebook cell with one-line comment (engineering_principles.md)

3. TEST
   - pytest tests/test_<module>.py — must pass
   - Run the notebook top-to-bottom
   - Check the Definition of Done for this phase (implementation_roadmap.md)

4. REVIEW
   - Type hint present? Docstring present? Error handling present?
   - pathlib used? No magic numbers (or a documented exemption — coding_standards.md)?
   - Intermediate output saved as .parquet, written atomically (architecture_decisions.md ADR-11)?

5. DOCUMENT
   - New function: docstring is sufficient
   - New ADR: add to architecture_decisions.md
   - Phase complete: check all Definition of Done items in implementation_roadmap.md
```

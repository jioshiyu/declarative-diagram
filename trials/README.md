# User trial kit

This is a **usability trial**, not a feature demo. The goal is to find where a
new user gets stuck, not to prove the engine works.

## What you need

- 3–5 participants who have **not** used `declarative-diagram` before.
- 30–45 minutes per participant.
- A computer with Python 3.10+, Node.js 22+, and network access.

The participant packet is self-contained: it does not require a source
checkout, and a PyPI install does not include the `examples/` directory.

## Facilitator rules

1. Do **not** explain the IR before the participant starts.
2. For the first 20 minutes, only answer:
   - "Where is the documentation?"
   - "What is the task?"
   Do not give YAML, commands, or fixes.
3. Ask the participant to think aloud.
4. Record the exact command and the exact error text when something fails.
5. Do not send the private answer key.
6. If an AI assistant is used, record that fact. Do not mix AI-assisted and
   unassisted results in the primary conclusion.

## Sample design

For the first round, use 3 participants:

- at least 2 **without** an AI assistant, only the docs and the tool;
- if a third uses AI, record it separately; do not count it as evidence that a
  human can learn the IR;
- if only 2 participants are available, make both unassisted.

macOS is not yet verified in CI. A macOS participant is useful, but mark the
report as "macOS unverified" and include `ddiag doctor --json`; do not treat a
macOS environment failure as an IR-modeling failure.

## Install is a first-class observation

`elkjs` is not bundled in the Python wheel. The participant must install it and
set `DDIAG_ELK_HOME` (or `DDIAG_ELKJS`). This is the highest-friction step.

Record install separately:

- time to a passing `ddiag doctor`;
- first command and first error;
- whether the `next:` lines in `doctor` were enough;
- whether the participant needed the organizer.

If 2 of 3 participants fail at install, the next action is **packaging and
onboarding**, not IR features. Do not misread install failure as a modeling
problem.

## Tasks

1. [Task 1: install and render](task-1-install.md) — self-contained YAML
2. [Task 2: flowchart](task-2-flow.md)
3. [Task 3: ER diagram](task-3-er.md)
4. [Report form](report.md)

To send a participant a single file, use
[participant-packet.md](participant-packet.md). Do not send the private answer
key.

## Success is not "no errors"

A useful trial can fail. The valuable output is:

- where the participant looked first;
- which document they opened;
- the first command they tried;
- the first error code;
- whether they recovered without help;
- whether they would use it again.

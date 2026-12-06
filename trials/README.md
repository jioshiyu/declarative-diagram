# User trial kit

This is a **usability trial**, not a feature demo. The goal is to find where a
new user gets stuck, not to prove the engine works.

## What you need

- 3–5 participants who have **not** used `declarative-diagram` before.
- 30–45 minutes per participant.
- A computer with Python 3.10+, Node.js 22+, and network access.
- The public repository: https://github.com/jioshiyu/declarative-diagram

## Facilitator rules

1. Do **not** explain the IR before the participant starts.
2. For the first 20 minutes, only answer:
   - "Where is the documentation?"
   - "What is the task?"
   Do not give YAML, commands, or fixes.
3. Ask the participant to think aloud.
4. Record the exact command and the exact error text when something fails.
5. Do not let the participant copy `examples/acceptance/`; those are answers to
   different tasks.
6. An AI assistant is allowed only if you record that it was used. The trial is
   about the human + docs + tool, not about hiding assistance.

## Tasks

1. [Task 1: install and render](task-1-install.md)
2. [Task 2: flowchart](task-2-flow.md)
3. [Task 3: ER diagram](task-3-er.md)
4. [Report form](report.md)

To send a participant a single file, use [participant-packet.md](participant-packet.md).
Do not send the answer key from the private workbench.

## Success is not "no errors"

A useful trial can fail. The valuable output is:

- where the participant looked first;
- which document they opened;
- the first command they tried;
- the first error code;
- whether they recovered without help;
- whether they would use it again.

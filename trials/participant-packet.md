# Declarative-diagram trial

This is a usability trial, not an exam. We are testing the documentation and
the tool, not you. Please think aloud and do not worry about finishing.

Time: about 30–45 minutes.

## Setup

Install the Python package from PyPI:

```bash
python -m pip install declarative-diagram
```

The package needs Node.js 22+ and `elkjs`. If `ddiag doctor` says elkjs is
missing, follow the `next:` lines it prints. On Windows PowerShell:

```powershell
mkdir "$HOME\ddiag-elk"
cd "$HOME\ddiag-elk"
npm init -y
npm install elkjs@0.12.2
$env:DDIAG_ELK_HOME = "$PWD"
```

Then run:

```bash
ddiag doctor
```

Stop here and write down the exact output if `doctor` does not pass.

## Task 1: install and render

1. Install the package from PyPI.
2. Make `ddiag doctor` pass.
3. Create `first-flow.yaml` with exactly this content:

```yaml
schema: diagram/v1
kind: flowchart
title: First diagram
direction: TB
nodes:
  - {id: start, kind: start, label: Start}
  - {id: process, kind: process, label: Process}
  - {id: end, kind: end, label: End}
edges:
  - {id: e1, from: {node: start}, to: {node: process}}
  - {id: e2, from: {node: process}, to: {node: end}}
```

4. Run:

```bash
ddiag check first-flow.yaml
ddiag render first-flow.yaml --out first-flow.svg
```

5. Open the SVG and confirm it contains a start, one process and an end.

This task is self-contained. A PyPI install does **not** include the `examples/`
directory, so do not try to render `examples/...`.

## Task 2: flowchart

Turn this process into a `diagram/v1` flowchart:

> A customer submits a refund request. Support first checks whether the order is
> within 30 days. If it is not, the request is rejected and the customer is
> notified. If it is within 30 days, support checks whether the item is
> resalable. If it is not resalable, the request is rejected and the customer
> is notified. If it is resalable, support issues the refund, notifies the
> customer, and the case ends.

Requirements:

- one start and one end;
- two decisions, with distinct labels on their branches;
- a rejection path that reaches the same end;
- `ddiag check` must pass;
- `ddiag render` must produce an SVG.

Save as `refund-flow.yaml`.

## Task 3: ER diagram

Turn this schema into a `diagram/v1` ER diagram using Crow's Foot notation:

- `author`: id (key), name, email
- `submission`: id (key), title, status, author_id
- `reviewer`: id (key), name, affiliation
- `review`: id (key), submission_id, reviewer_id, score, comments

Relationships:

- one author has many submissions;
- one submission has many reviews;
- one reviewer writes many reviews.

Requirements:

- four entities;
- primary keys marked;
- all three relationships shown with cardinality;
- `ddiag check` must pass;
- `ddiag render` must produce an SVG.

Save as `conference-er.yaml`.

## What to send back

- `refund-flow.yaml` and `conference-er.yaml`
- the two SVGs (or screenshots)
- the exact `ddiag doctor` output
- the first error text you saw, if any
- the report below

## Report

- Participant ID:
- Date / OS / Python / Node:
- Used an AI assistant? yes/no; which:
- Prior diagram tools:

### Install

- Install command:
- Time to a passing `ddiag doctor`:
- First error:
- How you fixed it:
- `doctor` output:

### Flowchart

- Time:
- `check` passed? `render` passed?
- First error:
- Where you hesitated:
- Commands used:

### ER

- Time:
- `check` passed? `render` passed?
- First error:
- Where you hesitated:

### Overall

- Most confusing concept:
- Best part:
- Would use again? 1–5:
- Would recommend? 1–5:
- One sentence for the README:

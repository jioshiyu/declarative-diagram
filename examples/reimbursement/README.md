# Reimbursement process

A business-shaped example: three subflows referenced by `source:`, two
decision points with `yes/no` labels, long CJK labels, and a Crow's Foot ER
model for the same process.

## Files

| File | Content |
| --- | --- |
| `flow.yaml` | Top-level process; references the three subflows |
| `apply.yaml` | Form entry and document validation |
| `approve.yaml` | Manager / policy / amount / finance approval |
| `pay.yaml` | Cashier payment and archive |
| `er.yaml` | `employee`, `claim`, `claim_item`, `approval` in Crow's Foot |

## Run

```bash
ddiag check examples/reimbursement/flow.yaml
ddiag render examples/reimbursement/flow.yaml --out reimbursement.svg

# Inline all subflows: 15 nodes / 17 edges
ddiag check examples/reimbursement/flow.yaml --expand

ddiag check examples/reimbursement/er.yaml
ddiag render examples/reimbursement/er.yaml --out reimbursement-er.svg

# Check and render the whole directory
ddiag batch examples/reimbursement --render --out-dir out/reimbursement
```

## What it exercises

- External `source:` subflows, resolved relative to the declaring file.
- Subflow multi-exit interfaces (`ok` / `reject`).
- Decision branches with explicit labels.
- Long CJK labels and automatic wrapping.
- Explicit ports at a merge point to avoid collinear overlap.
- Crow's Foot cardinalities, primary keys and table rows.
- Top-level and `--expand` views of the same model.

## Known boundaries

- `rejected` and `end` use distinct explicit ports. Sharing one port is
  rejected by the overlap gate.
- There are no overrides in this example; add
  `<stem>.overrides.yaml` next to a file to pin nodes or add waypoints.
- A single long SVG is produced; pagination is opt-in via
  `--page-height` / `--page-width`.

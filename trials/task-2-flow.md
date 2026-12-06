# Task 2: flowchart

Timebox: 15 minutes.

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

Deliverable: `refund-flow.yaml` plus the SVG (or a screenshot).

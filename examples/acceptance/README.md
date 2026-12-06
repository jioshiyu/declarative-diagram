# Acceptance examples

These are **semantic** examples: the process/schema is adapted from public
documentation or common practice, and the `diagram/v1` model was written from
that description. No geometry was copied. They are deliberately not minimal
fixtures.

| Model | Source/inspiration | What it exercises |
| --- | --- | --- |
| `oauth-authorization-code.yaml` | [RFC 6749 §4.1](https://datatracker.ietf.org/doc/html/rfc6749#section-4.1) | two decisions, denial merge, long labels |
| `http-request.yaml` | [MDN HTTP overview](https://developer.mozilla.org/en-US/docs/Web/HTTP/Overview) | LR flow, cache-hit shortcut |
| `ci-pipeline.yaml` | [GitHub Actions docs](https://docs.github.com/en/actions) | linear stages + failure branch |
| `incident-response.yaml` | [PagerDuty response docs](https://response.pagerduty.com/) | triage decision + postmortem |
| `order-fulfillment.yaml` | [Shopify fulfillment docs](https://help.shopify.com/en/manual/fulfillment) | payment branch + merge |
| `library-loan.yaml` | common library circulation process | availability branch + waitlist |
| `django-auth.yaml` | [Django auth models](https://docs.djangoproject.com/en/stable/topics/auth/customizing/#a-full-example) | Crow's Foot many-to-many |
| `shop-orders.yaml` | common order/line-item schema | Crow's Foot chain + product link |

## Run

```bash
ddiag batch examples/acceptance --json
ddiag batch examples/acceptance --render --out-dir out/acceptance
```

All eight are expected to pass the default gates: orthogonal 100%, zero
node/edge overlaps and zero penetrations. Crossings are zero in this corpus;
that is a property of these models, not a guarantee for every input.

## Why this is still not "external user validation"

The source descriptions are external, but the IR was written by the engine
author, who already knows the format. A real external validation needs someone
else to write the first IR from a diagram, without reading the IR reference.

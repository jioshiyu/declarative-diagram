# Task 3: ER diagram

Timebox: 15 minutes.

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

Deliverable: `conference-er.yaml` plus the SVG (or a screenshot).

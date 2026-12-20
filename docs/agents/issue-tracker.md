# Issue tracker (local Markdown)

Specs and tickets live in `.scratch/` in this repository. When a skill publishes a spec or ticket, create the corresponding file and its parent directory as needed. When a skill fetches a ticket, read the referenced file or find it by number within the feature directory.

## Conventions

- Use one directory per feature at `.scratch/<feature-slug>/`.
- Write the feature spec to `.scratch/<feature-slug>/spec.md`.
- Give each implementation ticket its own file at `.scratch/<feature-slug>/issues/<NN>-<slug>.md`, starting at `01`.
- Put a `Status:` line near the top of each ticket and use the values in `triage-labels.md` for triage.
- Append comments and conversation history under `## Comments` at the bottom of the ticket.

## Wayfinder

- Store the map at `.scratch/<effort>/map.md` with `## Notes`, `## Decisions so far`, and `## Fog` sections.
- Store each child ticket in `.scratch/<effort>/issues/<NN>-<slug>.md`. Put the question in the body and record `research`, `prototype`, `grilling`, or `task` in a `Type:` line.
- Put dependencies in a `Blocked by: NN, NN` line. A ticket is unblocked when every listed ticket has `Status: resolved`.
- Pick the first open, unblocked, unclaimed ticket by number. Set `Status: claimed` and save before starting work.
- On completion, append the result under `## Answer`, set `Status: resolved`, and add a short summary and link under `## Decisions so far` in `map.md`.

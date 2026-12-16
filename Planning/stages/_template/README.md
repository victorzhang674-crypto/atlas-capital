# Stage folder template

At the start of a stage, after its gate check passes (Project.md Rule 4), the stage chat copies these files into its own folder `Planning/stages/stage-NN-<slug>/`, next to `brief.md`:

| File | Written when | Contents |
|---|---|---|
| `brief.md` | Already present | The stage brief: goal, scope, tasks, acceptance criteria, Verify commands |
| `plan.md` | Before any code | The step-by-step TDD plan expanded from the brief (written by the orchestrator, Project.md Rule 9) |
| `worklog.md` | During the stage | A dated, in-order record of what was done, what failed and how it was fixed; each entry names the role and chat, and executors' questions to the orchestrator are recorded with the answers |
| `verification.md` | Before claiming DONE | Real command output from this stage part plus evidence for each acceptance criterion (executor), then the auditor's `#### Audit` block with its verdict |
| `artifacts/` | As produced | Logs, test and coverage output, reports, screenshots and other non-code outputs of the stage; the auditor's raw output goes in `artifacts/audit/` |
| `handoffs/` | Only when a chat's context runs low | `handoff-<k>.md` in the format given in Project.md Rule 7.3. Not copied at stage start; created when the first hand-off happens |

Code and tests do **not** go here. They live in the shared `src/atlas/` and `tests/` trees, because later stages import earlier code.

Never create these files for a stage that has not started (Project.md Rule 4).

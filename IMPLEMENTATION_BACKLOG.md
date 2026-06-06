# Implementation Backlog

## Completed

1. Unify `version` as the main visible identifier for preview runs and git tags.
2. Expose base branch/version, internal service URL, service port, and container port in run metadata.
3. Persist a generated change summary as `ai-platform/change-summary` annotation on the `PipelineRun`.
4. Redesign the main UI around deployed applications plus role-based actions.
5. Replace most static selects with searchable datalist-based inputs.
6. Truncate long run descriptions in the recent runs cards while keeping the full prompt in technical details.
7. Remove the visible additional-prompt field from the user forms.
8. Add CORS guidance to the default microservice prompt set.
9. Align stable promotion ingress creation with `ingressClassName: nginx`.
10. Increase deploy rollout timeout to reduce false negatives on slow rollouts.

## Remaining

1. Apply the updated manifests and configmaps to the running cluster.
2. Run an end-to-end validation with one web app and one microservice flow.
3. Update `README.md` to document the new UX, version model, summary annotations, and cleanup flow.
4. Clean the demo environment:
   - `PipelineRun` and `TaskRun` history
   - generated applications in Kubernetes
   - demo repositories in Gitea
5. Re-check that all manifests required to recreate the environment remain in this directory.

## Notes

1. Stable app creation still keeps stable Kubernetes resource names clean while preview/promote flows use the unified `version` identifier.
2. The summary annotation is generated from interpreter output markers and stored on the `PipelineRun`, so the UI does not depend on old pod logs.

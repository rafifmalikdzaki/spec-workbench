# Architecture

## architecture-shared-review

Use one Python engine for Git history and impact. Researchers edit registered
sources with a preview in the local workbench. A content hash protects each
save, and applying an agent proposal rechecks the reviewed input digest.
Git stages and commits stay under the developer's control.

Show the resolved dependency inventory beside its declared source, and call
out material dependency changes in impact review. Keep the observed execution
environment in each experiment record.

The GitHub App reports the affected owners and accepts native reviews that
cite the current impact digest. The workbench and terminal read the same
deterministic report. Evidence and trace payloads have independent storage
lifecycles.

Verify the browser's report against the CLI, including a dependency-only
change. Check that stale source writes and stale proposals are refused.

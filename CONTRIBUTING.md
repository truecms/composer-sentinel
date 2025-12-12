# Contributing

## Branching Strategy

This project maintains two active major versions: `1.x` and `2.x`.

### Primary Branches

*   **`1.x`**: The source of truth for version 1 development. All v1 feature requests and bug fixes must be submitted via Pull Request to this branch.
*   **`2.x`**: The source of truth for version 2 development. This branch is **standalone**. All v2 feature requests and bug fixes must be submitted via Pull Request to this branch.

### The Role of `main`

*   **`main`**: Mirror of `1.x`.
    *   **Do not submit PRs directly to `main`.**
    *   Changes made to `1.x` are periodically merged into `main`.

### Workflow for Contributors

1.  **Identify target version**:
    *   Is this for v1? Target `1.x`.
    *   Is this for v2? Target `2.x`.
    *   Is this for both? Submit separate PRs to `1.x` and `2.x`.
2.  **Create Feature Branch**: Create a branch off the target branch (e.g., `feature/my-fix` from `1.x`).
3.  **Submit Pull Request**: Open a PR against the target branch (`1.x` or `2.x`).

### Release Process

1.  Releases are tagged on the respective branch (`1.x` or `2.x`).
2.  For v1 releases, `1.x` is merged into `main` to keep `main` current.

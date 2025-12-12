# Unit Testing Principles

This directory contains unit tests for Composer Sentinel's Python components.

## Testing Philosophy

1.  **Isolation**: Unit tests should verify logic in isolation. Do not make real network requests or shell out to git if possible.
2.  **Mocking**: Use mocks for external dependencies (e.g., GitHub API). We have reusable mocks available.
3.  **Reproducibility**: If fixing a bug, first create a test case that reproduces it (fails before fix), then apply the fix (passes after fix).

## Mocks

We provide reusable mocks to simulate external interactions.

### `MockGitHubAPI`

Located in `mocks.py`. Use this to simulate GitHub API responses for PR discovery and status checks.

**Example Usage:**

```python
from .mocks import MockGitHubAPI

def test_my_feature():
    # Setup mock data
    mock_pulls = [{"number": 1, "head": {"ref": "feature/a"}}]
    api = MockGitHubAPI(pulls=mock_pulls)

    # Inject mock into function under test
    result = my_function(api)

    assert result == ...
```

## Good vs Bad Examples

When writing tests, cover both "happy paths" (Good Examples) and "edge cases/failure modes" (Bad Examples).

-   **Good Example**: Valid input triggers expected success output.
-   **Bad Example**: Invalid input/state triggers graceful handling (returning None, raising specific error), not crashing or unexpected behavior.

See `test_automerge_logic.py` for comprehensive examples of testing branch logic selection.

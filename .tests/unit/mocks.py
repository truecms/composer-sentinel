from typing import Any, Dict, List, Optional

class MockGitHubAPI:
    def __init__(self, pulls: List[Dict[str, Any]]):
        self._pulls = pulls
        self._requests = []

    def list_open_pulls(self, head: Optional[str] = None, per_page: int = 100, max_pages: int = 5) -> List[Dict[str, Any]]:
        self._requests.append({"method": "list_open_pulls", "head": head})
        if head:
            # Filter simulated pulls by head ref
            return [p for p in self._pulls if self._get_head_ref(p) == head]
        return self._pulls

    def _get_head_ref(self, pull: Dict[str, Any]) -> str:
        # Helper to extract "owner:branch" or just "branch" depending on how robust we want to be
        # The actual code constructs head_ref as "owner:branch".
        # For simplicity in mocks, we can assume the mock data structure matches what's needed.
        head = pull.get("head", {})
        repo = head.get("repo", {})
        owner = repo.get("owner", {}).get("login") or "unknown"
        ref = head.get("ref", "")
        if repo.get("full_name"):
             # If full_name is present, try to extract owner from it if not explicit
             owner = repo.get("full_name").split("/")[0]

        return f"{owner}:{ref}"

    def get_requests(self) -> List[Dict[str, Any]]:
        return self._requests

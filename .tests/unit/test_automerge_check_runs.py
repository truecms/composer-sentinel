"""Check evaluation in src/automerge.sh uses paginated commit check-runs."""

import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[2]


def _load_automerge_namespace() -> Dict[str, Any]:
    script = (ROOT / "src" / "automerge.sh").read_text(encoding="utf-8")
    start = script.index("<<'PY'\n") + len("<<'PY'\n")
    end = script.index("\ndef ensure_conflict_issue(")
    namespace: Dict[str, Any] = {"__name__": "automerge_under_test"}
    os.environ.setdefault("COMPOSER_SENTINEL_ROOT", str(ROOT))
    exec(compile(script[start:end], "automerge.sh", "exec"), namespace)
    return namespace


NS = _load_automerge_namespace()


class PagedAPI(NS["GitHubAPI"]):
    def __init__(self, runs: List[Dict[str, Any]]):
        super().__init__("org/repo", "dummy")
        self._runs = runs
        self.calls: List[Tuple[str, Dict[str, Any]]] = []

    def _request(self, method, path, *, params=None, data=None, accept=None):
        self.calls.append((path, dict(params or {})))
        if path.endswith("/status"):
            return 200, {"statuses": [{"context": "legacy/ci", "state": "success"}]}
        assert path == "/commits/abc123/check-runs"
        per_page = params["per_page"]
        page = params["page"]
        chunk = self._runs[(page - 1) * per_page : page * per_page]
        return 200, {"total_count": len(self._runs), "check_runs": chunk}


def test_list_check_runs_follows_pagination_without_per_suite_requests():
    runs = [{"name": f"job-{i}", "conclusion": "success"} for i in range(150)]
    api = PagedAPI(runs)

    result = api.list_check_runs("abc123")

    assert len(result) == 150
    assert [c[0] for c in api.calls] == ["/commits/abc123/check-runs"] * 2
    assert api.calls[0][1]["filter"] == "latest"


def test_evaluate_required_checks_finds_check_on_second_page():
    runs = [{"name": f"job-{i}", "conclusion": "success"} for i in range(100)]
    runs.append({"name": "ci/test", "conclusion": "failure"})
    api = PagedAPI(runs)

    ok, summaries, details = NS["evaluate_required_checks"](
        api, "abc123", ["job-5", "ci/test", "legacy/ci"]
    )

    assert ok is False
    by_name = {d["name"]: d for d in details}
    assert by_name["job-5"]["state"] == "success"
    assert by_name["ci/test"]["state"] == "failure"
    assert by_name["legacy/ci"]["source"] == "status"

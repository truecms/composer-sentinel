from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


Section = str
Target = Dict[str, str]


def build_audit_args(*, include_dev: bool, locked: bool = False) -> List[str]:
    args: List[str] = []
    if not include_dev:
        args.append("--no-dev")
    if locked:
        args.append("--locked")
    return args


def build_revdep_graph_from_lock(
    lock_data: Dict[str, Any]
) -> Tuple[Dict[str, Set[str]], Dict[str, Section]]:
    graph: Dict[str, Set[str]] = {}
    package_sections: Dict[str, Section] = {}

    all_packages: List[Dict[str, Any]] = []
    for section_name, section_value in (
        ("require", lock_data.get("packages")),
        ("require-dev", lock_data.get("packages-dev")),
    ):
        if not isinstance(section_value, list):
            continue
        for pkg in section_value:
            if not isinstance(pkg, dict):
                continue
            name = _normalize_package(pkg.get("name"))
            if not name:
                continue
            package_sections[name] = section_name
            all_packages.append(pkg)

    present = {name for name in package_sections.keys()}

    for pkg in all_packages:
        parent = _normalize_package(pkg.get("name"))
        if not parent:
            continue
        for dep_name_raw in (pkg.get("require") or {}).keys():
            dep = _normalize_package(dep_name_raw)
            if dep and dep in present:
                graph.setdefault(dep, set()).add(parent)

    return graph, package_sections


def build_revdep_graph(
    composer_lock_path: Path,
) -> Tuple[Dict[str, Set[str]], Dict[str, Section]]:
    if not composer_lock_path.exists():
        return {}, {}
    try:
        lock_data = json.loads(composer_lock_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}, {}
    return build_revdep_graph_from_lock(lock_data)


def resolve_remediation_targets(
    advisory_package: str,
    *,
    roots_req: Set[str],
    roots_dev: Set[str],
    revdep: Dict[str, Set[str]],
    package_sections: Dict[str, Section],
    include_dev: bool,
) -> List[Target]:
    package = _normalize_package(advisory_package)
    if not package:
        return []

    targets: List[Target] = []

    if package in roots_req:
        targets.append(_target(package, package, "require", "root-direct"))
    if include_dev and package in roots_dev:
        targets.append(_target(package, package, "require-dev", "root-direct"))
    if targets:
        return _sort_targets(targets)

    # Preserve the Drupal meta-package heuristic while retaining section metadata.
    if package == "drupal/core":
        if "drupal/core-recommended" in roots_req:
            targets.append(
                _target(package, "drupal/core-recommended", "require", "drupal-heuristic")
            )
        if include_dev and "drupal/core-recommended" in roots_dev:
            targets.append(
                _target(package, "drupal/core-recommended", "require-dev", "drupal-heuristic")
            )
        if targets:
            return _sort_targets(targets)

    allowed_roots = set(roots_req)
    if include_dev:
        allowed_roots.update(roots_dev)

    nearest = _find_nearest_root_parents(package, revdep, allowed_roots)
    for root_name, _distance in nearest:
        section = _section_for_root(root_name, roots_req, roots_dev, package_sections)
        if not section:
            continue
        if section == "require-dev" and not include_dev:
            continue
        targets.append(_target(package, root_name, section, "nearest-root-parent"))

    return _sort_targets(targets)


def build_require_command(package: str, version: str, section: Section) -> List[str]:
    cmd = ["composer", "require"]
    if section == "require-dev":
        cmd.append("--dev")
    cmd.extend(
        [
            f"{package}:{version}",
            "--update-with-all-dependencies",
            "--no-install",
            "--no-interaction",
            "--no-progress",
            "--no-scripts",
            "--no-plugins",
        ]
    )
    return cmd


def _normalize_package(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    package = value.strip().lower()
    if (
        not package
        or "/" not in package
        or package == "php"
        or package.startswith("ext-")
        or package.startswith("lib-")
    ):
        return ""
    return package


def _target(
    advisory_package: str, target_package: str, section: Section, reason: str
) -> Target:
    return {
        "advisory_package": advisory_package,
        "target_package": target_package,
        "section": section,
        "reason": reason,
    }


def _section_for_root(
    package: str,
    roots_req: Set[str],
    roots_dev: Set[str],
    package_sections: Dict[str, Section],
) -> Optional[Section]:
    if package in roots_req:
        return "require"
    if package in roots_dev:
        return "require-dev"
    return package_sections.get(package)


def _find_nearest_root_parents(
    package: str,
    revdep: Dict[str, Set[str]],
    root_set: Set[str],
) -> List[Tuple[str, int]]:
    if package in root_set:
        return [(package, 0)]

    visited: Set[str] = {package}
    frontier: List[Tuple[str, int]] = [(package, 0)]
    found: List[Tuple[str, int]] = []
    min_distance: Optional[int] = None

    while frontier:
        node, distance = frontier.pop(0)
        if min_distance is not None and distance > min_distance:
            break
        for parent in sorted(revdep.get(node) or set()):
            if parent in visited:
                continue
            visited.add(parent)
            next_distance = distance + 1
            if parent in root_set:
                found.append((parent, next_distance))
                if min_distance is None:
                    min_distance = next_distance
            else:
                frontier.append((parent, next_distance))

    return sorted(found, key=lambda item: item[0])


def _sort_targets(targets: List[Target]) -> List[Target]:
    return sorted(
        targets,
        key=lambda item: (
            item.get("target_package", ""),
            item.get("section", ""),
            item.get("reason", ""),
        ),
    )


# ---------------------------------------------------------------------------
# Version parsing and target selection
# ---------------------------------------------------------------------------

VersionKey = Tuple[int, int, int, int, int, int]

_STABILITY_RANK = {
    "dev": 0,
    "alpha": 1,
    "a": 1,
    "beta": 2,
    "b": 2,
    "rc": 3,
    "": 4,
    "stable": 4,
    "patch": 5,
    "pl": 5,
    "p": 5,
}
_STABLE_RANK = 4

_VERSION_RE = re.compile(
    r"^[vV]?(?P<nums>\d+(?:\.\d+){0,3})"
    r"(?:[-_.]?(?P<stab>stable|dev|alpha|beta|patch|rc|pl|a|b|p)[-_.]?(?P<snum>\d+)?)?$",
    re.IGNORECASE,
)
_CONSTRAINT_OP_RE = re.compile(r"^(>=|<=|!=|==|<>|>|<|=|\^|~)?(.+)$")


def parse_version(version: Any) -> Optional[VersionKey]:
    """Parse a Composer version string into a comparable key.

    Accepts an optional ``v`` prefix, one to four numeric components and an
    optional stability suffix (``-alpha1``, ``-beta``, ``-RC2``, ``-dev``,
    ``-p1``). Branch versions such as ``dev-main`` or ``1.x-dev`` return
    ``None``.
    """
    if not isinstance(version, str):
        return None
    match = _VERSION_RE.match(version.strip())
    if not match:
        return None
    nums = [int(part) for part in match.group("nums").split(".")]
    nums += [0] * (4 - len(nums))
    stability = (match.group("stab") or "").lower()
    snum = int(match.group("snum") or 0)
    return (nums[0], nums[1], nums[2], nums[3], _STABILITY_RANK[stability], snum)


def _is_stable(key: VersionKey) -> bool:
    return key[4] >= _STABLE_RANK


def _bound(nums: List[int]) -> VersionKey:
    padded = list(nums) + [0] * (4 - len(nums))
    return (padded[0], padded[1], padded[2], padded[3], _STABLE_RANK, 0)


def _lowest(nums: List[int]) -> VersionKey:
    # Lowest possible version for an upper bound (below any pre-release).
    padded = list(nums) + [0] * (4 - len(nums))
    return (padded[0], padded[1], padded[2], padded[3], 0, 0)


Predicate = Tuple[str, VersionKey]


def _parse_constraint_token(token: str) -> Optional[List[Predicate]]:
    token = re.sub(r"@\w+$", "", token.strip())
    if not token:
        return None
    if token in {"*", "x"}:
        return []
    match = _CONSTRAINT_OP_RE.match(token)
    if not match:
        return None
    op = match.group(1) or "="
    raw = match.group(2).strip()

    wildcard = re.match(r"^[vV]?(\d+(?:\.\d+){0,2})\.[*xX]$", raw)
    if wildcard and op in {"=", "=="}:
        nums = [int(part) for part in wildcard.group(1).split(".")]
        upper = nums[:-1] + [nums[-1] + 1]
        return [(">=", _lowest(nums)), ("<", _lowest(upper))]

    nums_match = re.match(r"^[vV]?(\d+(?:\.\d+){0,3})", raw)
    key = parse_version(raw)
    if key is None or not nums_match:
        return None
    nums = [int(part) for part in nums_match.group(1).split(".")]

    if op == "^":
        index = next((i for i, n in enumerate(nums) if n != 0), len(nums) - 1)
        upper = nums[: index + 1]
        upper[-1] += 1
        return [(">=", key), ("<", _lowest(upper))]
    if op == "~":
        if len(nums) == 1:
            upper = [nums[0] + 1]
        else:
            upper = nums[:-1]
            upper[-1] += 1
        return [(">=", key), ("<", _lowest(upper))]
    if op == "<>":
        op = "!="
    if op == "==":
        op = "="
    if op == "<" and key[4] == _STABLE_RANK:
        key = _lowest(nums)
    return [(op, key)]


def parse_constraint(constraint: Any) -> Optional[List[List[Predicate]]]:
    """Parse a Composer constraint into OR-groups of AND-ed predicates.

    Returns ``None`` when the constraint cannot be understood.
    """
    if not isinstance(constraint, str) or not constraint.strip():
        return None
    groups: List[List[Predicate]] = []
    for raw_group in re.split(r"\s*\|\|?\s*", constraint.strip()):
        group_text = raw_group.strip()
        if not group_text:
            return None
        hyphen = re.match(r"^(\S+)\s+-\s+(\S+)$", group_text)
        if hyphen:
            lower, upper = hyphen.group(1), hyphen.group(2)
            upper_match = re.match(r"^[vV]?(\d+(?:\.\d+){0,3})$", upper)
            upper_parts = upper_match.group(1).split(".") if upper_match else []
            if upper_parts and len(upper_parts) < 3:
                # Composer treats a partial upper bound as the whole series:
                # "1.0 - 1.5" means <1.6.0 and "1.0 - 1" means <2.0.0.
                bumped = [int(part) for part in upper_parts]
                bumped[-1] += 1
                group_text = f">={lower},<{'.'.join(str(n) for n in bumped)}"
            else:
                group_text = f">={lower},<={upper}"
        group_text = re.sub(r"(>=|<=|!=|==|<>|>|<|=|\^|~)\s+", r"\1", group_text)
        predicates: List[Predicate] = []
        for token in re.split(r"[,\s]+", group_text):
            if not token:
                continue
            parsed = _parse_constraint_token(token)
            if parsed is None:
                return None
            predicates.extend(parsed)
        groups.append(predicates)
    return groups or None


def _check(key: VersionKey, op: str, bound: VersionKey) -> bool:
    if op == ">=":
        return key >= bound
    if op == ">":
        return key > bound
    if op == "<=":
        return key <= bound
    if op == "<":
        return key < bound
    if op == "!=":
        return key != bound
    return key == bound


def constraint_matches(version: VersionKey, groups: List[List[Predicate]]) -> bool:
    return any(all(_check(version, op, bound) for op, bound in group) for group in groups)


def select_target_version(
    current_version: str,
    available_versions: List[str],
    max_bump: str,
    affected: Optional[List[str]] = None,
    patched: Optional[List[str]] = None,
) -> Optional[str]:
    """Choose the version to require when remediating an advisory.

    Candidates must be newer than ``current_version`` and stay within
    ``max_bump`` (``patch``, ``minor`` or ``major``). Pre-releases are only
    considered when the current version is itself a pre-release.

    When advisory ranges are known, the lowest candidate that falls outside
    every ``affected`` range and inside every ``patched`` range is returned
    (``None`` if no candidate fixes them). Without usable range data the
    highest permissible candidate is returned.
    """
    current = parse_version(current_version)
    if current is None:
        return None

    affected_groups = [g for g in (parse_constraint(r) for r in affected or []) if g]
    patched_groups = [g for g in (parse_constraint(r) for r in patched or []) if g]
    ranges_known = bool(affected_groups or patched_groups)

    candidates: List[Tuple[VersionKey, str]] = []
    for candidate in available_versions or []:
        key = parse_version(candidate)
        if key is None or key <= current:
            continue
        if not _is_stable(key) and _is_stable(current):
            continue
        if max_bump == "patch" and key[:2] != current[:2]:
            continue
        if max_bump == "minor" and key[0] != current[0]:
            continue
        if ranges_known:
            if any(constraint_matches(key, g) for g in affected_groups):
                continue
            if not all(constraint_matches(key, g) for g in patched_groups):
                continue
        candidates.append((key, candidate))

    if not candidates:
        return None
    candidates.sort()
    return candidates[0][1] if ranges_known else candidates[-1][1]

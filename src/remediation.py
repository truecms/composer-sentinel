from __future__ import annotations

import json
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

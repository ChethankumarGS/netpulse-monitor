"""Service dependency graph and root-cause isolation."""
from __future__ import annotations


class GraphError(ValueError):
    """The dependency config is not usable."""


def validate(services: dict[str, dict]) -> None:
    """Every `depends_on` name must exist and the graph must have no cycle."""
    for name, spec in services.items():
        for dep in spec.get("depends_on", []):
            if dep not in services:
                raise GraphError(f"{name} depends on unknown service {dep!r}")
    state: dict[str, int] = {}

    def visit(name: str, path: list[str]) -> None:
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            raise GraphError("dependency cycle: " + " -> ".join(path + [name]))
        state[name] = 1
        for dep in services[name].get("depends_on", []):
            visit(dep, path + [name])
        state[name] = 2

    for name in services:
        visit(name, [])


def isolate(services: dict[str, dict], up: dict[str, bool]) -> dict:
    """Split failing services into root causes and impacted ones.

    A failing service is a root cause when none of the services it depends on is failing.
    A failing service with a failing dependency is impacted, and `blamed_on` lists the root
    causes found by following failing dependencies. A dependency that is itself healthy
    never hides a failure.
    """
    failing = {name for name, ok in up.items() if not ok}
    roots = sorted(n for n in failing if not any(d in failing for d in services[n].get("depends_on", [])))

    def causes(name: str, seen: set[str]) -> set[str]:
        found: set[str] = set()
        for dep in services[name].get("depends_on", []):
            if dep in failing and dep not in seen:
                seen.add(dep)
                found |= {dep} if dep in roots else causes(dep, seen)
        return found

    impacted = {n: sorted(causes(n, {n})) for n in sorted(failing) if n not in roots}
    return {"root_causes": roots, "impacted": impacted}

"""Generic tree-node contract and explicit strategy registry."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
import re
from typing import Protocol

from .cpigdb import ImageQueryFilter, _parse_canonical_date, build_date_tree


class TreeStrategyError(Exception):
    """A tree strategy or its result does not meet the generic contract."""


class UnknownTreeStrategyError(TreeStrategyError):
    """The requested strategy is not registered."""


class DuplicateTreeStrategyError(TreeStrategyError):
    """A strategy ID is already registered."""


class InvalidTreeSelectorError(TreeStrategyError):
    """The selected strategy does not recognize the query selector."""


@dataclass(frozen=True)
class TreeNode:
    """A strategy-neutral node for tree navigation."""

    id: str
    label: str
    image_count: int
    query_selector: str
    children: tuple[TreeNode, ...] = ()

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id:
            raise TreeStrategyError("Tree node IDs must be non-empty strings.")
        if not isinstance(self.label, str) or not self.label:
            raise TreeStrategyError("Tree node labels must be non-empty strings.")
        if (
            isinstance(self.image_count, bool)
            or not isinstance(self.image_count, int)
            or self.image_count < 1
        ):
            raise TreeStrategyError("Tree node image counts must be positive integers.")
        if not isinstance(self.query_selector, str) or not self.query_selector:
            raise TreeStrategyError(
                "Tree node query selectors must be non-empty strings."
            )
        if not isinstance(self.children, tuple) or not all(
            isinstance(child, TreeNode) for child in self.children
        ):
            raise TreeStrategyError("Tree node children must be a tuple of tree nodes.")

    def to_dict(self):
        children = [child.to_dict() for child in self.children]
        return {
            "id": self.id,
            "label": self.label,
            "has_children": bool(children),
            "child_count": len(children),
            "image_count": self.image_count,
            "query_selector": self.query_selector,
            "children": children,
        }


class TreeStrategy(Protocol):
    """A strategy that builds generic tree nodes for a configured database."""

    strategy_id: str

    def build_tree(self, database_path) -> tuple[TreeNode, ...]:
        """Return the strategy's top-level nodes."""
        ...

    def build_selector_filter(self, query_selector: str) -> ImageQueryFilter:
        """Return a safe database filter for a strategy-owned selector."""
        ...


class DateTreeStrategy:
    """Normalize the P3-T02 date-specific hierarchy to generic nodes."""

    strategy_id = "date"
    _YEAR_SELECTOR = re.compile(r"^date:year:([0-9]{4})$")
    _MONTH_SELECTOR = re.compile(r"^date:month:([0-9]{4})-([0-9]{2})$")
    _DAY_SELECTOR = re.compile(
        r"^date:day:([0-9]{4}-[0-9]{2}-[0-9]{2})$"
    )

    def build_tree(self, database_path):
        date_tree = build_date_tree(database_path)
        return tuple(
            self._normalize_node(node)
            for node in date_tree["nodes"]
        )

    def build_selector_filter(self, query_selector):
        if not isinstance(query_selector, str):
            raise InvalidTreeSelectorError(
                "The tree query selector is unsupported."
            )
        if query_selector == "date:undated":
            return ImageQueryFilter(
                "photo_is_canonical_date(creation_date) = 0"
            )

        year_match = self._YEAR_SELECTOR.fullmatch(query_selector)
        if year_match:
            year = int(year_match.group(1))
            try:
                date(year, 1, 1)
            except ValueError as error:
                raise InvalidTreeSelectorError(
                    "The tree query selector is unsupported."
                ) from error
            return ImageQueryFilter(
                "photo_is_canonical_date(creation_date) = 1 "
                "AND creation_date >= ? AND creation_date <= ?",
                (f"{year:04d}-01-01", f"{year:04d}-12-31"),
            )

        month_match = self._MONTH_SELECTOR.fullmatch(query_selector)
        if month_match:
            year, month = (int(value) for value in month_match.groups())
            try:
                date(year, month, 1)
            except ValueError as error:
                raise InvalidTreeSelectorError(
                    "The tree query selector is unsupported."
                ) from error
            last_day = date(
                year,
                month,
                calendar.monthrange(year, month)[1],
            )
            return ImageQueryFilter(
                "photo_is_canonical_date(creation_date) = 1 "
                "AND creation_date >= ? AND creation_date <= ?",
                (
                    f"{year:04d}-{month:02d}-01",
                    last_day.isoformat(),
                ),
            )

        day_match = self._DAY_SELECTOR.fullmatch(query_selector)
        if day_match and _parse_canonical_date(day_match.group(1)) is not None:
            return ImageQueryFilter(
                "photo_is_canonical_date(creation_date) = 1 "
                "AND creation_date = ?",
                (day_match.group(1),),
            )

        raise InvalidTreeSelectorError(
            "The tree query selector is unsupported."
        )

    def _normalize_node(self, node):
        if not isinstance(node, dict):
            raise TreeStrategyError("The date strategy returned an invalid node.")
        selector = node.get("selector")
        children = node.get("children")
        if not isinstance(children, list):
            raise TreeStrategyError("The date strategy returned invalid children.")
        return TreeNode(
            id=selector,
            label=node.get("label"),
            image_count=node.get("image_count"),
            query_selector=selector,
            children=tuple(self._normalize_node(child) for child in children),
        )


class TreeStrategyRegistry:
    """Explicit map of supported strategies; registration never overwrites."""

    _STRATEGY_ID = re.compile(r"^[a-z][a-z0-9_-]*$")

    def __init__(self, strategies=()):
        self._strategies = {}
        for strategy in strategies:
            self.register(strategy)

    def register(self, strategy):
        strategy_id = getattr(strategy, "strategy_id", None)
        build_tree = getattr(strategy, "build_tree", None)
        build_selector_filter = getattr(
            strategy,
            "build_selector_filter",
            None,
        )
        if (
            not isinstance(strategy_id, str)
            or not self._STRATEGY_ID.fullmatch(strategy_id)
            or not callable(build_tree)
            or not callable(build_selector_filter)
        ):
            raise TreeStrategyError("A valid tree strategy implementation is required.")
        if strategy_id in self._strategies:
            raise DuplicateTreeStrategyError("The tree strategy ID is already registered.")
        self._strategies[strategy_id] = strategy

    def get(self, strategy_id):
        if not isinstance(strategy_id, str):
            raise UnknownTreeStrategyError(
                "The requested tree strategy is unsupported."
            )
        strategy = self._strategies.get(strategy_id)
        if strategy is None:
            raise UnknownTreeStrategyError("The requested tree strategy is unsupported.")
        return strategy


def create_default_tree_registry():
    """Return the built-in strategies without implicit strategy selection."""
    return TreeStrategyRegistry((DateTreeStrategy(),))


def _serialize_nodes(nodes):
    if not isinstance(nodes, tuple) or not all(
        isinstance(node, TreeNode) for node in nodes
    ):
        raise TreeStrategyError("A tree strategy returned invalid nodes.")
    seen_ids = set()
    seen_selectors = set()

    def validate_unique_nodes(node):
        if node.id in seen_ids or node.query_selector in seen_selectors:
            raise TreeStrategyError(
                "A tree strategy returned duplicate node identities or selectors."
            )
        seen_ids.add(node.id)
        seen_selectors.add(node.query_selector)
        for child in node.children:
            validate_unique_nodes(child)

    for node in nodes:
        validate_unique_nodes(node)
    return [node.to_dict() for node in nodes]


def build_tree(database_path, strategy_id, registry=None):
    """Build a generic tree using the explicitly requested strategy."""
    if not isinstance(strategy_id, str) or not strategy_id:
        raise UnknownTreeStrategyError("A tree strategy must be selected explicitly.")
    selected_registry = (
        create_default_tree_registry()
        if registry is None
        else registry
    )
    if not isinstance(selected_registry, TreeStrategyRegistry):
        raise TreeStrategyError("A valid tree strategy registry is required.")
    strategy = selected_registry.get(strategy_id)
    nodes = strategy.build_tree(database_path)
    return {
        "strategy": strategy_id,
        "nodes": _serialize_nodes(nodes),
    }

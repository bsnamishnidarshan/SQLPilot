from __future__ import annotations

import networkx as nx
from networkx.algorithms.approximation import steiner_tree

from app.core_schema.models import DatabaseSchema, ForeignKeyEdge


class ForeignKeyGraph:
    """Foreign-Key graph supporting shortest-path and Steiner-tree join closure."""

    def __init__(self, schema: DatabaseSchema) -> None:
        self.schema = schema
        self.graph = nx.Graph()
        for table_name in schema.tables:
            self.graph.add_node(table_name)

        self._edge_lookup: dict[tuple[str, str], list[ForeignKeyEdge]] = {}
        for fk in schema.foreign_keys:
            if fk.from_table in schema.tables and fk.to_table in schema.tables:
                self.graph.add_edge(fk.from_table, fk.to_table, weight=1.0)
                self._edge_lookup.setdefault((fk.from_table, fk.to_table), []).append(fk)
                self._edge_lookup.setdefault((fk.to_table, fk.from_table), []).append(fk)

    def expand_closure(self, anchor_tables: list[str], max_extra_hops: int = 3) -> list[str]:
        """Return anchor tables expanded with minimal bridge/junction tables via Steiner closure."""
        valid_anchors = [t for t in dict.fromkeys(anchor_tables) if t in self.schema.tables]
        if len(valid_anchors) <= 1:
            return valid_anchors

        connected_anchors: list[str] = [valid_anchors[0]]
        for candidate in valid_anchors[1:]:
            if nx.has_path(self.graph, valid_anchors[0], candidate):
                connected_anchors.append(candidate)

        if len(connected_anchors) <= 1:
            return valid_anchors

        # Compute minimum Steiner tree over the connected component containing the primary anchor
        comp_nodes = nx.node_connected_component(self.graph, connected_anchors[0])
        subgraph = self.graph.subgraph(comp_nodes)
        tree = steiner_tree(subgraph, connected_anchors)

        closure_set = set(valid_anchors)
        extra_nodes = [n for n in tree.nodes if n not in closure_set]
        for node in extra_nodes[:max_extra_hops]:
            closure_set.add(node)

        # Preserve anchor ordering first, followed by newly discovered bridge tables
        ordered = list(valid_anchors)
        for node in sorted(closure_set):
            if node not in ordered:
                ordered.append(node)
        return ordered

    def get_join_edges(self, selected_tables: list[str]) -> list[ForeignKeyEdge]:
        """Return all FK edges whose endpoints are both inside selected_tables."""
        selected = set(selected_tables)
        seen: set[tuple[str, str, str, str]] = set()
        result: list[ForeignKeyEdge] = []
        for fk in self.schema.foreign_keys:
            if fk.from_table in selected and fk.to_table in selected:
                key = (fk.from_table, fk.from_column, fk.to_table, fk.to_column)
                if key not in seen:
                    seen.add(key)
                    result.append(fk)
        return result

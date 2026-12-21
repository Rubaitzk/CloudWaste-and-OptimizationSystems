"""Cluster-node rule of Assignment 2 (sec. 2.1 and Table 11), applied to the running task counts.

There are no real nodes on one laptop, so the result is a model: it says how many 8 GB nodes the current tasks would
need when a node is filled to at most 85 % of its memory, between 2 and 10 nodes."""
from __future__ import annotations

import math

NODE_GB, FILL, MIN_NODES, MAX_NODES = 8.0, 0.85, 2, 10
TASK_GB = {"api": 0.5, "worker": 2.0, "dashboard": 2.0}      # memory reserved per task, as in docker-compose.yml


def nodes_needed(api: int, worker: int, dashboard: int) -> int:
    reserved = api * TASK_GB["api"] + worker * TASK_GB["worker"] + dashboard * TASK_GB["dashboard"]
    return min(MAX_NODES, max(MIN_NODES, math.ceil(reserved / (NODE_GB * FILL))))

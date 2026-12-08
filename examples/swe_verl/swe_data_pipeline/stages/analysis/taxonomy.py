"""The types of change a task can need, meant not to overlap, and the difficulty buckets."""

from __future__ import annotations

import json
from typing import get_args

from swe_data_pipeline.params import Bucket

TYPES = {
    "function": "Does it add or change a capability, needing changes across modules or to the "
                "design?",
    "algorithm": "Does it design or rewrite a sequence of computation steps or control flow, more "
                 "than changing one condition or value?",
    "assignment": "Does it change data structures, default values, or how state and resources are "
                  "initialized?",
    "checking": "Does it add or change validation of inputs, conditions or boundaries, or the "
                "handling of errors?",
    "interface": "Does it change a contract between components: a signature, parameter, return "
                 "value, configuration format or command line?",
    "timing": "Does it involve execution order, concurrency, asynchrony, cache invalidation or "
              "lifecycles?",
    "build": "Does it involve dependency versions, platform differences, packaging or "
             "compatibility across versions?",
}
BUCKETS: tuple[Bucket, ...] = get_args(Bucket)


def taxonomy_json() -> str:
    """The types and buckets, for the materials and the check."""
    return json.dumps({"types": TYPES, "buckets": list(BUCKETS)}, indent=1) + "\n"

"""MCP contracts for the authenticated strategy-draft surface."""
from __future__ import annotations

from protocol.v1.runtime.strategy_draft import READ_SCHEMA, UPDATE_SCHEMA


READ_DRAFT = "get_strategy_draft"
PREVIEW_DRAFT = "preview_strategy_draft_save"
APPLY_DRAFT = "apply_strategy_draft_save"
DRAFT_TOOLS = {
    READ_DRAFT: {
        "description": "Resume a saved private strategy draft by portfolio and account. With one topic, returns its latest "
                       "version. With several, lists topic IDs and titles for selection. Specify a topic and version for "
                       "earlier evidence or a topic and request_id to verify a save after an uncertain response.",
        "inputSchema": READ_SCHEMA,
    },
    PREVIEW_DRAFT: {
        "description": "Review a full private draft for one portfolio, account and topic. Use base_version 0 for the first "
                       "save or the latest saved version for an edit. Reuse request_id only to recover the same request. "
                       "Keep prior evidence as opaque market edition or Knowledge IDs. Saved drafts have advisory authority only.",
        "inputSchema": {"type": "object", "properties": {"update": UPDATE_SCHEMA}, "required": ["update"],
                        "additionalProperties": False},
    },
    APPLY_DRAFT: {
        "description": "Save the exact reviewed draft after the user approves it in the authenticated browser, and read back "
                       "the saved version. If the result is uncertain, read by request_id before preparing another change.",
        "inputSchema": {"type": "object", "properties": {
            "preview_id": {"type": "string", "pattern": "^strategy-draft-preview:[0-9a-f]{32}$"},
            "confirmation": {"type": "string", "pattern": "^APPROVE STRATEGY DRAFT [0-9a-f]{12}$"},
        }, "required": ["preview_id", "confirmation"], "additionalProperties": False},
    },
}

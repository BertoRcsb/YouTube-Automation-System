"""LangGraph orchestration layer for workflow automation.

This package contains the state definition and graph builders for
LangGraph-based workflow orchestration. The state is a TypedDict with
reducers to ensure proper merging of concurrent operations.

Key design principles:
- State contains only lean references (paths, hashes, IDs), never payloads
- All artifacts, evidence, and audit trails are referenced by ID
- Reducers use operator.add to merge lists from parallel nodes
- Type safety via TypedDict and Annotated with reduce operations
"""

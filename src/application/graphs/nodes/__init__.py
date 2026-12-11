"""LangGraph node implementations for VOD pipeline.

Nodes wrap existing functions from pipeline_commands.py using the strangler fig
pattern. Nodes are idempotent against replay, checking PipelineRunStore before
re-executing work.

All nodes return partial dicts (never full state), allowing LangGraph reducers
to merge outputs from concurrent operations.
"""

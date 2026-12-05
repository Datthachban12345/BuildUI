"""Removed semantic classifier.

The production harness intentionally does not classify intent in host code.
The configured agent receives the complete request and canvas context in one
turn, then returns an A2UI operation envelope or a text answer.
"""

# Kept as a marker module for downstream imports during migration. It contains
# no keyword, regex, or semantic routing implementation.

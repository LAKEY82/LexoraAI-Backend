"""
Soft delete.

Deleting a contract sets voided=True on it and on its analyses,
obligations and lifecycle records instead of removing them. Reads add
NOT_VOIDED to their filter. "$ne": True also matches records saved
before the field existed, which have no voided key at all.
"""

NOT_VOIDED = {"voided": {"$ne": True}}

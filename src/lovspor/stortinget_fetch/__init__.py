"""Explicit-list fetch of data.stortinget.no Innst. L XML (#1373).

The one network step for the second forarbeider family, Stortinget committee
recommendations (Innst. L). Like ``lovspor.regjeringen_fetch`` it sits outside
the offline ``lovspor.forarbeider`` package so that package stays unable to
reach the network (``tests/unit/test_forarbeider_boundary.py``). It fetches
only the URLs the owner names and interprets nothing it stores.
"""

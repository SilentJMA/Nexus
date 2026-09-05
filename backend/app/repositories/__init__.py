"""Repositories: deep modules over each aggregate.

Each repository hides the SQL and the domain invariants for one aggregate behind
a small interface, so handlers become thin adapters and the invariants become
testable without HTTP. See ``errors`` for the domain-error hierarchy that these
modules raise and ``app.main`` maps to HTTP responses.
"""

"""Tenancy: what a tenant is made of and how its lifecycle is driven.

resources.yaml   the manifest: every kind of per-tenant resource, in provisioning order
handlers/        one module per kind: ensure, status, remove
names.py         every per-tenant name
registry.py      the tenants table
state.py         tenant states and the only way to move between them
"""

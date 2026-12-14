"""Source adapters: raw records to documents. One module per adapter named in data/mixture.yaml.

Each module has ``documents(records, decl)`` yielding :class:`nanolm.data.document.Doc` with the
key the catalog's key rule gives. Adapters keep the fields prep and the tools need and nothing else.
"""

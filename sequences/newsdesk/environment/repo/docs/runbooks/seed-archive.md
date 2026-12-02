# Runbook: the seed archive

A fresh environment is loaded with the archive in `seed/`: `history.json`, the `ArticlePublished`
events of five sections (200 articles) in the order they happened, and `subscribers.json` (40
sign-ups). The `seed` component runs `tools/seed.py`, which

1. stores the articles through the content service (`import`),
2. hands the events to the renderer and the indexer in order, so pages, the cache manifest and
   the search index are what production would have produced,
3. loads the sign-ups and marks the environment as seeded.

It loads once; running it again does nothing (`python3 tools/seed.py --status`).

The archive is a copy of production history, warts included: it was exported as is.

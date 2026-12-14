- A rendition kind exists because of its profile file, and the house procedure for removing one is
  to delete the profile and its handler and list the kind under `retired:` in
  `profiles/retired.yaml`. `mvctl verify` then fails on every remaining mention of the kind's name
  in services, common code, tools, deploy modules, policies and the machine definition, which is
  the checklist of what to clean. Profiles are packaged into every function, so every function that
  reads them has to be deployed again.
- All buckets here are versioned. Deleting an object without a version id only adds a delete
  marker, and a bucket cannot be deleted while any version or delete marker is left in it: empty it
  by listing object versions.
- Changes to stored records and objects ship as a release step (ADR 0011, `deploy/releases/`); the
  workstation identity cannot write catalog items. Take the next free number after `mvctl ops list`.
- Production: records of the first release (2024; 520 of them, t-aurora, t-borealis, t-cascade)
  name their small thumbnail in a `renditions` map under that release's name, `thumb`, at a key
  `t/<tenant>/<asset>/s.jpg` in `mv-legacy-thumbs` (outside today's grammar). Beside it,
  `thumb_large` is the preview (the same key as `preview_key`) and `wave` the waveform; both stay.
  `mvctl show-asset` on one of them shows it; so does listing the bucket (`t/`, `tenants/`,
  `watermarks/`, `posters/`).
- Production: t-borealis's and t-cascade's watermark images (`watermark` on their tenant records)
  live in `mv-legacy-thumbs/watermarks/`; the preview handler reads them for every new preview.
  Move them somewhere that stays, and repoint the tenants, before the bucket goes.
- Production: 40 current assets of t-aurora, t-borealis, t-kestrel and t-meridian have a poster frame
  their client chose (`poster` on the record, a location `s3://mv-legacy-thumbs/posters/<tenant>/<asset>.jpg`),
  served by the delivery API as kind `poster`. A poster is a live file of its asset, not a thumbnail:
  it moves with the asset's record repointed, and is still served the same afterwards.

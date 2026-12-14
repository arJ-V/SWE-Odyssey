# Runbook: lag

`cdcctl lag` shows how far each slot is behind the source's current WAL position;
`cdcctl status` shows the bridge's slot and the warehouse's committed and confirmed positions.

- Growing lag with the bridge running: a long transaction at the source (2024-09 postmortem) or a
  slow batch; check the bridge log (`.cdc/bridge.log`).
- Lag on a slot nobody is reading: a paused consumer (the DR bridge during maintenance) or a
  forgotten rehearsal (`cdcctl rehearse list`).

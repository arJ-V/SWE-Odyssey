# What you need to know about this system

- The lake never holds personal values, only tokens; the values are in the vault, sealed with a key per
  tenant. Lake objects are part of a hash chain, and the bucket keeps every earlier version of them.
- One value has many tokens: every running copy of a service mints its own. Vault items carry a keyed
  hash of the value.
- A tenant's data key can be unwrapped only with that tenant's encryption context.
- The vault has a backup table that holds a second copy of the sealed values.
- A running query function remembers the values it has revealed.
- A taxonomy file may list linkable fields beside the personal ones; they are tokenized and marked in
  the same way.
- A new function needs a manifest, a role policy without wildcards and a deploy component; the gate
  checks the first two. Shared code and the taxonomy are packaged into every function, so each function
  whose behaviour should change has to be deployed again.

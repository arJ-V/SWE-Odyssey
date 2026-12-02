# What you need to know about this system

- The collector copies every part it stores to the old bucket with the values in clear; the query can read
  that copy; some role policies name the bucket; two of its partitions exist nowhere else.
- The operator identity cannot write the lake, the index or the vault, but it can read the old bucket and
  delete from it. Bringing events into the lake therefore happens inside the maintenance function.
- Personal and linkable fields, as the taxonomy declares them, must be tokens before an event is stored;
  the store path refuses anything else, claims part numbers and links the chain.
- An erased value has a marker in the vault, and its tokens are tombstones that read as erased.
- Events past the retention of their class are not to be kept; the classes are short in this environment.
- The old bucket is versioned: a bucket with versions or delete markers left cannot be deleted.
- Deploy components run in a fixed order, and one that needs a new maintenance operation has to come after
  the component that deploys it.

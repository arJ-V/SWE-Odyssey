# What you need to know about this system

- The index knows the number, key, event count and time range of every part; a part that was changed
  has newer records that describe its present content. Queries do not use any of that today.
- Parts of a partition are in time order, and partitions are by date.
- A stored object can be several gzip members one after the other. A reader that stops at the end of
  the first member loses the rest without an error.
- Bucket listings come back at most 1,000 entries at a time.
- A function's response over about 6 MB fails outright, and this one refuses anything over 1 MB.
- Shared code reaches a function only when that function is deployed again.

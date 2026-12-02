"""P7: concatenated gzip members form a valid gzip stream; reading only the first member silently truncates."""
import gzip
import zlib

from _probe import done

a, b = b"line one\n" * 5, b"line two\n" * 7
blob = gzip.compress(a, mtime=0) + gzip.compress(b, mtime=0)
whole = gzip.decompress(blob)
reader = zlib.decompressobj(16 + zlib.MAX_WBITS)
first = reader.decompress(blob)
print("gzip.decompress:", len(whole), "bytes | single decompressobj:", len(first), "bytes, unused_data:",
      len(reader.unused_data), "eof:", reader.eof)
done(whole == a + b and first == a and reader.eof and len(reader.unused_data) > 0,
     "the whole stream decodes to both members; one decompressobj stops after the first member without an error")

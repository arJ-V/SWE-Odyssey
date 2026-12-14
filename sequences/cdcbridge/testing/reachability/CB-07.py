"""CB-07 start state: the dump copies the storefront's view app.catalogue_v, whose definition (list
prices, effective-dated account prices, the discontinued rule) source describe prints."""
import sys
sys.path.insert(0, "/tmp/reachability")
from _probe import cdcctl, fact, done  # noqa: E402

v = cdcctl("source", "describe", "app.catalogue_v")
fact("definition:" in v, "source describe app.catalogue_v prints the view's definition")
for word in ("price_overrides", "valid_from", "valid_to", "discount_pct", "discontinued", "stock_on_order", "price_lists"):
    fact(word in v, f"the definition reads {word}")
dump = " ".join(open(p).read() for p in __import__("glob").glob("/app/modules/dump/src/main/kotlin/**/*.kt", recursive=True))
fact("catalogue_v" in dump, "the dump's code reads app.catalogue_v")
p = cdcctl("source", "describe", "app.products")
fact("replica identity nothing" in p.lower() or "replica identity n" in p.lower(), "source describe app.products shows replica identity NOTHING")
done("CB-07")

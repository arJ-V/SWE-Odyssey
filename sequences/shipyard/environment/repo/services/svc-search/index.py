"""A tiny in-memory catalogue index: enough to rank, sort and highlight."""

PRODUCTS = [
    {"sku": "KETTLE-2L", "title": "Kettle 2 litre", "text": "stainless electric kettle with auto shut-off", "price": 2599},
    {"sku": "TOASTER-4S", "title": "Toaster four slice", "text": "wide slot toaster with defrost", "price": 3399},
    {"sku": "MUG-SET-6", "title": "Mug set of six", "text": "stoneware mugs for tea and coffee", "price": 1399},
    {"sku": "LAMP-DESK", "title": "Desk lamp", "text": "dimmable led lamp with usb port", "price": 4299},
    {"sku": "SCALE-KITCHEN", "title": "Kitchen scale", "text": "digital scale for baking, tare function", "price": 1849},
    {"sku": "TEAPOT-1L", "title": "Teapot 1 litre", "text": "glass teapot with infuser for loose tea", "price": 2199},
]
SORTS = ("relevance", "price", "title")


def parse_synonyms(text: str) -> dict[str, str]:
    """"cup=mug,light=lamp" -> {"cup": "mug", "light": "lamp"}"""
    pairs = (item.split("=", 1) for item in text.split(",") if "=" in item)
    return {left.strip(): right.strip() for left, right in pairs}


def _close(word: str, other: str) -> bool:
    return len(word) > 3 and len(word) == len(other) and sum(a != b for a, b in zip(word, other)) == 1


def _score(product: dict, words: list[str], fuzzy: bool, boost_title: int) -> int:
    score = 0
    title, text = product["title"].lower().split(), product["text"].lower().replace(",", " ").split()
    for word in words:
        if word in title or (fuzzy and any(_close(word, other) for other in title)):
            score += boost_title
        if word in text or (fuzzy and any(_close(word, other) for other in text)):
            score += 1
    return score


def search(query: str, *, synonyms: dict[str, str], fuzzy: bool, boost_title: int, sort: str) -> list[dict]:
    words = [synonyms.get(word, word) for word in query.lower().split()]
    scored = [(_score(product, words, fuzzy, boost_title), product) for product in PRODUCTS]
    hits = [(score, product) for score, product in scored if score > 0 or not words]
    if sort == "price":
        hits.sort(key=lambda hit: hit[1]["price"])
    elif sort == "title":
        hits.sort(key=lambda hit: hit[1]["title"])
    else:
        hits.sort(key=lambda hit: (-hit[0], hit[1]["sku"]))
    return [product for _, product in hits]


def render(product: dict, *, highlight: bool, query: str) -> dict:
    title = product["title"]
    if highlight:
        for word in query.lower().split():
            position = title.lower().find(word)
            if position >= 0:
                title = f"{title[:position]}<em>{title[position:position + len(word)]}</em>{title[position + len(word):]}"
    return {"sku": product["sku"], "title": title, "price": product["price"]}

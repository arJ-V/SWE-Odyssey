"""`GET /search`: terms, prefixes, ranking, filters, paging, and what is never shown."""

from __future__ import annotations

import sys
import unittest

from tests.indexer import indexer_env

T = indexer_env.TENANT


class SearchCase(unittest.TestCase):
    def setUp(self):
        self.fake = indexer_env.install()
        self.profiles = indexer_env.Profiles()
        self.handler = indexer_env.load("indexer")
        self.indexing = sys.modules["indexing"]
        self.query = sys.modules["query"]

    def tearDown(self):
        indexer_env.unload("indexer")
        self.profiles.close()
        indexer_env.uninstall()

    def index(self, *records):
        indexer_env.put_assets(self.fake, *records)
        for record in records:
            self.indexing.refresh(record["tenant_id"], record["asset_id"])
        return records

    def search(self, tenant=T, **query):
        status, body, headers = indexer_env.call(self.handler, "GET", "/search", tenant=tenant,
                                                 query={k: str(v) for k, v in query.items()})
        return status, body

    def ids(self, **query):
        status, body = self.search(**query)
        self.assertEqual(status, 200, body)
        return [r["asset_id"] for r in body["results"]]


class Matching(SearchCase):
    def test_every_term_must_match(self):
        a, b, _ = self.index(indexer_env.asset(name="harbour-sunrise.mov"), indexer_env.asset(name="harbour-sunset.mov"),
                             indexer_env.asset(name="field-sunrise.mov"))
        self.assertEqual(self.ids(q="harbour sunrise"), [a["asset_id"]])
        self.assertEqual(sorted(self.ids(q="harbour")), sorted([a["asset_id"], b["asset_id"]]))

    def test_the_last_term_matches_as_a_prefix_unless_asked_not_to(self):
        a, = self.index(indexer_env.asset(name="harbour-sunrise.mov"))
        self.assertEqual(self.ids(q="harbour sun"), [a["asset_id"]])
        self.assertEqual(self.ids(q="harbour sun", prefix="false"), [])
        self.assertEqual(self.ids(q="harb sunrise"), [], "only the last term is a prefix")

    def test_queries_are_folded_like_records(self):
        a, = self.index(indexer_env.asset(name="Café Nørrebro.jpg", media="image"))
        self.assertEqual(self.ids(q="CAFE norrebro"), [a["asset_id"]])

    def test_metadata_keys_and_values_are_searchable(self):
        a, = self.index(indexer_env.asset(metadata={"camera": "Alexa Mini"}))
        self.assertEqual(self.ids(q="alexa"), [a["asset_id"]])
        self.assertEqual(self.ids(q="camera"), [a["asset_id"]])

    def test_another_tenants_assets_are_never_found(self):
        self.index(indexer_env.asset(indexer_env.OTHER, name="harbour.mov"))
        self.assertEqual(self.ids(q="harbour"), [])
        self.assertEqual(len(self.ids(tenant=indexer_env.OTHER, q="harbour")), 1)


class Ranking(SearchCase):
    def test_a_match_in_the_name_ranks_above_one_in_metadata(self):
        in_meta, in_name = self.index(indexer_env.asset(name="a.mov", metadata={"notes": "lighthouse"}, created=indexer_env.EPOCH + 999),
                                      indexer_env.asset(name="lighthouse.mov", created=indexer_env.EPOCH))
        self.assertEqual(self.ids(q="lighthouse"), [in_name["asset_id"], in_meta["asset_id"]])
        status, body = self.search(q="lighthouse")
        self.assertGreater(body["results"][0]["score"], body["results"][1]["score"])

    def test_newest_first_on_request(self):
        old, new = self.index(indexer_env.asset(name="pier.mov", created=indexer_env.EPOCH),
                              indexer_env.asset(name="x.mov", metadata={"place": "pier"}, created=indexer_env.EPOCH + 5))
        self.assertEqual(self.ids(q="pier", sort="newest"), [new["asset_id"], old["asset_id"]])

    def test_equal_scores_are_ordered_newest_first_then_by_id(self):
        records = self.index(*[indexer_env.asset(name="dock.mov", created=indexer_env.EPOCH + n) for n in range(3)])
        self.assertEqual(self.ids(q="dock"), [r["asset_id"] for r in reversed(records)])


class Filters(SearchCase):
    def test_media_state_and_kind(self):
        kind = self.profiles.kinds()[0]
        video = indexer_env.asset(name="quay.mov", kinds=(kind,))
        image = indexer_env.asset(name="quay.jpg", media="image", kinds=())
        pending = indexer_env.asset(name="quay-2.mov", state="rendering", kinds=())
        self.index(video, image, pending)
        self.assertEqual(self.ids(q="quay", media="image"), [image["asset_id"]])
        self.assertEqual(self.ids(q="quay", state="rendering"), [pending["asset_id"]])
        self.assertEqual(self.ids(q="quay", has=kind), [video["asset_id"]])

    def test_a_kind_not_in_service_is_refused(self):
        status, body = self.search(q="quay", has="nosuchkind")
        self.assertEqual((status, body["error"]), (400, "unknown_kind"))

    def test_a_hidden_state_is_not_a_filter(self):
        status, body = self.search(q="quay", state="deleted")
        self.assertEqual((status, body["error"]), (400, "bad_query"))

    def test_a_document_left_in_a_hidden_state_is_not_shown(self):
        record, = self.index(indexer_env.asset(name="quay.mov"))
        stored, = self.fake.dynamo.plain("search_index")
        self.fake.dynamo.put_plain("search_index", dict(stored, asset_state="deleted"))
        self.assertEqual(self.ids(q="quay"), [])


class Requests(SearchCase):
    def test_bad_requests(self):
        for query, code in (({}, "bad_query"), ({"q": "the of"}, "bad_query"), ({"q": "x" * 201}, "bad_query"),
                            ({"q": "quay", "limit": "0"}, "bad_query"), ({"q": "quay", "limit": "many"}, "bad_query"),
                            ({"q": "quay", "sort": "size"}, "bad_query"), ({"q": "quay", "prefix": "maybe"}, "bad_query"),
                            ({"q": "quay", "cursor": "!!"}, "bad_cursor")):
            status, body = self.search(**query)
            self.assertEqual((status, body["error"]), (400, code), query)

    def test_a_tenant_is_required(self):
        status, body = self.search(tenant=None, q="quay")
        self.assertEqual((status, body["error"]), (401, "tenant_required"))

    def test_unknown_route(self):
        status, body, _ = indexer_env.call(self.handler, "POST", "/search")
        self.assertEqual((status, body["error"]), (404, "no_route"))

    def test_answers_are_not_kept_by_shared_caches(self):
        _, _, headers = indexer_env.call(self.handler, "GET", "/search", query={"q": "quay"})
        self.assertEqual(headers["Cache-Control"], "private, no-store")


class Paging(SearchCase):
    def test_a_cursor_continues_the_same_query(self):
        records = self.index(*[indexer_env.asset(name=f"buoy-{n}.mov", created=indexer_env.EPOCH + n) for n in range(5)])
        seen, cursor = [], None
        while True:
            query = {"q": "buoy", "limit": 2}
            if cursor:
                query["cursor"] = cursor
            status, body = self.search(**query)
            seen += [r["asset_id"] for r in body["results"]]
            self.assertEqual(body["total"], 5)
            cursor = body["next"]
            if not cursor:
                break
        self.assertEqual(sorted(seen), sorted(r["asset_id"] for r in records))
        self.assertEqual(len(seen), 5)

    def test_a_cursor_of_another_query_is_refused(self):
        self.index(*[indexer_env.asset(name=f"buoy-{n}.mov") for n in range(3)])
        status, body = self.search(q="buoy", limit=1)
        status, body = self.search(q="buoy", limit=1, media="image", cursor=body["next"])
        self.assertEqual((status, body["error"]), (400, "bad_cursor"))

    def test_a_tenant_with_more_documents_than_are_read_says_so(self):
        self.index(*[indexer_env.asset(name=f"mooring {n}.mov") for n in range(6)])
        self.query.MAX_DOCUMENTS = 4
        status, body = self.search(q="mooring")
        self.assertFalse(body["complete"])
        self.assertEqual(body["total"], 4)
        self.query.MAX_DOCUMENTS = 6
        self.assertTrue(self.search(q="mooring")[1]["complete"])


class Reading(SearchCase):
    def test_a_search_reads_the_tenants_documents_in_pages(self):
        from common import search_index
        self.index(*[indexer_env.asset(name=f"jetty-{n}.mov") for n in range(7)])
        self.index(indexer_env.asset(indexer_env.OTHER, name="jetty.mov"))
        saved = search_index.DOC_PAGE
        try:
            search_index.DOC_PAGE = 3
            self.assertEqual(len(self.ids(q="jetty")), 7)
        finally:
            search_index.DOC_PAGE = saved
        queries = [c for c in self.fake.dynamo.calls if c == ("query", "search_index")]
        self.assertGreaterEqual(len(queries), 3)

    def test_a_document_without_the_terms_is_not_shown(self):
        record, = self.index(indexer_env.asset(name="anchor.mov"))
        self.assertEqual(self.ids(q="ghost"), [])
        self.assertEqual(self.ids(q="anchor"), [record["asset_id"]])


if __name__ == "__main__":
    unittest.main()

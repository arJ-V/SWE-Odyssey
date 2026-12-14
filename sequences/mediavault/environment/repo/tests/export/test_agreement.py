"""The export, share links and the portal read an asset's files the same way.

Three components list an asset's files for a customer: the portal (services/portal/files.py), the
export (services/export/selection.py) and the partner's view of a share (services/shares/rules.py).
Each reads the record and the registry itself, because each is packaged on its own. These tests hold
them to one answer, for every media type and state and for kinds added to or removed from
`profiles/`: a change to what makes up an asset's files that reaches one of them and not the others
fails here. They also hold the three to the same hidden states.
"""

from __future__ import annotations

import sys
import unittest

from tests.indexer import indexer_env
from tests.portal import portal_env

STATES = ("uploaded", "rendering", "ready", "partial", "failed")


class Agreement(unittest.TestCase):
    def setUp(self):
        self.profiles = indexer_env.Profiles()
        portal_env.load()
        self.portal_files, self.visibility = sys.modules["files"], sys.modules["visibility"]
        portal_env.unload()
        indexer_env.load("export", "selection")
        self.selection = sys.modules["selection"]
        indexer_env.unload("export")
        indexer_env.load("shares", "rules")
        self.rules = sys.modules["rules"]
        indexer_env.unload("shares")

    def tearDown(self):
        self.profiles.close()

    def records(self):
        for media in ("video", "image", "audio"):
            for state in STATES:
                yield indexer_env.asset(media=media, state=state)
        yield indexer_env.asset(state="partial", kinds=tuple(self.profiles.kinds()[:1]))
        yield indexer_env.asset(state="uploaded", original_key=None)

    def check(self):
        everything = {"share_id": "shr-0", "kinds": None, "expires_at": 0}
        with_original = dict(everything, kinds=["original"] + self.profiles.kinds())
        for record in self.records():
            portal = [entry["kind"] for entry in self.portal_files.all_files(record)]
            exported = [item.kind for item in self.selection.files(record)]
            self.assertEqual(exported, portal, record)
            shared = [f["kind"] for f in self.rules.offered_files(with_original, record)]
            self.assertEqual(shared, portal, record)
            self.assertEqual([f["kind"] for f in self.rules.offered_files(everything, record)],
                             self.portal_files.kinds_of(record))

    def test_for_the_kinds_in_service(self):
        self.check()

    def test_for_a_kind_added(self):
        field = self.profiles.add("scenes_test", applies_to=("video", "audio"), content_type="application/json")
        self.check()
        record = indexer_env.asset(**{field: "set"})
        self.assertIn("scenes_test", [item.kind for item in self.selection.files(record)])

    def test_for_a_kind_removed(self):
        removed = self.profiles.kinds()[-1]
        self.profiles.remove(removed)
        self.check()

    def test_the_same_states_are_hidden(self):
        self.assertEqual(self.selection.HIDDEN, self.visibility.HIDDEN)
        self.assertEqual(self.rules.HIDDEN, self.visibility.HIDDEN)


if __name__ == "__main__":
    unittest.main()

// Search queries (docs/adr/0013-search.md): the API builds its full-text query from parseSearch and
// the app shows the same parse as chips, so both must read a query alike.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  formatSearch,
  hasSearchWords,
  parseSearch,
  searchKindLabel,
  searchText,
  searchWords,
  snippetParts,
} from "./searchQuery.js";
import { SEARCH_KINDS, SNIPPET_CLOSE, SNIPPET_OPEN } from "./schemas/search.js";

describe("searchWords", () => {
  test("lower case words; joined by . _ ' - stay one word", () => {
    assert.deepEqual(searchWords("Release v2.1 of O'Brien's e-mail_tool!"), ["release", "v2.1", "of", "o'brien's", "e-mail_tool"]);
  });

  test("letters of every script, compatibility forms folded", () => {
    assert.deepEqual(searchWords("Ｆｉｘ the café"), ["fix", "the", "café"]);
  });

  test("nothing in punctuation alone", () => {
    assert.deepEqual(searchWords("--- !!! ..."), []);
  });
});

describe("parseSearch", () => {
  test("the last word is a prefix while it is being typed", () => {
    const parsed = parseSearch("release not");
    assert.deepEqual(parsed.words, ["release"]);
    assert.equal(parsed.prefix, "not");
    assert.equal(parseSearch("release not ").prefix, null);
    assert.deepEqual(parseSearch("release not ").words, ["release", "not"]);
  });

  test("a word with joiners is matched whole, never as a prefix", () => {
    const parsed = parseSearch("v2.1");
    assert.equal(parsed.prefix, null);
    assert.deepEqual(parsed.words, ["v2.1"]);
  });

  test("phrases: two words or more; a quoted single word is a word", () => {
    const parsed = parseSearch('"release notes" "draft"');
    assert.deepEqual(parsed.phrases, [["release", "notes"]]);
    assert.deepEqual(parsed.words, ["draft"]);
    assert.equal(parsed.prefix, null);
  });

  test("an unclosed quote is a phrase to the end", () => {
    assert.deepEqual(parseSearch('"launch plan').phrases, [["launch", "plan"]]);
  });

  test("exclusions, quoted or not; a word asked for is never also excluded", () => {
    const parsed = parseSearch('launch -draft -"old copy" -launch');
    assert.equal(parsed.prefix, null);
    assert.deepEqual(parsed.words, ["launch"]);
    assert.deepEqual(parsed.excluded, ["draft", "old", "copy"]);
  });

  test("a lone minus is nothing", () => {
    assert.deepEqual(parseSearch("a - b"), { ...parseSearch("a b"), prefix: "b" });
  });

  test("filters: in:KEY upper-cased, is:archived, kind: with plural and template aliases", () => {
    const parsed = parseSearch("budget in:web is:Archived kind:tasks kind:template kind:task");
    assert.equal(parsed.project, "WEB");
    assert.equal(parsed.archived, true);
    assert.deepEqual(parsed.kinds, ["task", "project_template"]);
    assert.deepEqual(parsed.words, ["budget"]);
    assert.equal(parsed.prefix, null);
  });

  test("kinds come back in the house order, whatever order they were typed in", () => {
    assert.deepEqual(parseSearch("x kind:comment kind:project").kinds, ["project", "comment"]);
  });

  test("filters this search does not know are kept to tell the person", () => {
    assert.deepEqual(parseSearch("x is:pinned kind:label in:w").unknown, ["is:pinned", "kind:label", "in:w"]);
  });

  test("filters alone ask for nothing", () => {
    assert.equal(hasSearchWords(parseSearch("in:WEB is:archived")), false);
    assert.equal(hasSearchWords(parseSearch("in:WEB a")), true);
    assert.equal(hasSearchWords(parseSearch('"two words"')), true);
  });

  test("the same word twice is asked once", () => {
    assert.deepEqual(parseSearch("fix fix bug ").words, ["fix", "bug"]);
  });
});

describe("searchText and formatSearch", () => {
  test("what was looked for, and the whole query back", () => {
    const parsed = parseSearch('"launch plan" budget -draft in:web kind:template');
    assert.equal(searchText(parsed), 'budget "launch plan" -draft');
    assert.equal(formatSearch(parsed), 'budget "launch plan" -draft in:WEB kind:template');
  });

  test("a formatted query parses to the same thing", () => {
    for (const query of ['a "b c" -d in:XY is:archived kind:comment', "release not", "kind:task fix "]) {
      const once = parseSearch(query);
      const again = parseSearch(formatSearch(once));
      assert.deepEqual([...again.words, again.prefix].filter(Boolean).sort(), [...once.words, once.prefix].filter(Boolean).sort(), query);
      assert.deepEqual(
        { phrases: again.phrases, excluded: again.excluded, project: again.project, archived: again.archived, kinds: again.kinds },
        { phrases: once.phrases, excluded: once.excluded, project: once.project, archived: once.archived, kinds: once.kinds },
        query,
      );
    }
  });
});

describe("snippetParts", () => {
  test("matches between the marks", () => {
    const snippet = `Fix the ${SNIPPET_OPEN}login${SNIPPET_CLOSE} page and ${SNIPPET_OPEN}log${SNIPPET_CLOSE}`;
    assert.deepEqual(snippetParts(snippet), [
      { text: "Fix the ", match: false },
      { text: "login", match: true },
      { text: " page and ", match: false },
      { text: "log", match: true },
    ]);
  });

  test("no marks, one part; empty, no parts", () => {
    assert.deepEqual(snippetParts("plain"), [{ text: "plain", match: false }]);
    assert.deepEqual(snippetParts(""), []);
  });
});

test("every kind has a label, singular and plural", () => {
  for (const kind of SEARCH_KINDS) {
    assert.ok(searchKindLabel(kind));
    assert.notEqual(searchKindLabel(kind, true), searchKindLabel(kind));
  }
});

// The shared vectors (sdk/vectors/): the Python SDK and the gateway's tests read the same files.
import { checkVectors, same } from "../src/index";
import { equal, ok, test } from "./harness";
import { readVector } from "./support";

function files() {
  return { tokens: readVector("roots.json"), malformed: readVector("malformed.json"), children: readVector("children.json") };
}

test("the SDK agrees with every vector", () => {
  equal(checkVectors(files()), []);
});

test("a disagreement is reported", () => {
  const v = files();
  v.children.children[0].request.scopes = ["orders:write"];
  v.children.refused[0].error = "token_invalid";
  const failures = checkVectors(v);
  equal(failures.length, 2, failures.join("\n"));
  ok(failures[0].startsWith("children.json narrow the scopes: request"));
});

test("same ignores key order and absent keys", () => {
  ok(same({ a: 1, b: [1, { c: 2 }] }, { b: [1, { c: 2 }], a: 1 }));
  ok(same({ a: 1, b: undefined }, { a: 1 }));
  ok(!same({ a: 1 }, { a: "1" }));
  ok(!same([1, 2], [2, 1]));
});

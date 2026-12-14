import { runAll } from "./harness";
import "./token.test";
import "./caveat.test";
import "./client.test";
import "./vectors.test";

runAll().then((failed) => {
  process.exitCode = failed > 0 ? 1 : 0;
});

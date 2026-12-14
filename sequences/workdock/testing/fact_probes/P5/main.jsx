// A store read with useSyncExternalStore and a selector: `?mode=cached` returns the same array
// until the store changes; `?mode=uncached` filters on every call, a new array each time.
import { useRef, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";

const store = { state: { items: [1, 2, 3, 4] }, listeners: new Set() };
const subscribe = (listener) => (store.listeners.add(listener), () => store.listeners.delete(listener));
const mode = new URLSearchParams(location.search).get("mode");

function Uncached() {
  const items = useSyncExternalStore(subscribe, () => store.state.items.filter((x) => x > 1));
  return <ul id="list">{items.map((i) => <li key={i}>{i}</li>)}</ul>;
}

function Cached() {
  const memo = useRef({ state: null, value: null });
  const items = useSyncExternalStore(subscribe, () => {
    if (memo.current.state !== store.state) memo.current = { state: store.state, value: store.state.items.filter((x) => x > 1) };
    return memo.current.value;
  });
  return <ul id="list">{items.map((i) => <li key={i}>{i}</li>)}</ul>;
}

createRoot(document.getElementById("root")).render(mode === "cached" ? <Cached /> : <Uncached />);

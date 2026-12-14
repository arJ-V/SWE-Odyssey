// Command outcomes, in a status region (convention C5).
import { useSyncExternalStore } from "react";

let messages: { id: number; text: string }[] = [];
let counter = 0;
const listeners = new Set<() => void>();

export function toast(text: string): void {
  const id = ++counter;
  messages = [...messages.slice(-4), { id, text }];
  listeners.forEach((listener) => listener());
  setTimeout(() => {
    messages = messages.filter((message) => message.id !== id);
    listeners.forEach((listener) => listener());
  }, 8000);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function Toasts() {
  const current = useSyncExternalStore(subscribe, () => messages);
  return (
    <div role="status" aria-label="Notifications" className="toasts">
      {current.map((message) => (
        <div key={message.id} className="toast">
          {message.text}
        </div>
      ))}
    </div>
  );
}

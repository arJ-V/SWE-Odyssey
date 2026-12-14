// Mail as the digest job writes it (docs/adr/0012-notifications.md). Workdock does not talk to a
// mail server: the job appends each message to a sink, an mbox file that the environment's mailer
// picks up (in development and tests, a file you read). One message per digest, plain text, UTF-8.
import { appendFileSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";

export interface MailMessage {
  /** `Name <address>` or an address. */
  from: string;
  to: { name: string; address: string };
  subject: string;
  date: Date;
  /** Unique, without the angle brackets. */
  messageId: string;
  /** Extra headers, written as given (ASCII). */
  headers?: Record<string, string>;
  text: string;
}

/** A header value in ASCII: non-ASCII text as an RFC 2047 encoded word (UTF-8, base64). */
export function encodeHeader(value: string): string {
  // eslint-disable-next-line no-control-regex
  if (/^[\x20-\x7e]*$/.test(value)) return value;
  return `=?UTF-8?B?${Buffer.from(value, "utf8").toString("base64")}?=`;
}

/** A mailbox: `"Display Name" <address>`, the name encoded when it is not ASCII. */
export function mailbox(name: string, address: string): string {
  // eslint-disable-next-line no-control-regex
  const plain = /^[\x20-\x7e]*$/.test(name);
  const shown = plain ? `"${name.replace(/["\\]/g, "\\$&")}"` : encodeHeader(name);
  return name ? `${shown} <${address}>` : address;
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const two = (n: number) => String(n).padStart(2, "0");

/** RFC 5322 date, in UTC: `Tue, 08 Sep 2026 07:00:00 +0000`. */
export function mailDate(date: Date): string {
  return `${DAYS[date.getUTCDay()]}, ${two(date.getUTCDate())} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()} ` +
    `${two(date.getUTCHours())}:${two(date.getUTCMinutes())}:${two(date.getUTCSeconds())} +0000`;
}

/** The asctime form of an mbox "From " line: `Tue Sep  8 07:00:00 2026`. */
function asctime(date: Date): string {
  return `${DAYS[date.getUTCDay()]} ${MONTHS[date.getUTCMonth()]} ${String(date.getUTCDate()).padStart(2, " ")} ` +
    `${two(date.getUTCHours())}:${two(date.getUTCMinutes())}:${two(date.getUTCSeconds())} ${date.getUTCFullYear()}`;
}

/** The message as RFC 5322 text (LF line ends, as mbox keeps them). */
export function renderMessage(message: MailMessage): string {
  const headers: [string, string][] = [
    ["From", message.from],
    ["To", mailbox(message.to.name, message.to.address)],
    ["Subject", encodeHeader(message.subject)],
    ["Date", mailDate(message.date)],
    ["Message-ID", `<${message.messageId}>`],
    ["MIME-Version", "1.0"],
    ["Content-Type", "text/plain; charset=utf-8"],
    ["Content-Transfer-Encoding", "8bit"],
    ...Object.entries(message.headers ?? {}),
  ];
  const body = message.text.replace(/\r\n?/g, "\n").replace(/\n*$/, "\n");
  return `${headers.map(([name, value]) => `${name}: ${value}`).join("\n")}\n\n${body}`;
}

/** The message as an mbox entry: the "From " separator line, the message with body lines that start
 * with "From " quoted (">From "), and a blank line. */
export function mboxEntry(message: MailMessage, envelopeFrom: string): string {
  const text = renderMessage(message).replace(/^(>*From )/gm, ">$1");
  return `From ${envelopeFrom} ${asctime(message.date)}\n${text}\n`;
}

/** Appends entries to the sink file, making its directory when needed. */
export function appendToSink(path: string, entries: string[]): void {
  if (entries.length === 0) return;
  mkdirSync(dirname(path), { recursive: true });
  appendFileSync(path, entries.join(""), "utf8");
}

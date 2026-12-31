// A shop's webhook receiver. Node.js 20+, no packages.
//
//   $env:PAYSTREAM_WEBHOOK_SECRET = "whsec_..."   (PowerShell; Developers page, Show secret)
//   node examples/javascript/webhook-receiver.mjs
//
// It listens on http://localhost:9000/webhooks. For PayStream to reach it, start PayStream
// with WEBHOOK_LOCAL_HOSTS=localhost:9000 (development only).

import { createHmac, timingSafeEqual } from "node:crypto";
import { createServer } from "node:http";
import { pathToFileURL } from "node:url";

const MAX_AGE_SECONDS = 300;
const MAX_BODY_BYTES = 100_000;

/** Checks the signature over the exact bytes received, and that it is recent. */
export function isGenuine(secret, body, header = "", now = Date.now() / 1000) {
  const parts = Object.fromEntries(header.split(",").map((p) => p.split("=", 2)));
  if (!/^\d+$/.test(parts.t ?? "") || !/^[0-9a-f]{64}$/.test(parts.v1 ?? "")) return false;
  if (Math.abs(now - Number(parts.t)) > MAX_AGE_SECONDS) return false;
  const expected = createHmac("sha256", secret).update(`${parts.t}.`).update(body).digest();
  return timingSafeEqual(expected, Buffer.from(parts.v1, "hex"));
}

const handled = new Set(); // a real shop keeps this in its database

async function receive(req, res) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY_BYTES) return res.writeHead(413).end();
    chunks.push(chunk);
  }
  const body = Buffer.concat(chunks);
  if (!isGenuine(process.env.PAYSTREAM_WEBHOOK_SECRET, body, req.headers["paystream-signature"])) {
    console.log("Refused: bad signature");
    return res.writeHead(400).end();
  }
  const event = JSON.parse(body);
  if (handled.has(event.id)) {
    console.log("Already handled", event.id); // PayStream may send an event more than once
  } else {
    handled.add(event.id);
    console.log(event.type, event.data);
    // Ship the order on payment.completed, undo it on payment.refunded ...
  }
  res.writeHead(200).end();
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  if (!process.env.PAYSTREAM_WEBHOOK_SECRET) {
    console.error("Set PAYSTREAM_WEBHOOK_SECRET first (Developers page, Show secret).");
    process.exit(1);
  }
  createServer((req, res) => {
    receive(req, res).catch(() => res.headersSent || res.writeHead(500).end());
  }).listen(9000, "localhost", () => console.log("Listening on http://localhost:9000/webhooks"));
}

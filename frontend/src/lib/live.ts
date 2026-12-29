import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { toast } from "sonner";
import { api } from "./api";
import { invalidateMoney, keys } from "./queries";
import type { AppNotification } from "./types";

type Message = { type: "hello"; unread: number } | { type: "notification"; notification: AppNotification };

/**
 * Keeps a WebSocket open while someone is signed in. Each new notification shows a toast
 * and refreshes what it affects; the message itself never carries a balance, so the
 * screens refetch through the normal API.
 *
 * The socket opens with a single-use ticket (an access token in a URL would end up in
 * logs), and reconnects with backoff when it drops.
 */
export function useLiveNotifications(enabled: boolean) {
  const client = useQueryClient();
  useEffect(() => {
    if (!enabled) return;
    let socket: WebSocket | null = null;
    let stopped = false;
    let failures = 0;
    let timer: number | undefined;

    const reconnect = () => {
      if (stopped) return;
      failures += 1;
      timer = window.setTimeout(connect, Math.min(30_000, 1_000 * 2 ** failures));
    };

    async function connect() {
      try {
        const { ticket } = await api<{ ticket: string }>("/api/v1/notifications/ws-ticket", { method: "POST" });
        if (stopped) return;
        const scheme = window.location.protocol === "https:" ? "wss" : "ws";
        socket = new WebSocket(`${scheme}://${window.location.host}/api/v1/notifications/ws?ticket=${encodeURIComponent(ticket)}`);
        socket.onopen = () => {
          failures = 0;
        };
        socket.onmessage = (event) => {
          if (typeof event.data !== "string" || event.data === "pong") return;
          const message = JSON.parse(event.data) as Message;
          if (message.type === "hello") {
            client.setQueryData(keys.unread, { unread: message.unread });
          } else if (message.type === "notification") {
            const n = message.notification;
            toast(n.title, { description: n.body });
            void (n.transaction_id
              ? invalidateMoney(client)
              : Promise.all([client.invalidateQueries({ queryKey: keys.unread }), client.invalidateQueries({ queryKey: ["notifications"] })]));
          }
        };
        socket.onclose = reconnect;
      } catch {
        reconnect(); // signed out meanwhile, or the server is restarting
      }
    }

    // Some proxies close quiet sockets; a ping every 25 seconds keeps this one open.
    const ping = window.setInterval(() => {
      if (socket?.readyState === WebSocket.OPEN) socket.send("ping");
    }, 25_000);
    void connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      window.clearInterval(ping);
      if (socket) {
        socket.onclose = null;
        socket.close();
      }
    };
  }, [enabled, client]);
}

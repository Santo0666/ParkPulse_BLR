/**
 * ParkPulse BLR — Auto-Reconnecting WebSocket Client (WS /ws/slots)
 */

const RECONNECT_DELAYS_MS = [1000, 2000, 3500, 5000];

/**
 * Connect to /ws/slots with automatic exponential backoff reconnection.
 * Returns a handle with close() for clean teardown if needed.
 */
export function connectSlotsWebSocket({ onMessage, onStatusChange }) {
  let socket = null;
  let attempt = 0;
  let reconnectTimer = null;
  let closedByCaller = false;

  const notifyStatus = (status) => {
    if (typeof onStatusChange === "function") {
      onStatusChange(status);
    }
  };

  const scheduleReconnect = () => {
    if (closedByCaller || reconnectTimer !== null) {
      return;
    }
    const delay =
      RECONNECT_DELAYS_MS[Math.min(attempt, RECONNECT_DELAYS_MS.length - 1)];
    attempt += 1;
    notifyStatus("reconnecting");
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      openSocket();
    }, delay);
  };

  const openSocket = () => {
    if (closedByCaller) {
      return;
    }

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/ws/slots`;

    try {
      socket = new WebSocket(wsUrl);
    } catch {
      scheduleReconnect();
      return;
    }

    socket.addEventListener("open", () => {
      attempt = 0;
      notifyStatus("live");
    });

    socket.addEventListener("message", (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (typeof onMessage === "function") {
          onMessage(payload);
        }
      } catch {
        // Ignore malformed payloads without crashing the dashboard.
      }
    });

    socket.addEventListener("close", () => {
      socket = null;
      if (!closedByCaller) {
        scheduleReconnect();
      }
    });

    socket.addEventListener("error", () => {
      if (socket && socket.readyState === WebSocket.OPEN) {
        socket.close();
      }
    });
  };

  openSocket();

  return {
    close() {
      closedByCaller = true;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (socket) {
        socket.close();
        socket = null;
      }
    },
  };
}

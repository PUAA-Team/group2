// Vue production routes use the same cookie/session and cursor as the HTTP fallback.
const TERMINAL = new Set(["succeeded", "failed", "cancelled", "stopped"]);

export function mergeTrainingEvents(a, b) {
  return [...new Map([...a, ...b].map(event => [event.seq, event])).values()].sort((x, y) => x.seq - y.seq);
}

export function openTrainingStream({ workspaceId, jobId, getCursor, onOnline, onFrame,
  origin = globalThis.location?.origin, open = url => new WebSocket(url),
  later = (fn, ms) => setTimeout(fn, ms), stopTimer = handle => clearTimeout(handle) }) {
  let closed = false, finished = false, timer, attempt = 0, socket;
  const reconnect = () => {
    if (!closed && !finished) timer = later(connect, Math.min(1000 * 2 ** attempt++, 15000));
  };

  function connect() {
    if (closed || !origin || finished) return;
    const url = new URL(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/jobs/${encodeURIComponent(jobId)}/monitor`, origin);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    url.searchParams.set("after", String(getCursor()));
    let connection;
    try { connection = open(url); }
    catch { reconnect(); return; }
    socket = connection;
    connection.onmessage = ({ data }) => {
      if (closed || connection !== socket) return;
      let frame;
      try { frame = JSON.parse(data); }
      catch { return; }
      if (frame.type !== "training" || !Array.isArray(frame.events) || !Number.isInteger(frame.revision)) return;
      attempt = 0;
      onOnline(true);
      onFrame(frame);
      if (TERMINAL.has(frame.status) && frame.events.length < 200) finished = true;
    };
    connection.onclose = ({ code }) => {
      if (closed || connection !== socket) return;
      onOnline(false);
      if (code !== 1000 && code !== 1008) reconnect();
    };
  }
  connect();
  return () => {
    closed = true;
    if (timer !== undefined) stopTimer(timer);
    socket?.close();
  };
}

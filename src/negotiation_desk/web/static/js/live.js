// Talks to the desk on this computer.

export async function get(path) {
  return answerOf(await fetch(path));
}

export async function post(path, body = {}) {
  return answerOf(await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }));
}

async function answerOf(response) {
  const data = await response.json().catch(() => null);
  if (response.ok) return data;
  const detail = data?.detail;
  throw new Error(Array.isArray(detail) ? detail.map((d) => d.msg).join(". ") : detail ?? "The desk did not answer.");
}

/** Follows a run. The browser reconnects on its own and says what it has already seen. */
export function follow(runId, onEvent, onConnection) {
  const source = new EventSource(`api/runs/${runId}/events`);
  source.onopen = () => onConnection(true);
  source.onerror = () => onConnection(false);
  source.onmessage = ({ data }) => {
    const event = JSON.parse(data);
    onEvent(event);
    if (event.type === "finished") source.close();
  };
  return () => source.close();
}

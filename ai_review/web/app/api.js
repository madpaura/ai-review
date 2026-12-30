// Talks to the ai-review server. Every call resolves to its data, or throws an Error that can be shown.

let onSignedOut = () => {};

/** Sets what to do when the server no longer knows who is asking. */
export const whenSignedOut = (callback) => (onSignedOut = callback);

export const api = {
  get: (path) => request("GET", path),
  post: (path, body) => request("POST", path, body),
  put: (path, body) => request("PUT", path, body),
  patch: (path, body) => request("PATCH", path, body),
  delete: (path) => request("DELETE", path),
};

async function request(method, path, body) {
  const isUpload = body instanceof FormData;
  // The server refuses requests without the first header, so another website cannot send any.
  const headers = { "X-AI-Review": "1" };
  if (body && !isUpload) headers["Content-Type"] = "application/json";

  let response;
  try {
    response = await fetch("/api" + path, {
      method,
      headers,
      body: body && !isUpload ? JSON.stringify(body) : body,
    });
  } catch {
    throw new Error("The ai-review server does not answer. Check that it is running.");
  }

  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/login") {
    onSignedOut();
    throw new Error("Sign in first.");
  }
  if (!response.ok) throw new Error(errorText(data.detail) || `Error ${response.status}`);
  return data;
}

/** A sentence from the server, or a list with a problem for each field. */
function errorText(detail) {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return "";
  return detail.map((problem) => `${problem.loc?.at(-1)}: ${problem.msg}`).join("; ");
}

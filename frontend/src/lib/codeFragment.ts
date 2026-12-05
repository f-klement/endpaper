/**
 * The code a patron's link carries in its fragment, `#code=...`, or "".
 *
 * Shared by the invite's page and the reset's, whose links the server words
 * alike (`patron_access.code_link`). The fragment because a browser never
 * sends it, so no server or proxy log keeps the code.
 */
export function codeInFragment(hash: string): string {
  const found = /^#?code=([^&]*)$/.exec(hash);
  if (found === null) return "";
  try {
    return decodeURIComponent(found[1] ?? "").trim();
  } catch {
    return "";
  }
}

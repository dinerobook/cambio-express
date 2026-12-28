/** What a login signs in with, each name once: a login made today has
 *  its email as its username. `above` is what the row already says over
 *  this line: a person with no name typed shows as the username there. */
export function signInNames(
  login: { username: string; email?: string | null }, above = "",
): string {
  const said = new Set<string>();
  if (above === login.username) said.add(above.trim().toLowerCase());
  return [login.username, login.email ?? ""].filter((name) => {
    const key = name.trim().toLowerCase();
    if (!key || said.has(key)) return false;
    said.add(key);
    return true;
  }).join(" · ");
}

// Works out which addresses the API accepts in LAN mode.

/**
 * Returns the API settings that let pages opened at the LAN address, the shared name, or localhost use the API.
 * Browsers lowercase host names and drop default ports, so the values are normalized the same way.
 */
export function lanApiEnv({ lanHost, shareHost, webPort }) {
  const pages = [lanHost, shareHost, "localhost", "127.0.0.1"].map((host) => new URL(`http://${host}:${webPort}`));
  return {
    GREEN_CARD_PACKET_ALLOWED_HOSTS: JSON.stringify([...new Set(pages.map((page) => page.hostname))]),
    GREEN_CARD_PACKET_CORS_ORIGINS: JSON.stringify([...new Set(pages.map((page) => page.origin))]),
  };
}

// Passes every request on this address to the hub, marked as an app request. Nothing else lives here.
export default {
  fetch(req, env) {
    const u = new URL(req.url);
    return env.HUB.get(env.HUB.idFromName("main")).fetch(new Request(`https://apps.hub${u.pathname}${u.search}`, req));
  },
};

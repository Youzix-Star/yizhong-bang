// 一中帮 · 云笺 OAuth 回调 Worker
// /oauth/start?next=https://bang.youzix.top/... → 302 授权
// /oauth/callback?code&state → 换 token → 302 回 next?token=..&name=..

const enc = new TextEncoder();

function b64url(bytes) {
  let s = btoa(String.fromCharCode(...new Uint8Array(bytes)));
  return s.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}
function unb64url(str) {
  const s = str.replace(/-/g, '+').replace(/_/g, '/');
  const pad = s + '='.repeat((4 - (s.length % 4)) % 4);
  return Uint8Array.from(atob(pad), (c) => c.charCodeAt(0));
}
async function hmac(secret, data) {
  const key = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', key, enc.encode(data)));
}
function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), { status, headers: { 'content-type': 'application/json; charset=utf-8' } });
}
function redirect(url) {
  return new Response(null, { status: 302, headers: { location: url } });
}
function allowedNext(next) {
  try {
    const u = new URL(next);
    return u.protocol === 'https:' && (u.hostname === 'youzix.top' || u.hostname.endsWith('.youzix.top'));
  } catch {
    return false;
  }
}
async function makeState(secret, next) {
  const payload = btoa(JSON.stringify({ next, ts: Date.now() }));
  const sig = b64url(await hmac(secret, payload));
  return b64url(enc.encode(payload)) + '.' + sig;
}
async function readState(secret, state) {
  if (!state || !state.includes('.')) return null;
  const [p, sig] = state.split('.');
  const payload = new TextDecoder().decode(unb64url(p));
  const expect = b64url(await hmac(secret, payload));
  if (expect !== sig) return null;
  try {
    const data = JSON.parse(atob(payload));
    if (!data.next || Date.now() - data.ts > 10 * 60 * 1000) return null;
    return data;
  } catch {
    return null;
  }
}

async function start(url, env) {
  if (!env.OAUTH_CLIENT_ID || !env.OAUTH_CLIENT_SECRET) {
    return json({ error: 'oauth_disabled', message: 'Worker 尚未配置云笺 OAuth 凭证' }, 503);
  }
  const next = url.searchParams.get('next') || 'https://bang.youzix.top/';
  if (!allowedNext(next)) return json({ error: 'bad_next' }, 400);
  const state = await makeState(env.STATE_SECRET, next);
  const q = new URLSearchParams({
    client_id: env.OAUTH_CLIENT_ID,
    redirect_uri: env.OAUTH_REDIRECT,
    response_type: 'code',
    scope: 'profile email',
    state,
  });
  return redirect(`${env.OAUTH_BASE}/oauth/authorize.php?${q.toString()}`);
}

async function callback(url, env) {
  const state = await readState(env.STATE_SECRET, url.searchParams.get('state') || '');
  if (!state) return json({ error: 'bad_state', message: 'state 校验失败' }, 400);
  const code = url.searchParams.get('code');
  if (!code) return json({ error: 'denied', message: '用户取消了授权' }, 400);
  try {
    const body = new URLSearchParams({
      grant_type: 'authorization_code',
      code,
      redirect_uri: env.OAUTH_REDIRECT,
      client_id: env.OAUTH_CLIENT_ID,
      client_secret: env.OAUTH_CLIENT_SECRET,
    });
    const tokenResp = await fetch(`${env.OAUTH_BASE}/oauth/token.php`, { method: 'POST', body });
    const tokens = await tokenResp.json();
    if (!tokenResp.ok || !tokens.access_token) throw new Error(JSON.stringify(tokens).slice(0, 200));
    const userResp = await fetch(`${env.OAUTH_BASE}/oauth/userinfo.php`, {
      headers: { authorization: `Bearer ${tokens.access_token}` },
    });
    const user = await userResp.json();
    if (!userResp.ok || !user.sub) throw new Error('userinfo failed');
    const name = user.username || user.nickname || '云笺用户';
    const next = new URL(state.next);
    next.searchParams.set('token', tokens.access_token);
    next.searchParams.set('name', name);
    return redirect(next.toString());
  } catch (e) {
    return json({ error: 'oauth_failed', message: String(e).slice(0, 200) }, 502);
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/health') return json({ ok: true });
    if (url.pathname === '/oauth/start') return start(url, env);
    if (url.pathname === '/oauth/callback') return callback(url, env);
    return new Response('Not found', { status: 404 });
  },
};

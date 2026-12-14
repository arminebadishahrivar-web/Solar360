/**
 * Runtime proxy to the FastAPI backend.
 *
 * A next.config rewrite would be simpler, but with `output: standalone` the
 * rewrite destination is frozen at BUILD time -- so changing API_URL in your
 * .env would silently do nothing and the dashboard would keep calling
 * whatever host the image was built with. Proxying here reads the variable on
 * every request, so the same image works wherever you point it.
 *
 * Streams the body through rather than buffering, so /api/stream (server-sent
 * events) stays live instead of hanging until the response completes.
 */

const API = () => process.env.API_URL || 'http://api:8000';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

async function proxy(req: Request, path: string[]): Promise<Response> {
  const url = new URL(req.url);
  const target = `${API()}/api/${path.join('/')}${url.search}`;

  const headers = new Headers();
  for (const k of ['accept', 'content-type', 'cache-control']) {
    const v = req.headers.get(k);
    if (v) headers.set(k, v);
  }

  try {
    const upstream = await fetch(target, {
      method: req.method,
      headers,
      body: req.method === 'GET' || req.method === 'HEAD'
        ? undefined : await req.arrayBuffer(),
      // No timeout: /api/stream is a long-lived SSE connection.
      cache: 'no-store',
      redirect: 'manual',
    });

    const out = new Headers();
    for (const k of ['content-type', 'cache-control']) {
      const v = upstream.headers.get(k);
      if (v) out.set(k, v);
    }
    out.set('x-accel-buffering', 'no');

    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: out,
    });
  } catch (e) {
    return Response.json(
      {
        error: 'api_unreachable',
        detail: `Could not reach the API at ${API()}. ` +
                `Check that the api service is running, and that API_URL is ` +
                `correct for where the web container runs.`,
        cause: (e as Error).message,
      },
      { status: 503 });
  }
}

type Ctx = { params: Promise<{ path: string[] }> };

export async function GET(req: Request, ctx: Ctx) {
  return proxy(req, (await ctx.params).path);
}
export async function POST(req: Request, ctx: Ctx) {
  return proxy(req, (await ctx.params).path);
}

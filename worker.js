export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    // If it's an API request, proxy it to Yandex Serverless Container
    if (url.pathname.startsWith('/api/')) {
      const targetUrl = new URL(url.pathname + url.search, 'https://bba7jtg8upmdahkhj30u.containers.yandexcloud.net');
      
      const headers = new Headers(request.headers);
      
      const requestInit = {
        method: request.method,
        headers: headers,
        redirect: 'manual'
      };

      if (request.method !== 'GET' && request.method !== 'HEAD') {
        requestInit.body = request.body;
      }

      const proxyReq = new Request(targetUrl, requestInit);
      
      try {
        return await fetch(proxyReq);
      } catch (err) {
        return new Response(`Proxy Error: ${err.message}`, { status: 502 });
      }
    }

    // Otherwise, serve static files from the build assets
    if (env.ASSETS) {
      return env.ASSETS.fetch(request);
    }

    return new Response("Not Found", { status: 404 });
  }
};

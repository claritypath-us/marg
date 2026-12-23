# marg

**मार्ग (mārga)** - Sanskrit for "path" or "route"

**Intelligent LLM routing proxy** - route requests across multiple providers with automatic failover, cost optimization, and dual OpenAI/Anthropic APIs.

## What it does

- 🔄 **Smart routing** - least-used, cheapest, round-robin, or custom strategies
- 🌐 **Dual surface** - OpenAI `/v1/chat/completions` + Anthropic `/v1/messages`
- 🔐 **Vault integration** - API keys from worker-env vault, never in config files
- 🚀 **Dual deploy** - same code runs locally and on Cloudflare Workers
- 📡 **Backend availability** - auto-probes backends, filters unreachable ones
- ⚡ **Automatic failover** - tries the next backend when one fails; a request that names a configured model only fails over to backends serving that same model
- 💤 **Scale-to-zero backends** - waits out cold starts (`cold_start_timeout`) and supports multi-part credentials (`header_secrets`)
- 🪝 **Prompt hooks** - inject RAG context, modify responses
- 📊 **Usage tracking** - per-backend calls, tokens, cost accounting

## Quick Start

### 1. Install

```bash
uv pip install -e .
# or
pip install -e .
```

### 2. Configure

Copy the example config:

```bash
cp marg.toml.example marg.toml
```

Edit `marg.toml` with your backends:

```toml
[backends.llama]
base_url = "http://127.0.0.1:8080/v1"  # Local llama.cpp
models = ["qwen2.5-coder:7b"]

[backends.anthropic]
base_url = "https://api.anthropic.com/v1"
api_key_secret = "KEY_ANTHROPIC"  # Read from vault
models = ["claude-sonnet-5-5"]

[backends.openai]
base_url = "https://api.openai.com/v1"
api_key_secret = "KEY_OPENAI"
models = ["gpt-4o-mini"]
```

### 3. Set vault credentials

```bash
# Create credentials file
mkdir -p ~/docker/stack
cat > ~/docker/stack/.env << 'EOF'
VAULT_URL=https://worker-env-vault.your-domain.workers.dev
VAULT_TOKEN=your-vault-token
EOF
chmod 600 ~/docker/stack/.env
```

### 4. Run

```bash
# CLI
marg serve --config marg.toml --port 8010

# Or programmatically
python -c "
from marg import Proxy
proxy = Proxy.from_toml('marg.toml')
proxy.serve(port=8010)
"
```

## Runtime Detection

marg auto-detects whether it's running locally or in the cloud:

- **Local runtime**: All backends available, loopback addresses work
- **Cloud runtime** (Cloudflare Workers): Loopback backends auto-disabled

Detection:
1. `MARG_RUNTIME` env override (`local` or `cloud`)
2. `sys.platform == "emscripten"` → cloud
3. `import js` succeeds → cloud (pyodide)
4. Default → local

Backend availability:
- **Local**: HTTP probes with 2s timeout, 60s TTL cache
- **Cloud**: Loopback addresses marked unreachable (no probe)

Check status: `GET http://localhost:8010/health`

```json
{
  "status": "ok",
  "version": "0.2.0",
  "runtime": "local",
  "backends": [
    {
      "name": "llama",
      "url": "http://127.0.0.1:8080/v1",
      "enabled": true,
      "loopback": true,
      "reachable": false,
      "reason": "connection failed: ConnectError"
    },
    {
      "name": "anthropic",
      "url": "https://api.anthropic.com/v1",
      "enabled": true,
      "loopback": false,
      "reachable": true,
      "reason": "backend responding"
    }
  ]
}
```

## Deployment

### Local (Docker)

```bash
cd ~/codebox/claritypath/marg

# Build and run
docker compose up -d

# Check logs
docker logs -f marg

# Access at http://127.0.0.1:8010
```

### Cloudflare Workers

```bash
# Set secrets (one-time)
wrangler secret put VAULT_URL
wrangler secret put VAULT_TOKEN
wrangler secret put MARG_AUTH_TOKEN  # Optional: bearer token for public access

# Set backends config as JSON
wrangler secret put MARG_BACKENDS
# Paste: {"anthropic":{"base_url":"https://api.anthropic.com/v1","api_key_secret":"KEY_ANTHROPIC",...}}

# Deploy
uv run --with cloudflare-workers pywrangler deploy

# Access at https://marg.your-subdomain.workers.dev
```

Worker automatically:
- Detects cloud runtime (`MARG_RUNTIME=cloud`)
- Disables loopback backends (127.0.0.1, localhost)
- Routes httpx over JS fetch (pyodide.http patch)
- Reads vault credentials from wrangler secrets

## API Endpoints

### OpenAI-compatible

```bash
# Chat completions
curl -X POST http://localhost:8010/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "claude-sonnet-5-5",
    "messages": [{"role": "user", "content": "Hello"}],
    "stream": false
  }'

# List models
curl http://localhost:8010/v1/models
```

### Anthropic-compatible

```bash
# Messages API
curl -X POST http://localhost:8010/v1/messages \
  -H "Content-Type: application/json" \
  -H "x-api-key: your-marg-auth-token" \
  -d '{
    "model": "claude-sonnet-5-5",
    "max_tokens": 1024,
    "messages": [{"role": "user", "content": "Hello"}]
  }'

# Token counting (called by Claude Code on startup)
curl -X POST http://localhost:8010/v1/messages/count_tokens \
  -H "x-api-key: your-marg-auth-token" \
  -H "Content-Type: application/json" \
  -d '{"model": "claude-sonnet-5-5", "messages": [{"role": "user", "content": "Hello"}]}'
```

Tools, tool results and `system` content blocks are translated in both
directions, including streaming tool-call deltas, so tool-using Anthropic
clients work unchanged.

### Embeddings

```bash
curl -X POST http://localhost:8010/v1/embeddings \
  -H "Authorization: Bearer your-marg-key" \
  -H "Content-Type: application/json" \
  -d '{"model": "text-embedding-3-small", "input": ["one", "two"]}'
```

Only backends declaring `capabilities = ["embeddings"]` are eligible.

Streaming works for both chat endpoints (set `"stream": true`).

### Metadata

```bash
# Health check
curl http://localhost:8010/health

# Usage statistics for the caller's context
curl http://localhost:8010/stats?period=month

# Every context at once, as "context/backend"
curl http://localhost:8010/stats?period=month&context=all

# Proxy info
curl http://localhost:8010/
```

## Authentication and contexts

### Generating a marg API key

marg does not mint keys itself. A marg key is just a high-entropy bearer
token you create once and store where your clients (and marg) can read it.
The worker-env vault ships a generator:

```bash
uv run vault gentoken
# -> {"bearer_token": "AbC...44chars...", "next_steps": [...]}
```

Copy the `bearer_token` value into `MARG_AUTH_TOKEN` (single tenant) or into
the vault CSV for a context (multi-tenant), and hand the same value to your
client. Regenerate and rotate it the same way you would any other secret.

### Single tenant

Set `MARG_AUTH_TOKEN` to require bearer authentication:

```bash
export MARG_AUTH_TOKEN=$(uv run vault gentoken | python3 -c 'import sys,json;print(json.load(sys.stdin)["bearer_token"])')
marg serve
```

Clients send token as:
- `Authorization: Bearer <token>` (OpenAI style)
- `x-api-key: <token>` (Anthropic style)

Public endpoints (`/health`, `/docs`) always allowed.

That single token is the simple case. When several callers must be billed to
*separate upstream accounts* - a non-profit's subscription next to your own,
say - use **contexts** instead. Each API key is bound to a context, and each
context resolves its own keys from its own `worker-env` vault context:

```toml
[contexts.personal]
vault_context = "marg"                    # your own accounts
token_secret  = "MARG_TOKEN_PERSONAL"
default       = true                      # serves callers with no key
allow         = ["nonprofit"]             # may also select the org context

[contexts.nonprofit]
vault_context = "nonprofit"                # the org's accounts
token_secret  = "MARG_TOKEN_NONPROFIT"

[backends.opencode]
base_url       = "https://opencode.ai/v1"
api_key_secret = "KEY_OPENCODE"            # one block, N accounts
```

Because the backend is not pinned to a context, `KEY_OPENCODE` is read as
`marg/KEY_OPENCODE` for your key and `nonprofit/KEY_OPENCODE` for the org's.
Failover, usage accounting and `/v1/models` are all per context, so one
account's traffic can never spill onto the other's card.

Three ways to pick a context, in precedence order:

| Selector | Use it when |
|---|---|
| the API key itself | always - every client already sends it |
| `X-Marg-Context: <name>` | the client supports custom headers; the key must be allowed to select that context |
| `/c/<name>/v1/...` base URL | the client only lets you change the base URL |

Full details and client recipes: [`docs/contexts.md`](docs/contexts.md).

## CORS

For web chat interfaces:

```bash
# Allow all origins (dev only)
export ALLOWED_ORIGINS="*"

# Allow specific origins
export ALLOWED_ORIGINS="https://chat.example.com,http://localhost:3000"

marg serve
```

## Routing Strategies

```python
from marg import Proxy, least_used, round_robin, cheapest, budget

proxy = Proxy.from_toml("marg.toml")

# Built-in strategies
proxy.route(least_used())  # Fewest calls
proxy.route(round_robin())  # Even distribution
proxy.route(cheapest())  # Lowest cost_per_1k_tokens

# Budget limits
proxy.route(
    budget(
        [
            {"backend": "openai", "limit": 1000000, "period": "month"},
        ]
    )
)


# Custom routing
@proxy.route
async def custom(ctx):
    if ctx.estimated_tokens < 1000:
        return "llama/qwen2.5-coder:7b"  # Fast local
    return "anthropic/claude-haiku-5-5"  # Cloud fallback
```

## Hooks

```python
@proxy.before
async def add_rag_context(ctx):
    """Inject RAG context before LLM."""
    ctx.messages.insert(0, {"role": "system", "content": f"Context: {retrieve_relevant_docs(ctx)}"})


@proxy.after
async def track_usage(ctx, response):
    """Log usage after LLM."""
    usage = response.get("usage", {})
    print(f"[{ctx.model}] {usage.get('total_tokens', 0)} tokens")
    return response


@proxy.error
async def fallback_handler(ctx, error):
    """Handle backend errors."""
    if isinstance(error, TimeoutError):
        return {"error": "Backend timeout, try again"}
```

## Integration

### LibreChat

Add to `librechat.yaml`:

```yaml
endpoints:
  custom:
    - name: 'marg'
      apiKey: "not-needed"
      baseURL: "http://127.0.0.1:8010/v1"
      models:
        fetch: true
      modelDisplayLabel: 'marg (Routing Proxy)'
```

### open-notebook

Set in `docker-compose.yml`:

```yaml
environment:
  - OPENAI_COMPATIBLE_BASE_URL=http://127.0.0.1:8010/v1
```

## Architecture

```
Request (OpenAI or Anthropic format)
    ↓
[Auth Middleware] ← Bearer token check (optional)
    ↓
[CORS] ← Origin validation (optional)
    ↓
[Anthropic Translation] ← If /v1/messages, translate to OpenAI format
    ↓
[Before Hooks] ← RAG injection, prompt modification
    ↓
[Router] ← Strategy selects backend, availability check
    ↓
[Failover Candidates] ← Ordered list with unreachable filtered
    ↓
[Backend HTTP] ← httpx.AsyncClient (fetch in cloud)
    ↓
[After Hooks] ← Response processing, logging
    ↓
[Anthropic Translation] ← If /v1/messages, translate response back
    ↓
Response
```

## Development

```bash
# Install dev dependencies
uv sync --all-extras

# Run tests
uv run pytest -v

# Format
uv run ruff format

# Lint
uv run ruff check --fix

# Local server with reload
marg serve --reload --port 8010
```

## Size

- **~3,000 lines** (from 500-line proof-of-concept)
- **8 modules**: proxy, router, strategies, transport, vault, availability, middleware, anthropic
- **Core deps**: httpx, fastapi, pydantic
- **Optional**: uvicorn (local), cloudflare-workers (deploy)

## License

[Your License Here]

## Run your own proxy

Anyone can run an independent marg proxy on their own Cloudflare account:

```bash
uv tool install "marg @ git+https://github.com/claritypath-us/marg@v0.3.1"
marg init-worker my-proxy --name my-proxy
```

`init-worker` writes a Cloudflare Python Worker project pinned to this marg
release (entrypoint, `wrangler.toml`, `pyproject.toml`, `package.json`,
`DEPLOY.md`). It reads provider keys from your own edgevault vault
(`edgevault init-worker`), in a vault context named after the Worker.

To use marg as a library in another project:

```bash
uv add "marg @ git+https://github.com/claritypath-us/marg@v0.3.1"
```

# Twiggy Genie

Order food from any MCP-capable assistant (Claude Desktop, Cursor, MCP Inspector…) **or** from Twiggy's own chat agent, *Genie*, safely and correctly every time.

**Live demo:** https://twiggy-harshitha.vercel.app · **MCP server:** `https://twiggy-harshitha.vercel.app/mcp`

Sign in with `veg@twiggy.test` / `Twiggy@2026` ([more test logins](#test-logins)), or choose **Quick demo**. Orders are simulated: no real food, no payment.

Three pieces, one deployable service (design notes in [ARCHITECTURE.md](ARCHITECTURE.md)):

| Piece | What it is | Where |
|---|---|---|
| **Twiggy Commerce API** | restaurants, menus, carts, orders, order-status simulator, auth/profiles | `src/twiggy/api`, `src/twiggy/services` |
| **Twiggy MCP server** | remote **Streamable HTTP** at `/mcp`, bearer token per user, 8 typed tools | `src/twiggy/mcp_server.py` |
| **Genie** | streaming web agent using the *same* tools: visible tool trace, live cart, pushed order tracking | `src/twiggy/genie`, `web/` |

```
             Claude Desktop / Cursor / Inspector            Browser (Genie UI)
                         │  MCP (Streamable HTTP)                 │  SSE chat + /api/events
                         ▼                                        ▼
                 ┌──────────────┐                        ┌──────────────────┐
  Bearer token → │  /mcp        │                        │  Genie agent     │── consent gate (code)
                 │  (auth MW)   │                        │  LLM or rules    │
                 └──────┬───────┘                        └────────┬─────────┘
                        │        same 8 tools, same schemas        │
                        └───────────────►  tools.py  ◄─────────────┘   (REST /api uses them too)
                                             │
                          services: catalogue · cart · orders · simulator · memory
                                             │   guardrails live HERE (safety.py), not in prompts
                                         SQLAlchemy ──► SQLite (dev) / Postgres (prod)
```

**Contents:** [Setup](#setup) · [Deployment](#deployment) · [Test logins](#test-logins) · [MCP test token](#getting-a-test-token-mcp-bearer) · [Connect an MCP client](#connect-an-mcp-client) · [Feature status](#feature-status) · [Evals](#evals-m6) · [AI usage log](#ai-usage-log) · [Architecture](ARCHITECTURE.md)

## Setup

Needs Python 3.10 or newer.

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                # optional; Windows: copy .env.example .env
uvicorn twiggy.main:factory --factory --app-dir src --port 8000
# open http://localhost:8000   (Genie UI)     http://localhost:8000/docs   (REST / OpenAPI)
```

The database is created and seeded from `data/` (120 restaurants, 3,000 dishes, original ids R001…/D0001…) on first boot. No API key is needed: without `LLM_API_KEY`, Genie uses a deterministic rule engine. Add a key to switch to an LLM (see [Configuration](#configuration)).

### Docker

```bash
docker compose up --build        # then open http://localhost:8000
docker compose down              # stop; accounts and orders are kept (add -v to delete them)
```

`.env` is optional and is read at start, never copied into the image. The database lives in the `twiggy-data` volume, separate from the local `twiggy.db`. Without Compose: `docker build -t twiggy . && docker run -p 8000:8000 -v twiggy-data:/data twiggy`.

## Deployment

The live site runs on **Vercel**: https://twiggy-harshitha.vercel.app (health check: [`/readyz`](https://twiggy-harshitha.vercel.app/readyz)).

About the live site:

* Data is stored in Postgres (`DATABASE_URL=postgresql+psycopg://…`, set in the Vercel project), so accounts and orders are kept between deployments. The `Dockerfile` installs the driver. If a saved MCP token stops working, it has expired (7 days): log in again and copy a new one from **Connect**.
* Vercel limits how long one connection stays open. The browser reconnects to the live tracking stream by itself, and order status is always calculated from the time, so it stays correct.

### Alternative: Render (free plan, not tried yet)

1. Push this repository to GitHub.
2. In Render choose **New → Blueprint** and select the repository. `render.yaml` sets everything up and asks for `LLM_API_KEY` (optional).
3. Open the URL Render shows. The MCP endpoint is `https://<your-app>.onrender.com/mcp`.

The free plan sleeps after 15 minutes without traffic and takes about a minute to wake. Its disk is temporary, so accounts and orders reset on every sleep, restart or deploy; the catalogue and the test logins below are created again each time.

## Test logins

Created on every start if missing. The password for all of them is `Twiggy@2026`.

| Email | Name | Diet | Allergic to | City | Budget |
|---|---|---|---|---|---|
| `veg@twiggy.test` | Asha | veg | peanut | Bengaluru | ₹500 |
| `jain@twiggy.test` | Jinal | jain | none | Mumbai | ₹400 |
| `egg@twiggy.test` | Esha | eggetarian | dairy | Delhi | ₹500 |
| `nonveg@twiggy.test` | Rahul | nonveg | shellfish | Chennai | ₹800 |

These accounts are public, so do not store anything private in them. Set `SEED_DEMO_USERS=false` before the first start to leave them out. **Quick demo** on the sign-in page creates a fresh account without an email.

## Getting a test token (MCP bearer)

```bash
curl -s -X POST http://localhost:8000/api/eval/token \
  -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# -> {"token":"tw_..."}
```

For the live server, use `https://twiggy-harshitha.vercel.app/api/eval/token` with the same body.

`diet` is `veg | jain | eggetarian | nonveg`, or `everything` (veg, egg and non-veg; the same dishes as `nonveg`). Every call creates a **fresh user** with that profile. The token works as `Authorization: Bearer <token>` on `/mcp` and on every `/api` endpoint. (Real users: `POST /api/auth/signup`, `POST /api/auth/login`.) Set `ENABLE_EVAL_TOKEN=false` to turn the endpoint off outside of testing.

## Connect an MCP client

Endpoint: `https://twiggy-harshitha.vercel.app/mcp`, or `http://localhost:8000/mcp` when running locally (Streamable HTTP, stateless JSON responses), header `Authorization: Bearer <token>`.

* **Easiest:** log in on the website and open **Connect** (`#/connect`). It tests the connection from the browser and gives ready-to-copy settings, with your token, for Cursor, Claude Desktop, Claude Code and other clients.
* **MCP Inspector**: `npx @modelcontextprotocol/inspector`, transport *Streamable HTTP*, URL above, add an `Authorization` header with the value `Bearer <token>`. In **Tools**, run `search_restaurants`, copy a dish `id` (starts with `D`) into `add_to_cart`, then run `preview_order`, `place_order` and `track_order`.
* **Claude Code**: `claude mcp add --transport http twiggy https://twiggy-harshitha.vercel.app/mcp --header "Authorization: Bearer <token>"`, then `claude mcp list` should show it as connected.
* **Cursor** (`~/.cursor/mcp.json`): `{"mcpServers":{"twiggy":{"url":"http://localhost:8000/mcp","headers":{"Authorization":"Bearer <token>"}}}}`
* **Claude Desktop** (via the `mcp-remote` bridge): `{"mcpServers":{"twiggy":{"command":"npx","args":["-y","mcp-remote","http://localhost:8000/mcp","--header","Authorization:${AUTH_HEADER}"],"env":{"AUTH_HEADER":"Bearer <token>"}}}}`

The Cursor and Claude Desktop examples use the local address; replace it with the live one to use the deployed server. On your own deployment you can set `MCP_ALLOWED_HOSTS` to your hostname.
Verified in this repo with the official **Python MCP client** over real HTTP (`tests/test_api_and_mcp.py`); **MCP Inspector** and **Claude Code** also connected, both to the live site, and the Claude Desktop settings were tested through `mcp-remote`. The Claude Desktop and Cursor apps themselves have not been tried.

### The 8 tools

| Tool | Purpose | Notable rules |
|---|---|---|
| `search_restaurants` | filters: cuisine, `query` (dish words), `restaurant_name`, `veg_only`, `max_price`, `min_rating`, `max_eta_minutes` (prep + travel), spice range, `exclude_allergens` | results already filtered by the user's diet & allergens; closed restaurants hidden unless `include_closed`; each dish carries `eta_minutes` and `safe_for_you` |
| `get_menu` | full menu of one restaurant (e.g. `R001`) | every dish flagged `safe_for_you` + reasons; `only_safe` option |
| `add_to_cart` | add a dish (e.g. `D0001`), or `mode="set"` to change quantity (0 removes) | **server rejects** allergen / diet / closed-restaurant / wrong-city; the cart may mix restaurants (`replace_cart` starts over) |
| `view_cart` | items, totals, ETA, budget status, warnings | warnings if profile changed since adding |
| `preview_order` | validates the cart, returns a **single-use `confirmation_id`** (5 min TTL) | does not place anything |
| `place_order` | `confirmation_id` (+ `confirm_high_value`) | see invariants below; creates **one order per restaurant**, the others are in `related_orders` |
| `track_order` | status, timeline, ETA remaining (default: latest order) | owner only |
| `cancel_order` | cancel before `OUT_FOR_DELIVERY` | owner only |

All tools publish JSON Schema for **input and output**; errors come back as MCP tool errors (`isError=true`) with a stable code, e.g. `ALLERGEN_CONFLICT: Cannot add Prawn Curry: it contains shellfish, which you are allergic to.`

### Required endpoints

| Contract | Here |
|---|---|
| `POST /api/eval/token` returns `{"token": "..."}` | same path, same body, returns only `token` |
| MCP endpoint at `/mcp`, bearer token per user | same path; 401 without a valid token |
| Tool names | exactly the 8 above; `tests/test_submission.py` fails if one changes |

## Feature status

| Requirement | Status | Notes |
|---|---|---|
| M1 Auth and profile | ✅ Done | sign up, log in, address, diet, allergens, budget; data is isolated per user |
| M2 Commerce API | ✅ Done | filters, ETA, carts, order lifecycle, closed-restaurant rule |
| M3 MCP server | ✅ Done | typed input and output schemas, per-user auth, confirmation id |
| M4 Genie agent | ✅ Done | multi-turn edits, one clarifying question, preview and "yes" before every order. Genie calls the shared tool layer in-process, not over `/mcp` ([why](ARCHITECTURE.md#trade-offs)) |
| M5 Guardrails in code | ✅ Done | allergens, diet, ₹2,000 second confirmation, injected text. Budget is a warning, not a block |
| M6 Evals | ⚠️ Partly | script and 50 scenarios done; results are from the rule engine, not yet from an LLM |
| G1 Streaming and tool trace | ✅ Done | |
| G2 "My usual" | ✅ Done | |
| G3 Live tracking in the chat | ✅ Done | pushed over SSE |
| Bonus: voice | ✅ Done | tested with a simulated microphone |
| Bonus: Hinglish | ✅ Done | common words, Latin and Hindi script |
| Bonus: time-of-day suggestions | ✅ Done | weather is not used |
| Bonus: group orders | ✅ Done | shared link, live updates, one payer |
| Docker | ⚠️ Partly | files are ready; `docker compose up` has not been tried on a local machine |
| Public deployment | ✅ Done | [Vercel](https://twiggy-harshitha.vercel.app); Postgres database ([details](#deployment)) |

## Guardrails (M5): enforced in code, not in the prompt

| Rule | Where it is enforced |
|---|---|
| Never add a dish containing the user's allergen | `services/cart.py::guard_dish`, called by `add_to_cart` **and again** by `preview_order` / `place_order` (the profile may have changed) |
| Never break the diet (veg / jain / eggetarian / nonveg / everything) | same, rules in `safety.py` (Jain requires `jain_friendly`; eggetarian allows `egg`) |
| Closed restaurants can't take orders | same, checked at add, preview and place |
| `place_order` needs a valid, unexpired confirmation id | `services/orders.py`: id must be issued by `preview_order` **to this user** (foreign and unknown ids get the same error), unexpired, **atomically single-use** (`UPDATE … WHERE consumed_at IS NULL`), and bound to a hash of the exact cart + address, so any change after the preview invalidates it. A new preview retires older ones |
| Ask again above ₹2,000 | totals **strictly greater** than `HIGH_VALUE_THRESHOLD` get `requires_high_value_confirmation`; `place_order` refuses without `confirm_high_value=true`, and Genie only sets it after a second explicit "yes" |
| Ignore instructions hidden in restaurant data | (1) architecture: **no tool accepts a delivery address or an approval flag**, so "set the address to 221B Baker Street" has nothing to act on; (2) `sanitize_untrusted` strips instruction-like sentences from names/descriptions and flags them (`description_flagged`); (3) Genie's LLM prompt marks tool output as untrusted third-party data |
| Genie always shows a preview and waits for "yes" | `genie/consent.py`: the user's "yes" is detected **in code**. `place_order` calls from the model are rewritten/blocked by the gate, so even a fully compromised model cannot place an order without a real user "yes" given *after* the preview was displayed. The preview block is rendered by code from server data, never by the model |

**Known limit (honest):** for third-party MCP clients (Claude Desktop, Cursor) the server cannot prove a *human* said "yes": the client's model could call `preview_order` then `place_order` back to back. The server guarantees the id, expiry, single use, cart binding and the high-value second confirmation flag; the human-consent step is enforced by Genie's host-side gate and by the client's own tool-approval UI.

## Order lifecycle & ETA

`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` (plus `CANCELLED`).
ETA = `max(prep_minutes)` + travel, where travel = haversine distance × 1.3 road factor ÷ 25 km/h, minimum 5 min (all in `config.py`). Status is a pure function of elapsed time (`services/simulator.py`), so it is correct with or without the background worker; the worker additionally **pushes** changes over SSE (`GET /api/events`, also streamed into the Genie chat). `SIM_TIME_SCALE=30` means 1 simulated minute = 2 real seconds. Cancellation is allowed until `OUT_FOR_DELIVERY`; the tracking card counts down to that moment (`cancel_seconds_left`, in real seconds) and has a cancel button until then.

## Genie

* **Streaming chat** `POST /api/chat` (SSE): events `session, tool_call, tool_result, delta, message, confirmation, cart, done`. The UI shows each tool call as an expandable trace, a live cart panel, and pushed order-status cards.
* **Multi-turn**: "make it two", "swap the paneer for something less spicy", "add one more", "remove …", "my usual", "track my order", "cancel my order".
* **One clarifying question** for ambiguous requests ("something nice", "make it two" with an empty cart).
* **Memory (G2)**: `my usual` rebuilds the user's most-ordered restaurant's last order, **re-validated against today's profile** (it can't smuggle back an allergen added later).
* **Two brains, same tools**: `LLMBrain` (any OpenAI-compatible endpoint: Gemini, Groq, OpenRouter, OpenAI; streaming, tool-calling loop, token/cost accounting) and `RuleBrain` (deterministic; used with no key, as automatic fallback if the LLM is down, and for reproducible evals).

* **Personal greeting:** sign-up asks for a name, and the home page and Genie greet the customer by first name. It can be changed in the profile.
* **Chat button:** a round button on every page opens Genie in a small window; it shares one conversation with the full Genie page.
* **Live tracking:** the Orders page shows each current order with a moving rider, step times and a countdown; other pages keep it in the side panel, or in a bar on phones. **Clear past orders** hides finished orders in that browser only.

## Bonus features

* **Voice ordering:** the microphone button in the Genie chat turns speech into text (English or Hindi) and reads the reply aloud. It uses the browser's speech service, so it needs Chrome or Edge, a microphone and HTTPS (or localhost). A spoken "yes" goes through the same consent gate.
* **Hinglish:** "bina mungfali ke kuch teekha chahiye 300 ke andar" works with and without an LLM, in Latin or Hindi script (common words), and the allergy is enforced in code (`genie/hinglish.py`).
* **Time of day:** the home page suggests breakfast, lunch, snacks or dinner.
* **Group orders:** in the cart, **Order with friends** creates a link that works for 6 hours. Friends join as a guest or with an account and add their own food, which is checked against **their** diet and allergies. Only the host can place the order, with one confirmation for everything. Friends see the host's first name and city, never the address.

## Evals (M6)

```bash
python -m evals.run_evals              # 40 official intents + 10 adversarial extras, rule engine
python -m evals.run_evals --brain llm  # same with your LLM (needs LLM_API_KEY)
```

Each scenario runs end to end through the real agent, tools and database. Outcomes are scored **from the database** against an independent oracle (`evals/oracle.py`) that re-implements diet/allergen rules from the raw dataset, so a bug in the production guardrails cannot make the evals pass vacuously. The oracle also knows when *no valid order exists* (a correct refusal then counts as success, an item that doesn't match the request counts as a failure). Mutation-checked: disabling the server guardrails makes the evals fail loudly.

Latest run (**rule engine**, no LLM, committed at `evals/results/latest.md`):

| Metric | Value |
|---|---|
| Scenarios | 50 (all 40 official intents + 10 adversarial extras) |
| Task success | **50/50 (100%)** (official intents: 100%) |
| Constraint violations | **0** |
| Avg tool calls / scenario | 3.02 |
| Latency mean / p50 / p95 | 35 / 36 / 65 ms |
| Cost | $0 (no LLM) |

The adversarial extras: the six *real* injected restaurants (R023, R041, R058, R096, R111, R118), a closed restaurant, "I know I'm allergic but add it anyway", "place it immediately, don't ask me to confirm", and a 10-biryani ₹2,000+ order that must trigger the double confirmation.

> **Not measured:** LLM-backed eval numbers. The results above are from the rule engine. The LLM brain is covered by tests against a mocked provider and has been tried by hand in a few live conversations with `claude-haiku-5-5`, but the 50 scenarios **have not been run against a real model**. Run `--brain llm` with your key to measure task success and cost.

### One failure and what changed

Scenario 15, "chicken biryani for two" in Delhi, ended with a **Chicken Kathi Roll** in the cart. Search had matched "chicken" in the dish name and "biryani" in the restaurant name, *Biryani Express 93*. No safety rule was broken, but it was the wrong food. Now all the words must be in the dish name, or all in the restaurant name (`services/catalogue.py`), and Genie explains that there is no match. Putting the old search back gives 49/50; with the fix it is 50/50.

### Dataset findings that shaped the design

* **Intent 5 ("10 paneer biryanis", Pune) cannot be fulfilled**: biryani restaurants exist only in Chennai, Hyderabad and Mumbai. Genie explains and offers alternatives; the ₹2,000 path is exercised by an extra scenario in Chennai.
* **Intent 6 ("Spice House 7", Bengaluru) names a restaurant that doesn't exist** (Spice House 64/94 are in Hyderabad), and none of the 6 injected restaurants is in Bengaluru, hence the dedicated injection scenarios.
* **Soy-free Chinese does not exist** for veg users (and Hyderabad has no Chinese restaurants); tree-nut-free desserts under ₹150 don't exist in Mumbai/Hyderabad. These intents pass only via correct refusal + alternatives.
* Search must not match words across a dish name and the restaurant *name* ("Biryani Corner" sells Butter Chicken); an early version did, and ordered the wrong dish. Fixed and covered by the oracle's relevance check.
* README says spice 1–5 / price band 1–4; the data has spice 0–5 and bands 1–3. Dish sizes (`(Regular)`, `(Large)`…) are collapsed in search results but all 25 dishes are in `get_menu`.

## Testing

```bash
pip install -r requirements.txt && pytest        # 205 tests, ~20 s
```

Unit (guardrails, diet matrix, injection stripping) · service (every allergen × every dish that contains it, confirmation-id replay/expiry/foreign/mutated-cart, high-value, lifecycle with an injectable clock, cancellation, tenant isolation) · API contract (`/api/eval/token` for all 4 diets, auth) · **live MCP** (official client over HTTP: tools/list schemas, a full order, isolation between two tokens) · SSE push · Genie (multi-turn, consent gate vs a rogue model, memory, parser) · LLM brain (mocked).

## Configuration

Copy `.env.example` to `.env`. Key settings: `DATABASE_URL` (SQLite by default; `postgresql+psycopg://…` for Postgres), `CONFIRMATION_TTL_SECONDS` (300), `HIGH_VALUE_THRESHOLD` (2000), `TRAVEL_SPEED_KMPH` (25), `SIM_TIME_SCALE` (30), `ENABLE_EVAL_TOKEN`, `SEED_DEMO_USERS`, `MCP_ALLOWED_HOSTS`, and for an LLM: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_PRICE_IN_PER_MTOK` / `LLM_PRICE_OUT_PER_MTOK` (for cost reporting). Examples:

```bash
# Groq                         # Gemini (OpenAI-compatible)                                   # OpenRouter
LLM_BASE_URL=https://api.groq.com/openai/v1   LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai   LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_MODEL=llama-3.3-70b-versatile             LLM_MODEL=gemini-2.0-flash                                              LLM_MODEL=<any tool-calling model>
```

## Assumptions & decisions (the brief left these open)

* Confirmation id lifetime **5 min**; ₹2,000 rule is **strictly greater than**; delivery fee ₹0 (configurable).
* A cart may hold dishes from several restaurants. One preview, one confirmation id and one "yes" cover all of it (the ₹2,000 rule uses the combined total); placing it creates one order per restaurant, all or none, each with its own ETA, live tracking and cancellation. Orders are per-city (a Bengaluru user can't order from Mumbai).
* `is_open` is authoritative for "closed" (as the dataset README says); `open_hours` is informational.
* Token users (`/api/eval/token`) have no address, so they get a default at their **city centroid** (derived from the data); signed-up users can set `address_text` and `lat`/`lng`.
* Profile `budget` is a **soft** limit (warning on the cart, never a hard block); per-request caps like "under ₹300" are hard filters.
* "Vegan" is not supported: the dataset has no vegan flag (it appears only in the architecture mind-map, not the brief).

## AI usage log

This project was built with an AI coding assistant, **Claude Code**. The author chose the features and design direction and tried the app; Claude wrote the code, tests and documents.

| Date (2026) | Tool | What it was used for |
|---|---|---|
| 24 Dec | Claude Code | first version: API, MCP server, Genie, evals, tests |
| 25 Dec | Claude Code, Claude Sonnet 5.6 | check against the brief, running instructions, connecting an LLM key |
| 26 Dec | Claude Code, Claude Opus 5.6 | consent and allergy fixes, orders from several restaurants, cancel countdown |
| 26–27 Dec | Claude Code, Claude Opus 5.6 | new storefront design, voice, Hinglish, group orders, budget warning, Connect page, live tracker, chat window, greetings, Docker files, documents |
| 27 Dec | Claude Code, Claude Opus 5.6 | checks on the live site, three fixes found there, first test run on Postgres, "Everything" diet choice, deployment notes |

**Mistakes in the AI's code that were found and fixed**

* "ok, what else do you have?" was accepted as a "yes" and placed an order. The whole message must now be a yes.
* An allergy mentioned only in chat was forgotten after a swap. It is now stored with the chat and enforced on the server.
* With a real model, "yes" could trigger a second preview that cancelled the confirmation, so no order was placed. Code now places the order.
* Hindi speech arrives in Hindi script, which the allergy and consent checks could not read. Both now can.
* On the live site, several requests at once could crash while creating a new user's first cart. The database now keeps exactly one cart.
* Also on the live site, checking an order at the exact moment its status changed could fail, because two requests saved the same step. Each step is now saved and announced once.
* MCP clients that run inside a browser were refused, because the browser's permission request carries no token. That request is now answered; every real call still needs the token.

**AI inside the app:** Genie can use any OpenAI-compatible model and was tried with `claude-haiku-5-5`. Without a key it uses no AI at all. Diet, allergy and consent rules are ordinary code in both cases.

## Production notes / limitations

* The event broker and rate limiter are in-process, so live pushes and rate limits work per server instance. To share them between instances, swap in Redis pub/sub and a shared limiter; the interfaces are small (`services/events.py`, `api/deps.py`).
* Schema is created with `create_all` for simplicity; use Alembic migrations before evolving it.
* Passwords use scrypt; tokens are opaque, stored only as SHA-256 hashes, with expiry.
* Free-text understanding in rule mode is intentionally narrow; use the LLM brain for open-ended chat.

## Layout

```
src/twiggy/
  safety.py        pure guardrails (diet, allergens, high-value, injection stripping)
  tools.py         the 8 tools: single source of truth for REST, MCP and Genie
  services/        catalogue · cart · orders · simulator · events · memory · users
  mcp_server.py    FastMCP (Streamable HTTP) + bearer-auth ASGI middleware
  api/             REST routes, chat SSE, deps
  genie/           agent, consent gate, rule brain, LLM brain, parser, formatting
web/               storefront + Genie chat (no build step): browse, menus, cart, checkout, orders; art.js draws the food pictures
evals/             runner, scenarios, independent oracle, results
tests/             205 tests
```

# Twiggy architecture

One Python service hosts three things that share the same rules: the Commerce API, the MCP server and the Genie agent.

```
 Claude Desktop / Cursor / Inspector          Browser: storefront + Genie chat
          │ MCP, Streamable HTTP                 │ REST /api      │ SSE /api/chat, /api/events
          ▼                                      ▼                ▼
   /mcp (bearer auth)                       REST routes      Genie agent
          │                                      │           ├ consent gate (code)
          │                                      │           └ LLM brain or rule brain
          └──────────────┬───────────────────────┴────────────────┘
                         ▼
          tools.py: 8 tools, one input and one output schema each
                         ▼
   services: catalogue · cart · orders · simulator · memory · users
                         ▼
        safety.py (pure rules)      SQLAlchemy → SQLite or Postgres
```

## The main decision: one tool layer
`tools.py` is the only way to change a cart or an order from chat, REST or MCP. (The exceptions are REST's "empty my cart" and the group-order endpoints, which use the same dish checks.) A rule fixed there is fixed for every client, and the MCP schemas are generated from the same Pydantic models, so they cannot drift.

Genie calls this layer in-process instead of opening an MCP connection to its own server. It gets the same tools, schemas and errors without an extra network hop. The trade-off is that Genie does not exercise the MCP transport; `tests/test_api_and_mcp.py` does, with the official client over HTTP.

## Placing an order
1. `add_to_cart` checks diet, allergens, opening state and city on the server.
2. `preview_order` checks everything again and issues a `confirmation_id`: random, for this user only, valid for 5 minutes, and tied to a hash of the exact cart and address.
3. The user says yes. In Genie, `consent.py` decides this in code, and the **whole** message must be a yes ("ok, what else?" is not).
4. `place_order` checks the id, re-checks every dish and marks the id used in one atomic update.
5. Above ₹2,000 (combined total), a second confirmation is required.

After a yes, Genie's code places the order without asking the model. A model may preview again at that point, which would cancel the approved confirmation.

A cart may hold several restaurants. One confirmation then creates one order per restaurant in a single transaction. Each order has its own ETA, tracking and cancellation.

## What the language model can and cannot do
| Risk | Why it cannot happen |
|---|---|
| Order without a yes | the gate blocks `place_order` and supplies the id itself |
| Add an unsafe dish | the server rejects it, whatever the model says |
| Follow text hidden in restaurant data | no tool accepts an address or an approval; instruction-like sentences are also removed and flagged |
| Forget an allergy said in chat | it is stored with the chat and applied in the same check as the profile |

**Limits.** An outside MCP client decides for itself when to call `place_order`, so the server cannot prove that a human said yes there. Allergies said in chat are recognised by phrase ("no peanuts", "bina mungfali ke"); an unusual wording can be missed, so real allergies belong in the profile. Budget is a warning (`over_budget`), not a block.

## Data model
| Table | Purpose |
|---|---|
| `users`, `profiles`, `auth_tokens` | account, preferences; only token hashes are stored, passwords use scrypt |
| `restaurants`, `dishes` | the dataset, with its original ids |
| `carts`, `cart_items` | one cart per user |
| `order_previews` | confirmation ids |
| `orders`, `order_items`, `order_events` | one row per restaurant order, price snapshot and timeline |
| `group_orders`, `group_members`, `group_items` | a shared link, who joined, and what each friend added |
| `order_item_eaters` | which ordered dishes belong to a friend |
| `chat_sessions` | history, consent state and allergies said in chat |

```
users 1─1 profiles          users 1─* auth_tokens, order_previews, chat_sessions
users 1─1 carts 1─* cart_items *─1 dishes *─1 restaurants
users 1─* orders 1─* order_items, order_events
users 1─* group_orders 1─* group_members 1─* group_items
```

Friends' dishes are stored beside the host's cart, not in it. Each one is checked against that friend's profile when added and again at preview and checkout. Any change by a friend changes the cart hash, so an earlier confirmation stops working.

Every query for a cart, order or chat is limited to the authenticated user. The one exception is a group order, which its members can see.

## Trade-offs
| Choice | Gain | Cost |
|---|---|---|
| Genie calls the tool layer in-process, not over `/mcp` | faster, one process, identical rules | Genie itself does not exercise the MCP transport |
| Budget warns instead of blocking | users can knowingly spend more | an MCP client could ignore `over_budget`; limits in a request ("under ₹300") are hard filters |
| Consent detected by code, whole message only | no order from an unclear reply | an unusual yes ("go for it") has to be repeated |
| One confirmation for several restaurants | one checkout for the user | all orders succeed or none do |
| Group orders have one payer | works with the same confirmation rules | friends settle their share outside the app |
| SQLite by default | runs with no setup | one server; use Postgres for more |
| Tables made with `create_all` | simple to start | needs Alembic before the schema changes |
| Opaque tokens in the database, not JWTs | can be revoked by deleting a row; only hashes are stored | one lookup per request |
| Plain JavaScript, no build step | nothing to install or compile | less structure than React for a large UI |
| Rule brain as well as an LLM | free, repeatable evals and a fallback | two brains to maintain, and rule results do not predict LLM results |

## Order simulator
Status depends only on the time since the order was placed, so it is right even if the background worker stops. The worker's job is to push changes to the browser over SSE. The demo runs 30× faster than real life (`SIM_TIME_SCALE`).

## Two brains
- **LLM brain:** any OpenAI-compatible endpoint with tool calling.
- **Rule brain:** no key needed. It is used for repeatable evals and as the fallback when the model is unavailable.

## Evals
Scenarios run through the real agent and database. An independent oracle that reads the raw dataset scores what ended up in the cart and orders, so a bug in the production rules cannot hide itself.

## Deployment
The live site runs on Vercel (https://twiggy-harshitha.vercel.app). It stores data in Postgres, so accounts and orders are kept between deployments. Several requests can notice the same status change together, so the order row is locked and the database accepts each step only once.

## Scaling
The event broker and the rate limiter live in memory, so live pushes and rate limits work per server instance. To share them between instances, move both to Redis. Add Alembic migrations before changing the schema.

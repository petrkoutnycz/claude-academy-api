# Distributed Systems in Practice: Sharding, Caching, Events, and Observability

## 1. Introduction

Distributed systems exist because a single machine eventually runs out of CPU, memory, disk, or patience. The moment an application outgrows one box — or needs to survive one box dying — it becomes distributed, whether or not the team planned for it. This brings a new set of problems that don't exist in a monolith running on a single host: partial failure, network latency and partition, data consistency across boundaries, and the sheer difficulty of understanding what actually happened when something goes wrong.

This document walks through four pillars that show up in almost every real-world distributed architecture:

1. **Database sharding** — how to split data across nodes when one database can no longer keep up.
2. **Redis caching** — how to absorb read load and reduce latency without rearchitecting the database.
3. **Event-driven architecture (EDA)** — how services communicate and stay loosely coupled at scale.
4. **Observability** — how to actually understand a system built from dozens of independently failing parts.

These four aren't independent topics — they compound. Sharding changes how caching keys are designed. Event-driven architecture changes what "consistency" even means. And none of it is operable without observability tying it together.

```
                    ┌─────────────────────────────────────────┐
                    │            Distributed System            │
                    │                                           │
   Client ───────▶  │  ┌────────┐   events   ┌────────┐        │
                    │  │Service A│──────────▶│Service B│        │
                    │  └───┬────┘            └───┬────┘        │
                    │      │                     │             │
                    │   ┌──▼──┐               ┌──▼──┐          │
                    │   │Redis│               │Shard│          │
                    │   │Cache│               │ DB  │          │
                    │   └─────┘               └─────┘          │
                    │                                           │
                    │   All of it wrapped in traces/metrics/logs│
                    └─────────────────────────────────────────┘
```

---

## 2. Database Sharding

### 2.1 Why shard at all

Vertical scaling (bigger box) and read replicas (more copies) both hit walls: a single primary can only take so much write throughput, and at some point the working set no longer fits in memory on any single machine you can reasonably buy. Sharding solves this by **horizontally partitioning data** — splitting rows across multiple independent database instances, each owning a subset of the keyspace.

The trade-off is real: you gain write throughput and reduce per-node data size, but you lose the ability to do cheap cross-shard joins, transactions, and global uniqueness constraints without extra machinery.

### 2.2 Sharding strategies

**Range-based sharding** — partition by a contiguous range of a key (e.g., customer IDs 1–1M on shard 1, 1M–2M on shard 2).

```
Shard A          Shard B          Shard C
[id 0-999]  [id 1000-1999]  [id 2000-2999]
```

- Pro: range scans within a shard are efficient; easy to reason about.
- Con: prone to hotspots — sequential IDs or time-based keys pile new writes onto one shard.

**Hash-based sharding** — apply a hash function to the shard key and mod by the number of shards.

```
shard_id = hash(customer_id) % N
```

- Pro: even distribution, no hotspots for well-distributed keys.
- Con: adding/removing shards forces a near-total remap of keys — every key's `% N` changes.

**Consistent hashing** — arrange shards and keys on a hash ring; each key belongs to the next shard clockwise on the ring.

```
              0
              │
      ┌───────┼───────┐
      │       │       │
  Shard D  ●key1   Shard A
      │               │
      │               │
  Shard C ───────── Shard B
              │
             key2 ●
```

- Pro: adding or removing a shard only remaps the keys adjacent to it on the ring (roughly `1/N` of all keys), not the whole dataset.
- Con: more implementation complexity; needs virtual nodes to avoid uneven ring distribution.

**Directory-based sharding** — a lookup service maps each key (or key range) to a shard explicitly.

- Pro: maximum flexibility — rebalance by moving entries in the directory, no algorithm constraints.
- Con: the directory itself becomes a critical, must-be-highly-available component and a potential bottleneck.

### 2.3 Choosing a shard key

The shard key decision is the single most consequential decision in a sharded system, and it's hard to change later. Good shard keys:

- Distribute load evenly (avoid monotonically increasing keys like auto-increment IDs or timestamps as the *sole* key).
- Align with your dominant query pattern — if 95% of queries filter by `tenant_id`, shard by `tenant_id` so those queries stay single-shard.
- Avoid needing frequent cross-shard transactions.

A common real-world pattern in multi-tenant SaaS: shard by `tenant_id`, and accept that any tenant analytics that span all tenants require a separate aggregation path (often via the event stream, see Section 4) rather than a live cross-shard query.

### 2.4 Rebalancing and hot shards

Even with consistent hashing, shards drift out of balance as some tenants or entities grow faster than others. Two mitigations:

- **Virtual nodes**: instead of each physical shard owning one arc on the hash ring, it owns many small arcs, which smooths out imbalance.
- **Shard splitting**: monitor per-shard size/QPS and split a shard once it crosses a threshold, migrating half its data to a new node. This is operationally the hardest part of sharding in practice — it requires either dual-writes during migration or a change-data-capture pipeline replaying writes to the new shard until cutover.

```
Before split:                After split:
┌────────────┐               ┌─────┐  ┌─────┐
│  Shard B    │      ──▶      │ B1  │  │ B2  │
│ (overloaded)│               │     │  │     │
└────────────┘               └─────┘  └─────┘
```

---

## 3. Redis Caching

### 3.1 Where Redis fits

Sharding solves the "too much data, too many writes" problem. Redis solves the "too many reads, and they're too slow" problem. Placed correctly, an in-memory cache absorbs the vast majority of read traffic, cutting p99 latency from tens of milliseconds (a database round trip) to sub-millisecond.

### 3.2 Caching patterns

**Cache-aside (lazy loading)** — the application checks the cache first; on a miss, it reads from the database and populates the cache.

```
Read path:
  App ──▶ Redis? ──miss──▶ DB ──▶ Redis.set() ──▶ App
           │
          hit
           │
           ▼
          App
```

- Simple, resilient to cache failures (fall through to DB), but the first request after eviction always pays full DB latency, and a burst of simultaneous misses on a hot key can cause a "thundering herd" against the database.

**Write-through** — writes go to the cache and the database together, synchronously, so the cache is never stale after a write.

**Write-behind (write-back)** — writes land in the cache immediately and are asynchronously flushed to the database. Lower write latency, but risk of data loss if Redis crashes before the flush.

**Read-through** — the cache itself is responsible for loading from the database on a miss (often implemented via a caching library or proxy), so the application only ever talks to the cache.

### 3.3 Invalidation and TTLs

"There are only two hard things in computer science: cache invalidation and naming things." The pragmatic approaches:

- **TTL-based expiry**: simplest, accept some staleness window. Fine for most read-heavy, eventually-consistent data.
- **Explicit invalidation on write**: the service that mutates data deletes (not updates) the corresponding cache key, so the next read repopulates it fresh. Deleting rather than updating avoids race conditions where a slow write overwrites a newer cache entry.
- **Event-driven invalidation**: in an event-driven architecture, a cache-invalidation consumer subscribes to domain events (`OrderUpdated`, `PriceChanged`) and evicts affected keys — this decouples invalidation logic from every writer and keeps caches fresh across services, not just the one that made the write.

### 3.4 Common failure modes

- **Thundering herd**: many clients miss the same hot key simultaneously and all hit the DB at once. Mitigate with request coalescing (a "singleflight" pattern) or a short-lived lock while one request repopulates the cache.
- **Cache stampede on expiry**: mitigate with jittered TTLs so keys don't all expire at the same moment.
- **Hot keys**: a single celebrity key (e.g., a viral product) can saturate a single Redis shard even though overall load is fine. Mitigate with local (in-process) caching layered in front of Redis for the hottest keys, or key sharding for that specific entity.
- **Cache as source of truth by accident**: teams sometimes let the cache silently become load-bearing for correctness (e.g., rate limiting counters with no durable backing). Be deliberate about which data is allowed to be lost on a Redis restart.

```
        ┌────────────────────────────┐
        │        Redis Cluster        │
        │  ┌──────┐ ┌──────┐ ┌──────┐ │
        │  │Shard 1│ │Shard 2│ │Shard 3│ │
        │  └──────┘ └──────┘ └──────┘ │
        └──────────────┬─────────────┘
                        │
              cache-aside reads/writes
                        │
        ┌───────────────▼───────────────┐
        │         Application tier        │
        └───────────────┬───────────────┘
                        │ miss / write-invalidate
        ┌───────────────▼───────────────┐
        │          Sharded database       │
        └────────────────────────────────┘
```

---

## 4. Event-Driven Architecture

### 4.1 Why events instead of direct calls

Synchronous request/response between services (REST/RPC) creates temporal coupling: the caller blocks until the callee responds, and if the callee is down, the caller fails too. Event-driven architecture decouples services in time — a producer emits an event and moves on; consumers process it whenever they're ready.

```
Synchronous (coupled):                Event-driven (decoupled):

Service A ──call──▶ Service B         Service A ──publish──▶ [Event Bus]
   │  (blocks,                                                    │
   │   fails if B down)                                    ┌──────┼──────┐
   ▼                                                        ▼      ▼      ▼
 Response                                                Svc B  Svc C  Svc D
                                                        (each consumes
                                                         independently,
                                                         at its own pace)
```

### 4.2 Core building blocks

- **Producers** publish events representing *facts that happened* — `OrderPlaced`, `PaymentCaptured` — not commands. This distinction matters: an event says "this occurred," while a command says "do this." Events are safe to have many consumers; commands imply a single owner.
- **Broker/bus** (Kafka, Azure Event Hubs, Azure Service Bus, RabbitMQ) durably stores and routes events, decoupling producer and consumer lifecycles.
- **Consumers** process events independently, often each owning their own read model or side effect (send an email, update a projection, invalidate a cache).
- **Schema** (often via CloudEvents envelope or a schema registry) gives producers and consumers a shared contract so they can evolve independently without breaking each other.

### 4.3 Delivery guarantees and idempotency

Almost every broker offers **at-least-once** delivery in practice — exactly-once is either unavailable or requires enough coordination overhead that most systems don't use it end-to-end. This means consumers *will* see duplicate events eventually (retries, rebalances, redeploys), so **idempotent consumers are not optional** — they're the mechanism that makes at-least-once behave like exactly-once from the business's perspective. Common approaches: dedupe by event ID against a processed-events table, or make the handler naturally idempotent (`SET status = 'shipped'` is idempotent; `balance += amount` is not).

### 4.4 Ordering and partitioning

Most brokers only guarantee ordering *within a partition*, not globally. The partition key should typically be the aggregate/entity ID (e.g., `order_id`) so all events for a given entity are strictly ordered, while different entities' events can be processed in parallel across partitions.

```
Topic: order-events (3 partitions, partitioned by order_id)

Partition 0: [Order1.Created][Order1.Paid][Order1.Shipped]
Partition 1: [Order2.Created][Order2.Cancelled]
Partition 2: [Order3.Created][Order3.Paid]
```

### 4.5 Sagas and eventual consistency

Once state is spread across services with no shared database, distributed transactions (2PC) are usually avoided in favor of the **saga pattern**: a sequence of local transactions, each publishing an event that triggers the next step, with explicit **compensating actions** if a later step fails.

```
OrderService        PaymentService       InventoryService
    │  OrderCreated       │                     │
    ├────────────────────▶│                     │
    │                     │ PaymentCaptured      │
    │                     ├────────────────────▶│
    │                     │                     │ StockReserved
    │◀────────────────────┴─────────────────────┤
    │  (happy path)

    If InventoryService fails to reserve stock:
    │                     │  PaymentFailed(compensate) │
    │◀────────────────────┤                     │
    │  → issue refund, mark order failed
```

This is also where Temporal.io-style workflow orchestration earns its keep: instead of hand-rolling saga state machines across brokers and retry logic, a durable workflow engine tracks the saga's progress, retries failed steps, and survives process crashes without losing state — trading some of the "pure" decoupling of choreography for the operability of centralized (but still fault-tolerant) orchestration.

---

## 5. Observability

### 5.1 Why it's non-negotiable at this scale

Once you have sharded data, a cache layer, and asynchronous events flowing between a dozen services, "where did this request go and why is it slow" stops being answerable by reading logs on one box. Observability — the ability to ask arbitrary questions about system behavior after the fact, without shipping new code — becomes the only way to operate the system.

The three pillars, and what each is actually good for:

- **Logs**: discrete events with context — best for "what exactly happened at this specific point."
- **Metrics**: aggregated numeric time series — best for "is the system healthy right now, and has it changed" (dashboards, alerting, SLOs).
- **Traces**: the causal chain of a single request as it crosses service boundaries — best for "where did the time go, and which hop failed."

```
Trace: checkout-request-8823
├─ Service A: handle_checkout      [====== 120ms ======]
│   ├─ Redis GET cart               [==2ms==]
│   ├─ Service B: reserve_stock         [======== 60ms ========]
│   │   └─ Shard DB: UPDATE inventory      [==== 45ms ====]
│   └─ publish OrderPlaced event    [=1ms=]
│
└─ (async, separate trace continuation)
    Service C: send_confirmation_email  [=== 200ms ===] (SMTP call)
```

### 5.2 OpenTelemetry as the common layer

OpenTelemetry (OTel) matters specifically because it decouples *instrumentation* from *backend*: services emit traces/metrics/logs through a vendor-neutral SDK and API, and the choice of backend (Coralogix, Jaeger, Grafana, Datadog, etc.) becomes a deployment/config detail rather than something baked into application code. Practically, this means:

- **Context propagation** across HTTP/messaging boundaries (trace ID + span ID carried in headers or message metadata) is what stitches a synchronous call into an asynchronous event chain into a single trace — without it, each hop looks like an unrelated, un-correlated event.
- **The Collector** sits between services and backends, doing batching, sampling, and routing — so services stay decoupled from the specific SaaS/OSS backend in use, and a rollout like a Coralogix migration doesn't require re-instrumenting every service.
- **Semantic conventions** standardize attribute names (`db.system`, `messaging.destination`, `http.status_code`) so dashboards and alerts work consistently across services written by different teams.

### 5.3 Observability in event-driven and sharded systems specifically

Two patterns that matter beyond "just add tracing":

- **Trace context through the broker**: the trace context has to be explicitly propagated in event metadata/headers (CloudEvents has a defined extension for this), or async processing becomes a black hole in your traces — you'll see the publish, then silence, then an unrelated-looking span when the consumer runs.
- **Per-shard and per-partition metrics**: aggregate dashboards hide hot-shard and hot-partition problems. Emitting metrics tagged by `shard_id` / `partition_id` (QPS, latency, lag) is what actually surfaces an imbalanced shard or a consumer falling behind on one partition — without it, average latency can look fine while one shard is on fire.

```
consumer_lag{topic="order-events", partition="0"} = 12
consumer_lag{topic="order-events", partition="1"} = 3
consumer_lag{topic="order-events", partition="2"} = 9840   ◀── problem
```

### 5.4 SLOs and alerting on the right thing

Alert on symptoms the user feels (error rate, latency SLO burn), not on internal implementation details (CPU%, queue depth) — the latter are useful for *diagnosing* an incident (which traces and per-component metrics are for), not for *detecting* one. A well-run system typically alerts on a small number of SLO-based signals and relies on traces/logs/detailed metrics purely for root-causing once paged.

---

## 6. Putting It Together

None of these four pieces is optional in isolation once a system reaches real scale — they reinforce each other:

- Sharding decisions constrain what your cache keys look like (per-shard vs. global) and what your events need to carry (enough context to route without a cross-shard lookup).
- Redis absorbs read load that would otherwise force premature or more aggressive sharding.
- Event-driven architecture is what lets a cache-invalidation consumer, an analytics pipeline, and a notification service all react to the same write without coupling to the writer or to each other.
- Observability, propagated consistently across synchronous calls *and* asynchronous events, is the only thing that makes the resulting system debuggable rather than a black box.

```
             ┌───────────────────────────────────────────┐
             │                                             │
             │   Sharding ──constrains──▶ Cache keys       │
             │      │                         │            │
             │      │                         │            │
             │  enables scale            reduces DB load    │
             │      │                         │            │
             │      ▼                         ▼            │
             │   Event bus ◀──invalidates── Redis           │
             │      │                                       │
             │      │  carries trace context                │
             │      ▼                                       │
             │  Observability (OTel: traces/metrics/logs)   │
             │      — ties every hop above into one story — │
             │                                             │
             └───────────────────────────────────────────┘
```

The common thread across all four: every one of them trades some simplicity for scale, and every one of them introduces a new failure mode that didn't exist in the simpler version. The job of a distributed systems engineer is less about picking the "right" pattern and more about knowing precisely which trade-off you're making, and building enough visibility into the system to know when that trade-off stops paying for itself.
# [Disaggregated Inference in Production: KV Routing, Speculative Batching, and Tail-Latency Math](https://youtu.be/xA1bC2dE3fG)

Disaggregating prompt prefill from token decode removes head-of-line stalls on long-context inference clusters, provided KV-cache transfer stays overlap-scheduled behind RDMA and speculative draft lengths adapt dynamically to live batch size.

## Guest & Context

Inference systems engineer Jordan Liu leads the high-throughput serving team behind a multi-tenant code-generation platform running thousands of H100 and H200 GPUs. In this talk, Liu unpacks a year of production traces explaining why textbook continuous batching collapses under mixed 32k-token repository prompts and how her team rebuilt their scheduler around disaggregated pools and tiered KV offloading.

## Core Takeaways

- Separating prefill and decode nodes cut p99 inter-token latency (ITL) from 118 ms to 24 ms whenever large 20k+ token repository prompts arrived alongside interactive chat requests.
- Prefix-cache-aware consistent hashing raised L1 HBM cache reuse from 31% to 74% for multi-turn coding agents, saving more compute than 8-bit KV quantization alone.
- Speculative decoding delivers a 2.1x speedup at batch size 1–8 but turns net-negative above batch size 48 because draft-verification matrix multiplies shift decode back into compute-bound territory.
- Offloading cold KV blocks to local NVMe requires 64-page aligned DMA transfers to avoid stalling CUDA stream synchronization in the main attention loop.
- Deterministic fault-injection replays caught three subtle KV-table leak bugs that only surfaced after 18 hours of rolling spot-node preemptions.

## [00:00](https://youtu.be/xA1bC2dE3fG?t=0) Why Co-Located Continuous Batching Breaks on 32k Prompts

Liu opens with latency histograms from a homogeneous vLLM-style cluster serving both 500-token autocomplete queries and 32k-token repository refactors. Even with chunked prefill enabled at 2,048-token slices, every incoming chunk forces compute-heavy GEMMs across all active decode sequences in the same step, spiking inter-token latency past 100 ms. Jump to the opening slides to see the step-time distribution overlay comparing idle vs. saturated prefill admission.

## [07:30](https://youtu.be/xA1bC2dE3fG?t=450) Disaggregated Prefill-Decode Over RoCEv2 and NVLink

At seven minutes in, Liu walks through the network topology separating compute-bound prefill pods from bandwidth-bound decode pods. Instead of waiting for an entire prompt's KV cache to finish generating before transferring, her team streams layer-by-layer KV tensors asynchronously over RoCEv2 as each transformer block completes. On 8-GPU NVLink domains this adds under 4 ms of handoff overhead, while cross-rack RoCEv2 requires careful traffic-class isolation so collective all-reduce traffic does not starve KV writes.

## [16:45](https://youtu.be/xA1bC2dE3fG?t=1005) Prefix-Cache Routing vs. Load Imbalance

Pure round-robin load balancing destroys KV prefix hits on multi-turn agent loops, whereas strict session pinning creates hot shards when one user launches 20 parallel subagents. Liu shows their bounded-load consistent hashing router: requests hash on the first 4,096 system-plus-repo tokens and spill to the second-best replica only when queue depth exceeds 1.4x cluster average. Check the segment around 16:45 for the ablation plot comparing hit rate against tail queue wait time.

## [28:10](https://youtu.be/xA1bC2dE3fG?t=1690) Speculative Decoding Limits Under Live Batch Sizes

Many teams benchmark speculative decoding at batch size 1 and assume the gains hold in production. Liu presents roofline measurements showing that on H200 GPUs, verifying 5 draft tokens pushes arithmetic intensity past the ridge point around batch size 48, turning extra draft passes into wasted FLOPs. Their router dynamically shrinks draft horizon `k` from 5 down to 1—or disables speculation completely—once live decode concurrency crosses 36 active requests.

## [39:20](https://youtu.be/xA1bC2dE3fG?t=2360) Tiered NVMe KV Offloading and Page-Table Fragmentation

To keep multi-minute agent pauses warm without burning HBM, Liu's team spills cold prefix blocks to local Gen5 NVMe arrays. Early prototypes suffered micro-stutters whenever fragmented 16-token KV pages triggered thousands of tiny I/O syscalls; grouping logical pages into contiguous 2 MB slab extents fixed throughput and isolated DMA completion queues onto dedicated CPU cores.

## [51:05](https://youtu.be/xA1bC2dE3fG?t=3065) Deterministic Fault Injection Before Custom Kernel Work

Liu closes with a sharp engineering rule: verify scheduler invariants under synthetic chaos before writing custom CUDA kernels. By recording production token arrivals and replaying them against a mock preemption harness, her team uncovered a silent page-table refcount leak during aborted requests that had evaded unit tests for months.

Need a full verbatim transcript or illustrated deep-dive edition? Explore [youtube-transcript-scraper-and-summary](https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary).

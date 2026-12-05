# Free hosting and compute candidates

Research checked 5 December 2026. This is a decision record, not a claim that any service has approved or provisioned compute for YAPSPAWN.

## Best genuine compute lead: is*hosting — Hosting for Good

Official page: https://ishosting.com/en-ca/for-good

- Offers a free VPS or dedicated server for 12 months, renewable annually while the project remains active.
- Eligibility: an open-source project with an OSI-approved licence, or a registered non-profit.
- Applications are reviewed on a rolling basis; active projects with clear infrastructure needs and a visible community are prioritised.
- The provider does not publish the VM specification, application success rate, or payment-card requirement on the programme page. Confirm all three before treating it as usable.
- YAPSPAWN currently has a private repository and no project licence. Do not make the repository public or choose a licence without the owner's explicit decision.

If approved with sufficient resources, this is the cleanest route to run the complete Docker stack: YAPSPAWN, PeakCut, PostgreSQL, Caddy/Coolify and persistent media storage.

## Useful free control-plane services, not PeakCut hosts

### Cloudflare Workers + D1

Official pricing: https://developers.cloudflare.com/workers/platform/pricing/

The Workers Free plan includes 100,000 requests/day and 10 ms CPU per invocation. D1 is included with 5 million rows read/day and 100,000 rows written/day. This can support a small control plane, webhook receiver or queue API, but cannot run FFmpeg, sherpa-onnx or PeakCut's long-lived Python server.

### GitHub Codespaces

Official billing: https://docs.github.com/en/billing/concepts/product-billing/github-codespaces

GitHub Free personal accounts include 120 core-hours and 15 GB-month storage. This is a temporary development or manual test environment, not a persistent host. If the included quota is exhausted and no payment method is on file, further usage is blocked.

### GitHub Actions

Official billing: https://docs.github.com/en/actions/concepts/billing-and-usage

Useful for CI, builds and short-lived batch experiments. Runners are ephemeral and have job limits; they are not an always-on API or media server. Keep any processing experiment within included usage and repository terms.

## Open-source project credits and grants

### Vercel Open Source Program

Official page: https://vercel.com/open-source-program

The current programme offers $3,600 in platform credits over three years to selected projects, but applications are currently closed. Vercel can host the PWA/API control plane; its function limits make it unsuitable as PeakCut's persistent FFmpeg worker.

### Netlify Open Source plan

Official page: https://www.netlify.com/open-source/

Qualifying actively maintained projects can receive 10,000 credits/month. The plan is explicitly non-commercial and best suited to sites, docs and project community pages, not PeakCut workers.

### Inference.net AI Compute Grants

Official page: https://inference.net/grants/

Offers up to $10,000 in compute to selected open-source AI projects. This is potentially relevant to YAPSPAWN's AI packaging/research layer, but it is not a general-purpose VPS offer and does not replace PeakCut's CPU, disk and persistent-server requirements.

## Not suitable as the primary media host

- SnapDeploy free containers: 512 MiB RAM, 0.25 vCPU, 100 container-hours/month, then sleep. Proprietary PaaS, not open-source infrastructure.
- Hostless free pool: 0.3 vCPU and 512 MiB RAM in its upcoming shared allowance. Proprietary PaaS, not open-source infrastructure.
- Render/Koyeb-style free web tiers: sleep, ephemeral storage or insufficient memory for persistent video processing.
- OpenStack, Apache CloudStack, Proxmox VE and OpenNebula: open-source infrastructure software, not free compute providers. They need a donated or paid physical server/VM.

## Recommendation

1. Keep YAPSPAWN portable and continue building its control plane.
2. Investigate the is*hosting grant first, but do not apply until the owner decides whether YAPSPAWN can be public under an OSI-approved licence.
3. In parallel, keep Cloudflare Workers/D1 as a possible lightweight control-plane alternative, not as the media engine.
4. Do not promise full automation or 24/7 clipping until a real host passes a single-video end-to-end test with persistent output storage.

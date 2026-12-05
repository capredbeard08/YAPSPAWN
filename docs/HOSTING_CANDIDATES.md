# Free hosting and compute candidates

Research checked 5 December 2026. This is a decision record, not a claim that any service has approved or provisioned compute for YAPSPAWN.

## Strongest sponsored-compute lead: is*hosting — Hosting for Good

Official page: https://ishosting.com/en-ca/for-good

- Offers a free VPS or dedicated server for 12 months, renewable annually while the project remains active.
- Eligibility requires an open-source project with an OSI-approved licence or a registered non-profit.
- Application review is required. The provider does not publish the VM specification, success rate or payment-card requirement on the programme page.
- YAPSPAWN currently has a private repository and no project licence. Do not make it public or choose a licence without the owner's explicit decision.
- Before applying, confirm in writing: no card/payment method, exact CPU/RAM/disk, renewal conditions and acceptable media workload.

## Control-plane options, not media-worker hosts

- **Cloudflare Workers + D1:** useful for lightweight APIs and webhooks; not suitable for long-running yt-dlp, FFmpeg or transcription jobs.
- **GitHub Codespaces:** temporary development/testing allowance; not persistent hosting.
- **GitHub Actions:** CI and short-lived tasks; not an always-on API or worker.
- **Vercel Open Source Program:** selected project credits may help the PWA/API, but serverless functions are not a persistent media worker; applications were reported closed at time of research.
- **Netlify Open Source plan:** useful for eligible project sites/docs, not a persistent media worker.
- **Inference.net AI Compute Grants:** potential AI inference support, not general-purpose VPS compute.

## Not suitable as the primary media worker

- Tiny free containers around 512 MiB RAM and fractional CPU cannot reliably run FFmpeg plus transcription.
- OpenStack, Apache CloudStack, Proxmox VE and OpenNebula are open-source infrastructure software, not free compute providers. They require donated or funded hardware.
- Coolify, CapRover and Dokku are deployment tools, not hosting providers.

## Recommendation

1. Keep the deployment portable and continue building the worker independently of any provider.
2. Investigate the is*hosting grant only after confirming its no-card rule and resource specification.
3. Keep Cloudflare as a possible lightweight control plane, never as the media engine.
4. Do not claim 24/7 automated clipping until a real host passes the single-video end-to-end benchmark.

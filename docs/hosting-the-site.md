# Hosting this site

The documentation and the demo are plain static files. `.github/workflows/site.yml` builds them and deploys them as one
Cloudflare Worker with static assets (`tools/site/wrangler.jsonc`), served at `tokentab.kumarakrishnan.me` (docs at `/`, demo at `/demo/`).
You only need this page if you fork the project and want your own copy.

## One-time setup

1. In Cloudflare, create an API token from the **Edit Cloudflare Workers** template for your zone, and note your account id.
2. Add them as repository secrets named `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
3. Change the `routes` pattern in `tools/site/wrangler.jsonc` to your own hostname (or delete `routes` to use the `workers.dev` address).

The deploy job stops with a message naming whichever secret is missing. Pull requests only build and test.

## Build it yourself

```sh
npm ci
npm run build:demo   # the demo, with synthetic data
npm run build:site   # the docs, plus the demo under /demo/
npx wrangler dev --config tools/site/wrangler.jsonc
```

## Roll back

`npx wrangler rollback --config tools/site/wrangler.jsonc` returns to the previous version.

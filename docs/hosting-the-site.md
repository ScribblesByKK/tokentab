# Hosting this site

The documentation and the demo are plain static files. `.github/workflows/site.yml` builds them and deploys them as one
Cloudflare Worker with static assets (`tools/site/wrangler.jsonc`). You only need this page if you fork the project and want your own copy.

## How it is hosted

`foss.kumarakrishnan.me` is a container site for several projects ([ScribblesByKK/foss](https://github.com/ScribblesByKK/foss)).
Its Worker is the only route on that host: it serves the home page, proxies `/<slug>/…` to each project's own Worker, and
adds one shared top bar with a tab per project. Each project deploys its own Worker from its own CI and then registers
itself (`tools/site/foss.json` here), so the home page and the tabs pick it up without any change to the container.

| Path | What | Deployed by |
| --- | --- | --- |
| `/` | the home page that lists the projects | the container repository |
| `/tokentab/` | these docs | `.github/workflows/site.yml` here |
| `/tokentab/demo/` | the demo, with invented data | the same workflow |

## One-time setup

1. In Cloudflare, create an API token from the **Edit Cloudflare Workers** template for your zone, and note your account id.
2. Add them as repository secrets named `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
3. Your copy is then served on its `workers.dev` address under `/tokentab/`. Delete the "Register" step in the workflow
   unless you run a container like the one above.

The deploy job stops with a message naming whichever secret is missing. Pull requests only build and test.

## Build it yourself

```sh
npm ci
npm run build:demo   # the demo, with synthetic data
npm run build:site   # the docs, plus the demo under demo/
npm run stage:site   # puts them under tokentab/ for the route
npx wrangler dev --config tools/site/wrangler.jsonc
```

## Roll back

`npx wrangler rollback --config tools/site/wrangler.jsonc` returns to the previous version.

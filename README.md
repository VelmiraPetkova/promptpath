# promptpath

**Where do your prompts go?** Every time your code calls an AI API, the prompt (and
whatever your app put in its context: tickets, contracts, code) goes to a company.
That company's home country decides which governments can demand the data,
*wherever the servers are*. A Frankfurt region of a US provider is still a US provider.

`promptpath` lets you check this in one command, then run a local alternative with
[Thalamus](https://github.com/thalamus-ai/provider-native) (open source, NeoNephos
ecosystem) and see the difference.

No GPU, no cloud account, no Python dependencies.

## The experiment (about 15 minutes)

You need [uv](https://docs.astral.sh/uv/), and Docker with 8 GB RAM, `kind`, `kubectl`
and `helm` (macOS: `brew install uv kind kubectl helm`).

```bash
uv tool install git+https://github.com/VelmiraPetkova/promptpath
promptpath up      # kind cluster + Thalamus + a small CPU model, ~10 min the first time
promptpath demo    # opens the experiment in your browser
```

The page walks you through it:

1. **A customer email** with personal data marked in yellow: a name, email, phone,
   IBAN, card digits, a home address and health information. Use your own text if you like.
2. **Your question** about it. An example is filled in; press Ask.
3. **Without Thalamus:** where your app would send it (api.openai.com, a US company),
   which personal data goes with it, and the exact request. Nothing is sent unless you
   have an OpenAI API key and click "Send it to OpenAI for real".
4. **Switch on Thalamus:** the same question, answered by Thalamus on your machine,
   with the Thalamus model and pods it used.
5. **What Thalamus changed**, side by side.

## Check your own code

```bash
cd your-repo
promptpath scan .                     # which AI providers does it reach, and under whose law?
promptpath run -- <command for your app>   # run it against Thalamus, then scan again
```

Example with the demo app in this repo:

```bash
cd examples/demo-app
promptpath scan .
promptpath run -- uv run --no-project --with openai support_bot.py
```

`run` sets `OPENAI_BASE_URL`, `OPENAI_API_KEY` and `OPENAI_MODEL` for that one command,
so an app built on the OpenAI SDK talks to Thalamus without code changes.
Starting your app some other way? `promptpath serve` keeps the endpoint open and prints
the variables to export.

### Clean up

```bash
promptpath down
```

## Commands

| Command | What it does |
| --- | --- |
| `promptpath scan [PATH] [--json] [--exclude DIR]` | Finds AI endpoints, SDK imports and API-key settings in code and config; shows the provider, the operator's home country and whether calls are redirected to a local endpoint |
| `promptpath up [--engine-image IMG]` | Creates kind cluster `promptpath`, installs Thalamus v0.2.0 and deploys SmolLM2-135M on CPU |
| `promptpath demo` | Opens the interactive experiment in your browser (without vs with Thalamus) |
| `promptpath try [PROMPT] [--url URL]` | Sends one prompt to the local model |
| `promptpath run -- CMD` | Runs your command against the local model (env vars set for it only), then scans again |
| `promptpath serve [--port 8080]` | Port-forwards the local OpenAI-compatible endpoint and prints the env vars |
| `promptpath down` | Deletes the kind cluster |

`up`, `demo`, `try`, `run`, `serve` and `down` only ever use the `kind-promptpath` context. Your other
clusters are not touched.

## Good to know

- **It is a demo model.** SmolLM2-135M shows the plumbing, not production quality.
  Thalamus serves real models on GPUs; this experiment just has to run on a laptop.
- **Apple Silicon:** tested on an M-series Mac with the default image. If the engine image fails to pull, run
  `promptpath up --engine-image docker.io/vllm/vllm-openai-cpu:v0.27.0-arm64`.
- **The demo's personal data is fictional**, and its detection is simple pattern matching
  for the demo, not a data-loss-prevention tool.
- **What the scan does not see:** AI assistants used in the browser or the IDE, and
  providers it doesn't know yet. It reads code and config only, and never prints secret values.
- **Skipping files:** `--exclude tests` skips a directory or glob; a file containing
  `promptpath: ignore-file` is skipped too.
- **Not legal advice.** Operator HQ is an indicator of legal exposure (for example the US
  CLOUD Act), not a compliance assessment.
- Thalamus is pre-1.0; this tool pins v0.2.0.

## Credits

The Kubernetes manifests in `src/promptpath/manifests/` are taken from
[Thalamus v0.2.0](https://github.com/thalamus-ai/provider-native) (Apache-2.0, © SAP SE).

License: Apache-2.0

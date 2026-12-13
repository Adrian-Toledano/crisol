# crisol

A local AI platform (chat, reflection loop, Open WebUI integration) that runs
on llama.cpp and llama-swap.

## Architecture

### Layers

The code is split in four layers plus two wiring modules. An arrow means
"imports from". Entrypoints never import `infrastructure` directly: they get
adapters through `bootstrap`, the only module that builds them.

```mermaid
flowchart TD
    entrypoints["entrypoints (CLI)"]
    bootstrap["bootstrap.py"]
    config["config"]
    application["application (use cases)"]
    infrastructure["infrastructure (adapters)"]
    domain["domain (entities and ports)"]

    entrypoints --> application
    entrypoints --> domain
    entrypoints --> config
    entrypoints -->|"only way to adapters"| bootstrap
    bootstrap --> config
    bootstrap --> domain
    bootstrap --> infrastructure
    application --> domain
    infrastructure --> domain
```

Legend: `domain` imports nothing from the project (standard library only), and
`config` does not import `domain`. `application` and `infrastructure` never
import each other.

### Two sides

The driving side is whoever starts an action; the driven side is what Crisol
calls out to. `application` talks to ports (interfaces in `domain`), and the
adapters in `infrastructure` implement those ports. Solid boxes exist today;
dashed boxes arrive in the phase shown. Every port also has a fake in
`infrastructure/fakes`, which `bootstrap` picks when the setting says "fake".

```mermaid
flowchart LR
    subgraph driving["Driving side"]
        chatcli["crisol chat"]
        doctorcli["crisol doctor"]
        benchcli["crisol bench (Phase 1)"]
        http["HTTP server for Open WebUI (Phase 3)"]
    end

    application["application: ChatSession, doctor checks"]
    ports["domain ports: LLMProvider, ModelRegistry, ModelRuntime, HardwareDetector, ModelConfigSource"]

    subgraph adapters["infrastructure adapters"]
        provider["OpenAICompatProvider"]
        runtime["LlamaSwapRuntime"]
        smi["NvidiaSmiDetector"]
        reader["LlamaSwapConfigReader"]
        fakes["fakes: FakeLLMProvider, InMemoryRegistry, FakeRuntime, FakeHardware, FakeModelConfigSource"]
        sqlite["SQLite run store (Phase 2)"]
    end

    subgraph driven["Driven side"]
        swap["llama-swap (HTTP)"]
        nvidia["nvidia-smi (subprocess)"]
        yaml["llama-swap.yaml (file)"]
        db[("SQLite file (Phase 2)")]
    end

    chatcli --> application
    doctorcli --> application
    benchcli -.-> application
    http -.-> application
    application --> ports
    provider --> ports
    runtime --> ports
    smi --> ports
    reader --> ports
    fakes --> ports
    sqlite -.-> ports
    provider --> swap
    runtime --> swap
    smi --> nvidia
    reader --> yaml
    sqlite -.-> db
```

Legend: solid arrow = exists today, dashed = planned. An arrow into `ports`
means "implements". The `llama-swap.yaml` file is read by llama-swap and also
by `LlamaSwapConfigReader` (the `ModelConfigSource` adapter), so `crisol
doctor` can check each model's ttl. `bootstrap` builds `NvidiaSmiDetector`
when the `hardware` setting is "nvidia-smi" (default "fake"), and
`LlamaSwapConfigReader` when `runtime` is "llamaswap".

### One `crisol chat` call

What happens when the user runs `crisol chat "hello"`. Text is printed as
each chunk arrives, not after the full reply.

```mermaid
sequenceDiagram
    actor User
    participant Chat as chat_command
    participant Boot as bootstrap.build_container
    participant Session as ChatSession
    participant Port as LLMProvider port
    participant Prov as OpenAICompatProvider
    participant Swap as llama-swap

    User->>Chat: crisol chat "hello"
    Chat->>Chat: load_settings()
    Chat->>Boot: build_container(settings)
    Boot-->>Chat: Container (provider, registry, runtime, hardware, model_config)
    Chat->>Session: ChatSession(provider, registry)
    Chat->>Session: stream(text, alias)
    Session->>Port: stream_chat(request)
    Port->>Prov: stream_chat(request)
    Prov->>Swap: POST chat completions (stream)
    loop each chunk
        Swap-->>Prov: SSE event
        Prov-->>Session: ChatChunk
        Session-->>Chat: ChatChunk
        Chat-->>User: console.print(chunk.delta)
    end
    Chat-->>User: footer (tokens, speed)
```

Legend: `LLMProvider` is the port; `OpenAICompatProvider` is the adapter that
`build_container` picks when `provider` is `openai_compat` (otherwise a fake).

### Where to look

- [docs/architecture.md](docs/architecture.md): what exists today and how to
  add a provider, command or port.
- [docs/adr/0002-clean-architecture-enforced.md](docs/adr/0002-clean-architecture-enforced.md):
  why the layers are enforced.
- [docs/plan.md](docs/plan.md): the full plan and the phases.

`make check` enforces these rules with import-linter, so a forbidden import
fails the build.

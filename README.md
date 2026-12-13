# Asama Local Hardware Q&A Assistant

A local Linux CLI for asking questions about the current machine. Ollama runs the LLM locally; hardware facts come from read-only Linux interfaces and allow-listed commands.

## Run

From the project directory in WSL:

```bash
source env/bin/activate
python main.py
```

In an interactive terminal, the app opens a chat-style TUI. Enter sends a message; Page Up/Page Down scroll the conversation; Up/Down recall previous inputs; `/clear` resets the chat and cached facts; `/help` shows controls; `/exit` quits. Piped/non-interactive runs keep a plain-text prompt.

Ollama must be running and `llama3.2:1b` must already be installed. The model can be changed with `HWASSIST_MODEL`; the Ollama endpoint can be changed with `OLLAMA_HOST`. The assistant does not use external AI APIs.

## Design and safety

- Fixed executable paths and fixed argument lists; no model supplied command text or parameters.
- `subprocess.run(..., shell=False)` with five second timeouts, captured output, and an allow-listed tool registry.
- The router narrows the offered native Ollama function schemas to relevant tools. The assistant returns each valid function result as an Ollama `tool` message and loops for a final response, with a bounded call count. If native calling fails or skips a tool, a strict JSON selector is validated against the routed names and the router completes any missing required reads.
- Live `llama3.2:1b` trials showed unreliable tool selection, so the model cannot broaden the tool set. All function names and argument objects are checked against the registry before execution; tools currently take no arguments.
- Tools parse `lscpu`, `lsblk`, and `lspci` output into structured JSON. RAM and DMI identity use `/proc` and `/sys`; `dmidecode` is attempted only at its fixed path, without sudo.
- Conversation history and retrieved facts remain in memory for follow-up questions.
- WSL2 can hide physical RAM slots, motherboard maximum capacity, and physical disk details. Missing tools, denied access, and unavailable fields are reported as unavailable.
- The assistant must not be run as root. It never installs or edits sudoers rules.

## Tests

```bash
./env/bin/python -m pytest
```

## Current scope

Read-only CPU, RAM summary/topology, storage, GPU/PCI, basic system identity, DMI identity, virtualization, and WSL2 detection. Some hardware data depends on utilities and permissions available inside the Linux environment; no privileged helper daemon or frontend is included.
